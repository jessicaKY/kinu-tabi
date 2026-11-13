"""Member cancellation and opaque, rotating tickets; scoped staff operations."""
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
import secrets
from zoneinfo import ZoneInfo
from typing import Annotated

from fastapi import Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import Field, StrictBool
from sqlalchemy import text

from app.booking import Model, Id, fail, key_value, lock, member


def audit(conn, actor, store, action, target, now, **details):
    conn.execute(text('''INSERT INTO operation_audits(actor_uid,store_id,action,target_id,details,created_at)
      VALUES (:actor,:store,:action,:target,CAST(:details AS jsonb),:now)'''),
      {'actor':actor,'store':store,'action':action,'target':target,'details':json.dumps(details),'now':now})


def notify(conn, booking, kind, key, now, **extra):
    draft = conn.execute(text('''SELECT q.snapshot->'draft' FROM pricing_quotes q
      JOIN payment_orders p ON p.quote_id=q.id WHERE p.order_no=:id'''), {'id':booking['order_no']}).scalar_one()
    conn.execute(text('''INSERT INTO notification_jobs(event_key,owner_uid,booking_no,kind,recipient,payload,next_attempt_at,created_at)
      VALUES (:key,:uid,:booking,:kind,:email,CAST(:payload AS jsonb),:now,:now) ON CONFLICT(event_key) DO NOTHING'''),
      {'key':key,'uid':booking['owner_uid'],'booking':booking['booking_no'],'kind':kind,'email':draft['email'],
       'payload':json.dumps({**booking['snapshot'],'bookingNo':booking['booking_no'],**extra}),'now':now})


def notify_unfulfilled(conn,order,now):
    source=conn.execute(text('''SELECT q.snapshot,s.name store_name FROM pricing_quotes q
      JOIN resource_holds h ON h.quote_id=q.id JOIN stores s ON s.id=h.store_id WHERE q.id=:id'''),{'id':order['quote_id']}).mappings().one()
    draft=source['snapshot']['draft']
    payload={'orderNo':order['order_no'],'bookingNo':None,'storeName':source['store_name'],
      'startTime':draft['date'],'guests':draft['participants'],'total':order['total'],'refundAmount':order['total'],
      'reason':'付款授權已確認，但資源無法完成正式分配；全額退款待授權人員處理。'}
    conn.execute(text('''INSERT INTO notification_jobs(event_key,owner_uid,kind,recipient,payload,next_attempt_at,created_at)
      VALUES (:key,:uid,'BOOKING_FAILED',:email,CAST(:payload AS jsonb),:now,:now) ON CONFLICT(event_key) DO NOTHING'''),
      {'key':order['order_no']+':FULFILLMENT_FAILED','uid':order['owner_uid'],'email':draft['email'],'payload':json.dumps(payload),'now':now})


def staff(request: Request):
    uid = member(request)
    with request.app.state.engine.connect() as conn:
        grants = [dict(r) for r in conn.execute(text('SELECT * FROM staff_grants WHERE uid=:uid AND active'),{'uid':uid}).mappings()]
    if not grants:
        fail('此帳號沒有門市後台權限。',403)
    return {'uid':uid,'grants':grants}


def scope(actor, store_id, refund=False, admin=False):
    if not any(g['store_id']==store_id and (not refund or g['can_refund']) and (not admin or g['role']=='ADMIN') for g in actor['grants']):
        fail('沒有此門市或此項操作的權限。',403)


def locked_booking(conn, number, uid=None):
    row = conn.execute(text('SELECT * FROM bookings WHERE booking_no=:id'), {'id':number}).mappings().first()
    if not row or (uid is not None and row['owner_uid']!=uid):
        fail('查無本人預約。' if uid else '查無預約。',404)
    lock(conn,'owner:'+row['owner_uid'])
    conn.execute(text('SELECT order_no FROM payment_orders WHERE order_no=:id FOR UPDATE'),{'id':row['order_no']})
    lock(conn,'day:'+row['snapshot']['storeId']+':'+row['snapshot']['date'])
    return conn.execute(text('SELECT * FROM bookings WHERE booking_no=:id FOR UPDATE'),{'id':number}).mappings().one()


def refund_rows(conn, number):
    return [dict(r) for r in conn.execute(text('''SELECT id,amount,currency,status,created_at,updated_at,is_captured
      FROM refunds WHERE booking_no=:id ORDER BY created_at'''),{'id':number}).mappings()]


def payment_collected(order):
    return (order['payment_status'] in ('PAID','PARTIALLY_REFUNDED')
            and order['capture_status']=='CAPTURED'
            and (order['captured_amount'] or 0)>=order['total'])


def payment_accepted(order):
    # AUTHORIZED is written only after a matching Record API response, never from redirect/SMS/pay reply.
    return payment_collected(order) or (
        order['payment_status']=='PARTIALLY_REFUNDED' and order['capture_status']=='CAPTURED'
        and bool(order.get('rec_trade_id')) and (order['captured_amount'] or 0)>0
        and (order['captured_amount'] or 0)+order.get('confirmed_refund_amount',0)>=order['total']) or (
        order['payment_status'] in ('AUTHORIZED','PARTIALLY_REFUNDED') and order['capture_status']=='AUTHORIZED'
        and order.get('provider_status')==0 and bool(order.get('rec_trade_id')))


def booking_payment_accepted(conn, order):
    if order['payment_status']=='PARTIALLY_REFUNDED':
        refunded=conn.execute(text("SELECT COALESCE(sum(amount),0) FROM refunds WHERE order_no=:id AND status='SUCCEEDED'"),{'id':order['order_no']}).scalar_one()
        return payment_accepted({**order,'confirmed_refund_amount':refunded})
    return payment_accepted(order)


def member_archived(conn, row):
    action = conn.execute(text("""SELECT action FROM operation_audits
      WHERE target_id=:id AND actor_uid=:uid AND action IN ('MEMBER_ARCHIVE','MEMBER_RESTORE')
      ORDER BY id DESC LIMIT 1"""),{'id':row['booking_no'],'uid':row['owner_uid']}).scalar_one_or_none()
    return action=='MEMBER_ARCHIVE'


def staff_archived(conn, row):
    action=conn.execute(text("""SELECT action FROM operation_audits
      WHERE target_id=:id AND store_id=:store AND action IN ('STAFF_ARCHIVE','STAFF_RESTORE')
      ORDER BY id DESC LIMIT 1"""),{'id':row['booking_no'],'store':row['snapshot']['storeId']}).scalar_one_or_none()
    return action=='STAFF_ARCHIVE'


def booking_result(conn, row, now=None):
    now=now or datetime.now(timezone.utc)
    order = conn.execute(text('SELECT order_no,payment_status,capture_status,captured_amount,total,provider_status,rec_trade_id FROM payment_orders WHERE order_no=:id'),{'id':row['order_no']}).mappings().one()
    accepted=booking_payment_accepted(conn,order)
    payment=order['payment_status']
    cancellations = [dict(r) for r in conn.execute(text('SELECT kind,reason,amount,created_at FROM booking_cancellations WHERE booking_no=:id ORDER BY created_at'),{'id':row['booking_no']}).mappings()]
    allocations=[r[0] for r in conn.execute(text('SELECT unit_id FROM unit_allocations WHERE booking_no=:id AND NOT released ORDER BY unit_id'),{'id':row['booking_no']})]
    rental=conn.execute(text('SELECT id FROM rental_records WHERE booking_no=:id'),{'id':row['booking_no']}).scalar_one_or_none()
    refunds=refund_rows(conn,row['booking_no'])
    captured=order['captured_amount']
    refunded=None if any(r['status']=='SUCCEEDED' and r['is_captured'] is None for r in refunds) else sum(r['amount'] for r in refunds if r['status']=='SUCCEEDED' and r['is_captured'] is True)
    from app.rental_state import fulfillment
    physical=fulfillment(conn,row,now)
    expired=row['status'] in ('CONFIRMED','CHECKED_IN','NO_SHOW') and now>=booking_day_end(row)
    effective='PAYMENT_PENDING' if row['status']=='CONFIRMED' and not accepted else 'ATTENDED_UNFINISHED' if expired and row['status']=='CHECKED_IN' else 'NO_SHOW' if expired else 'SERVICE_ENDED' if physical['fulfillmentStatus']=='SERVICE_ENDED' else row['status']
    return {**row['snapshot'],**physical,'bookingNo':row['booking_no'],'orderNo':row['order_no'],'status':('PAYMENT_PENDING' if row['status']=='CONFIRMED' and not accepted else row['status']),
            'displayStatus':effective,'ticketValidUntil':booking_day_end(row).isoformat(),
            'inventoryIds':allocations,'rentalId':rental,
            'memberArchived':member_archived(conn,row),
            'ticketEligible':row['status'] in ('CONFIRMED','CHECKED_IN') and not expired and accepted,
            'paymentStatus':payment,'refunds':refunds,'cancellations':cancellations,
            'finance':{'captureStatus':order['capture_status'],'capturedAmount':captured,'refundedAmount':refunded,'netCapturedAmount':captured-refunded if captured is not None and refunded is not None else None,'settlementStatus':'NOT_CONNECTED'},
            'notifications':[dict(r) for r in conn.execute(text('SELECT kind,status,created_at,sent_at FROM notification_jobs WHERE booking_no=:id ORDER BY created_at'),{'id':row['booking_no']}).mappings()]}


def member_refund(conn, row, now):
    if row['status'] not in ('CONFIRMED',):
        fail('此預約目前不能由會員取消。')
    total = row['snapshot']['total']
    already = conn.execute(text("SELECT COALESCE(sum(amount),0) FROM refunds WHERE order_no=:id AND status<>'FAILED'"),{'id':row['order_no']}).scalar_one()
    amount = max(0,total-already) if datetime.fromisoformat(row['snapshot']['startTime'])-now>timedelta(days=7) else 0
    return {'amount':amount,'currency':'TWD','calculatedAt':now.isoformat(),'policyVersion':'2026-10-19',
            'policy':'距日本場次開始超過七天全退；七天以內及剛好七天不退。'}


def cancellation(conn, row, actor, kind, reason, amount, now):
    prior = conn.execute(text('SELECT * FROM booking_cancellations WHERE booking_no=:id AND kind=:kind'),{'id':row['booking_no'],'kind':kind}).mappings().first()
    if prior:
        return booking_result(conn,row,now)
    if kind=='WEATHER':
        if row['status']!='CONFIRMED' or now>=datetime.fromisoformat(row['snapshot']['startTime']):
            fail('僅能在體驗開始前取消攝影。')
    elif row['status'] not in ('CONFIRMED','CHECKED_IN'):
        fail('此預約狀態不能取消。')
    allocated = conn.execute(text("SELECT COALESCE(sum(amount),0) FROM refunds WHERE order_no=:id AND status<>'FAILED'"),{'id':row['order_no']}).scalar_one()
    if not 0<=amount<=row['snapshot']['total']-allocated:
        fail('退款金額超出尚可處理的範圍。')
    identifier = 'KC'+secrets.token_hex(10).upper()
    conn.execute(text('''INSERT INTO booking_cancellations VALUES (:id,:booking,:kind,:actor,:reason,:amount,:now)'''),
        {'id':identifier,'booking':row['booking_no'],'kind':kind,'actor':actor,'reason':reason,'amount':amount,'now':now})
    if kind!='WEATHER':
        if conn.execute(text('SELECT 1 FROM rental_records WHERE booking_no=:id'),{'id':row['booking_no']}).first():
            fail('已有出借紀錄，取消或退款不能取代實物歸還；請先核對租借紀錄。')
        conn.execute(text("UPDATE bookings SET status='CANCELLED' WHERE booking_no=:id"),{'id':row['booking_no']})
        conn.execute(text("UPDATE resource_holds SET status='RELEASED' WHERE id=:id"),{'id':row['hold_id']})
        conn.execute(text('UPDATE unit_allocations SET released=true WHERE booking_no=:id'),{'id':row['booking_no']})
        conn.execute(text('UPDATE booking_tickets SET token_hash=NULL,expires_at=NULL WHERE booking_no=:id'),{'id':row['booking_no']})
    if amount:
        conn.execute(text('''INSERT INTO refunds(id,booking_no,order_no,cancellation_id,amount,currency,status,bank_refund_id,created_at,updated_at)
          VALUES (:id,:booking,:order,:cancel,:amount,'TWD','REQUESTED',:bank,:now,:now)'''),
          {'id':'KR'+secrets.token_hex(10).upper(),'booking':row['booking_no'],'order':row['order_no'],
           'cancel':identifier,'amount':amount,'bank':'KR'+secrets.token_hex(8).upper(),'now':now})
    audit(conn,actor,row['snapshot']['storeId'],'CANCEL_'+kind,row['booking_no'],now,amount=amount,reason=reason)
    notify(conn,row,'WEATHER_CANCELLED' if kind=='WEATHER' else 'BOOKING_CANCELLED',identifier,now,refundAmount=amount,reason=reason)
    fresh = conn.execute(text('SELECT * FROM bookings WHERE booking_no=:id'),{'id':row['booking_no']}).mappings().one()
    return booking_result(conn,fresh,now)


class ArchiveInput(Model):
    archived: StrictBool


class CancelInput(Model):
    confirmed: StrictBool
    quotedRefundAmount: Annotated[int,Field(ge=0)]
    reason: Annotated[str,Field(min_length=1,max_length=500)] = '會員取消預約'


class StaffCancelInput(Model):
    confirmed: StrictBool
    reason: Annotated[str,Field(min_length=1,max_length=500)]


class CheckInInput(Model):
    identityConfirmed: StrictBool
    attendees: Annotated[list[int],Field(max_length=3)] | None = None


class RedeemInput(CheckInInput):
    bookingNo: Id
    qrPayload: Annotated[str,Field(min_length=10,max_length=512)] | None = None
    redemptionCode: Annotated[str,Field(pattern=r'^[0-9]{6}$')] | None = None



def redemption_code(secret, number, bucket):
    # Separate signing domain from the existing QR token. Never persist plaintext codes.
    digest=hmac.new(secret.encode(),f'manual-code:{number}:{bucket}'.encode(),hashlib.sha256).digest()
    return f'{int.from_bytes(digest,"big") % 1000000:06d}'


def code_error(message, status=409):
    # Return instead of raising so failed-attempt audits commit with the booking lock.
    return JSONResponse(status_code=status,content={'error':{'code':'RATE_LIMITED' if status==429 else 'CONFLICT','message':message}})


def booking_day_end(row):
    start=datetime.fromisoformat(row['snapshot']['startTime']).astimezone(ZoneInfo('Asia/Tokyo'))
    return start.replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1)


def require_booking_day(row, now):
    end=booking_day_end(row)
    if not end-timedelta(days=1)<=now<end:
        fail('僅限預約當天（日本時間）報到及核銷。')


def ticket_allowed(conn, row, now):
    if row['status'] not in ('CONFIRMED','CHECKED_IN'):
        fail('此預約票券已取消、已使用或不可使用。')
    order=conn.execute(text('SELECT order_no,payment_status,capture_status,captured_amount,total,provider_status,rec_trade_id FROM payment_orders WHERE order_no=:id'),{'id':row['order_no']}).mappings().one()
    if not booking_payment_accepted(conn,order):
        fail('銀行授權經 TapPay 查核成功後才能取得 QR Code、報到及核銷。')
    deadline=booking_day_end(row)
    if now>=deadline:
        fail('已超過報到期限，票券失效。')
    return deadline-timedelta(microseconds=1)


def check_archive_allowed(row, archived):
    if archived and row['status'] not in ('CANCELLED','REDEEMED','RETURNED','COMPLETED'):
        fail('僅已取消、已核銷、已歸還或已完成的預約可封存；借出中請先歸還。')


def install(app):
    from app.main import response
    UID = Annotated[str,Depends(member)]
    STAFF = Annotated[dict,Depends(staff)]

    @app.post('/api/bookings/{number}/archive')
    def archive(number: str,body: ArchiveInput,request: Request,uid: UID):
        with request.app.state.engine.begin() as conn:
            row=locked_booking(conn,number,uid)
            check_archive_allowed(row,body.archived)
            if member_archived(conn,row)!=body.archived:
                audit(conn,uid,row['snapshot']['storeId'],'MEMBER_ARCHIVE' if body.archived else 'MEMBER_RESTORE',number,request.app.state.clock())
            return response({'bookingNo':number,'memberArchived':body.archived})

    @app.get('/api/bookings/{number}/cancellation-quote')
    def quote(number: str,request: Request,uid: UID):
        with request.app.state.engine.begin() as conn:
            row=locked_booking(conn,number,uid)
            return response(member_refund(conn,row,request.app.state.clock()))

    @app.post('/api/bookings/{number}/cancel')
    def cancel(number: str,body: CancelInput,request: Request,uid: UID,key: Annotated[str|None,Header(alias='Idempotency-Key')]=None):
        key_value(key)
        if not body.confirmed: fail('請確認取消預約。',422)
        with request.app.state.engine.begin() as conn:
            row=locked_booking(conn,number,uid)
            if row['status']=='CANCELLED': return response(booking_result(conn,row,request.app.state.clock()))
            amount=member_refund(conn,row,request.app.state.clock())['amount']
            if body.quotedRefundAmount!=amount: fail('退款試算已改變，請重新取得金額並確認。')
            return response(cancellation(conn,row,uid,'MEMBER',body.reason,amount,request.app.state.clock()))

    @app.get('/api/bookings/{number}/voucher')
    def voucher(number: str,request: Request,uid: UID):
        secret=os.environ.get('VOUCHER_SIGNING_SECRET','')
        if len(secret)<32: fail('票券服務尚未設定完成。',503)
        with request.app.state.engine.begin() as conn:
            row=locked_booking(conn,number,uid);now=request.app.state.clock()
            deadline=ticket_allowed(conn,row,now)
            bucket=int(now.timestamp())//300
            signature=hmac.new(secret.encode(),f'{number}:{bucket}'.encode(),hashlib.sha256).hexdigest()
            token=f'KT1.{number}.{bucket}.{signature}'
            expires=datetime.fromtimestamp((bucket+1)*300,timezone.utc)
            conn.execute(text('''INSERT INTO booking_tickets(booking_no,token_hash,expires_at,issued_at)
              VALUES (:id,:hash,:expires,:now) ON CONFLICT(booking_no) DO UPDATE SET
              token_hash=EXCLUDED.token_hash,expires_at=EXCLUDED.expires_at,issued_at=EXCLUDED.issued_at'''),
              {'id':number,'hash':hashlib.sha256(token.encode()).hexdigest(),'expires':expires,'now':now})
            return response({'qrPayload':token,'qrExpiresAt':expires.isoformat(),'redemptionCode':redemption_code(secret,number,bucket),'codeExpiresAt':expires.isoformat(),'checkInDeadline':deadline.isoformat(),'status':row['status']})

    @app.get('/api/admin/me')
    def me(actor: STAFF): return response(actor)

    @app.get('/api/admin/orders')
    def admin_orders(request: Request,actor: STAFF):
        with request.app.state.engine.connect() as conn:
            rows=conn.execute(text('''SELECT p.order_no,p.payment_status,p.total,p.currency,p.created_at,p.capture_status,p.captured_amount,
              h.store_id,s.name store_name,b.booking_no FROM payment_orders p
              JOIN resource_holds h ON h.id=p.hold_id JOIN stores s ON s.id=h.store_id
              LEFT JOIN bookings b ON b.order_no=p.order_no WHERE h.store_id=ANY(:stores)
              ORDER BY p.created_at DESC LIMIT 200'''),{'stores':[g['store_id'] for g in actor['grants']]}).mappings().all()
            from app.admin_order_summary import order_metadata
            metadata=order_metadata(conn,[r['order_no'] for r in rows],[g['store_id'] for g in actor['grants']],request.app.state.clock())
            return response([{**r,**metadata.get(r['order_no'],{}),'id':r['order_no'],'status':r['payment_status'],'paymentStatus':r['payment_status'],
                'finance':{'captureStatus':r['capture_status'],'capturedAmount':r['captured_amount'],'refundedAmount':None,'netCapturedAmount':None,'settlementStatus':'NOT_CONNECTED'},
                'refunds':[dict(x) for x in conn.execute(text('SELECT id,amount,currency,status,is_captured FROM refunds WHERE order_no=:id ORDER BY created_at'),{'id':r['order_no']}).mappings()]} for r in rows])

    @app.get('/api/admin/bookings')
    def admin_bookings(request: Request,actor: STAFF,storeId: str|None=None,date: str|None=None,status: str|None=None,archived: bool|None=None):
        stores=[g['store_id'] for g in actor['grants']]
        if storeId: scope(actor,storeId);stores=[storeId]
        with request.app.state.engine.connect() as conn:
            rows=conn.execute(text('''SELECT * FROM bookings b WHERE snapshot->>'storeId'=ANY(:stores)
              AND (CAST(:day AS text) IS NULL OR snapshot->>'date'=:day) AND (CAST(:status AS text) IS NULL OR status=:status)
              AND (CAST(:archived AS boolean) IS NULL OR COALESCE((SELECT a.action='STAFF_ARCHIVE'
                FROM operation_audits a WHERE a.target_id=b.booking_no AND a.store_id=b.snapshot->>'storeId'
                AND a.action IN ('STAFF_ARCHIVE','STAFF_RESTORE') ORDER BY a.id DESC LIMIT 1),false)=:archived)
              ORDER BY created_at DESC LIMIT 200'''),{'stores':stores,'day':date,'status':status,'archived':archived}).mappings()
            from app.admin_order_summary import booking_names
            rows=list(rows)
            names=booking_names(conn,[r['booking_no'] for r in rows],stores)
            return response([{**booking_result(conn,r,request.app.state.clock()),'contact':names.get(r['booking_no'],{}),'staffArchived':staff_archived(conn,r)} for r in rows])

    @app.get('/api/admin/bookings/{number}')
    def admin_detail(number: str,request: Request,actor: STAFF):
        with request.app.state.engine.connect() as conn:
            row=conn.execute(text('SELECT * FROM bookings WHERE booking_no=:id'),{'id':number}).mappings().first()
            if not row: fail('查無預約。',404)
            scope(actor,row['snapshot']['storeId'])
            value={**booking_result(conn,row,request.app.state.clock()),'staffArchived':staff_archived(conn,row)}
            draft=conn.execute(text("SELECT q.snapshot->'draft' FROM pricing_quotes q JOIN payment_orders p ON p.quote_id=q.id WHERE p.order_no=:id"),{'id':row['order_no']}).scalar_one()
            value['contact']={k:draft[k] for k in ('name','email','phone')}
            value['audits']=[dict(r) for r in conn.execute(text('SELECT actor_uid,action,details,created_at FROM operation_audits WHERE target_id=:id ORDER BY created_at'),{'id':number}).mappings()]
            return response(value)

    @app.post('/api/admin/bookings/{number}/archive')
    def staff_archive(number: str,body: ArchiveInput,request: Request,actor: STAFF):
        with request.app.state.engine.begin() as conn:
            row=locked_booking(conn,number);scope(actor,row['snapshot']['storeId'])
            check_archive_allowed(row,body.archived)
            if staff_archived(conn,row)!=body.archived:
                audit(conn,actor['uid'],row['snapshot']['storeId'],'STAFF_ARCHIVE' if body.archived else 'STAFF_RESTORE',number,request.app.state.clock())
            return response({'bookingNo':number,'status':row['status'],'staffArchived':body.archived,
              'message':'已封存預約，可至「已封存」查看或還原。' if body.archived else '已還原至目前預約。'})

    @app.post('/api/admin/bookings/{number}/cancel')
    def merchant_cancel(number: str,body: StaffCancelInput,request: Request,actor: STAFF):
        if not body.confirmed: fail('請確認取消。',422)
        with request.app.state.engine.begin() as conn:
            row=locked_booking(conn,number);scope(actor,row['snapshot']['storeId'])
            allocated=conn.execute(text("SELECT COALESCE(sum(amount),0) FROM refunds WHERE order_no=:id AND status<>'FAILED'"),{'id':row['order_no']}).scalar_one()
            return response(cancellation(conn,row,actor['uid'],'MERCHANT',body.reason,row['snapshot']['total']-allocated,request.app.state.clock()))

    @app.post('/api/admin/bookings/{number}/weather-cancellation')
    def weather(number: str,body: StaffCancelInput,request: Request,actor: STAFF):
        if not body.confirmed: fail('請確認取消攝影。',422)
        with request.app.state.engine.begin() as conn:
            row=locked_booking(conn,number);scope(actor,row['snapshot']['storeId'])
            original=conn.execute(text('SELECT snapshot FROM pricing_quotes WHERE id=(SELECT quote_id FROM payment_orders WHERE order_no=:id)'),{'id':row['order_no']}).scalar_one()
            # New quotes carry immutable photography refund components; old demo orders use the user-approved NT$3,000 split.
            from app.booking import has_outdoor_photography
            has_photo=has_outdoor_photography(original)
            if not has_photo: fail('此預約沒有室外攝影服務。')
            amount=original.get('photographyRefundAmount',3000)
            return response(cancellation(conn,row,actor['uid'],'WEATHER',body.reason,amount,request.app.state.clock()))

    @app.post('/api/admin/bookings/{number}/check-in')
    def check_in(number: str,body: CheckInInput,request: Request,actor: STAFF):
        if not body.identityConfirmed: fail('請先核對會員本人。',422)
        with request.app.state.engine.begin() as conn:
            row=locked_booking(conn,number);scope(actor,row['snapshot']['storeId']);now=request.app.state.clock()
            ticket_allowed(conn,row,now)
            require_booking_day(row,now)
            attendees=body.attendees if body.attendees is not None else list(range(len(row['snapshot']['guests'])))
            if not attendees or len(set(attendees))!=len(attendees) or any(i<0 or i>=len(row['snapshot']['guests']) for i in attendees): fail('到場旅客資料不符。',422)
            conn.execute(text('''INSERT INTO booking_checkins VALUES (:id,:actor,:now,CAST(:people AS jsonb)) ON CONFLICT(booking_no) DO NOTHING'''),{'id':number,'actor':actor['uid'],'now':now,'people':json.dumps(attendees)})
            conn.execute(text("UPDATE bookings SET status='CHECKED_IN' WHERE booking_no=:id"),{'id':number})
            audit(conn,actor['uid'],row['snapshot']['storeId'],'CHECK_IN',number,now,attendees=attendees)
            return response({'status':'CHECKED_IN'})

    @app.post('/api/admin/vouchers/redeem')
    def redeem(body: RedeemInput,request: Request,actor: STAFF):
        if not body.identityConfirmed: fail('請先核對會員本人。',422)
        if (body.qrPayload is None)==(body.redemptionCode is None):
            fail('請擇一提供 QR 票券內容或 6 位數核銷碼。',422)
        if body.qrPayload is not None:
            parts=body.qrPayload.split('.')
            if len(parts)!=4 or parts[0]!='KT1': fail('票券內容無效。',422)
            if parts[1]!=body.bookingNo:fail('掃描票券與已核對的預約不同，請重新核對本人。')
        with request.app.state.engine.begin() as conn:
            row=locked_booking(conn,body.bookingNo);scope(actor,row['snapshot']['storeId']);now=request.app.state.clock()
            ticket_allowed(conn,row,now)
            require_booking_day(row,now)
            if row['status']!='CHECKED_IN': fail('請先完成本人報到。')
            ticket=conn.execute(text('SELECT * FROM booking_tickets WHERE booking_no=:id FOR UPDATE'),{'id':row['booking_no']}).mappings().first()
            if not ticket or ticket['redeemed_at'] or not ticket['expires_at'] or ticket['expires_at']<=now or not ticket['token_hash']:
                fail('票券已到期、已更新或已核銷，請重新顯示有效票券。')
            if body.redemptionCode is not None:
                secret=os.environ.get('VOUCHER_SIGNING_SECRET','')
                if len(secret)<32: fail('票券服務尚未設定完成。',503)
                bucket=int(ticket['issued_at'].timestamp())//300
                window=datetime.fromtimestamp(bucket*300,timezone.utc)
                failures=conn.execute(text("SELECT count(*) FROM operation_audits WHERE target_id=:id AND action='REDEEM_CODE_FAILED' AND created_at>=:window"),{'id':row['booking_no'],'window':window}).scalar_one()
                if failures>=5:
                    return code_error('核銷碼錯誤次數過多，請待下一組核銷碼更新，或改用有效 QR Code。',429)
                expected=redemption_code(secret,row['booking_no'],bucket)
                signature=hmac.new(secret.encode(),f"{row['booking_no']}:{bucket}".encode(),hashlib.sha256).hexdigest()
                issued_token=f"KT1.{row['booking_no']}.{bucket}.{signature}"
                if not hmac.compare_digest(ticket['token_hash'],hashlib.sha256(issued_token.encode()).hexdigest()) or not hmac.compare_digest(expected,body.redemptionCode):
                    audit(conn,actor['uid'],row['snapshot']['storeId'],'REDEEM_CODE_FAILED',row['booking_no'],now,bucket=bucket)
                    return code_error('核銷碼不正確或已過期，請會員重新顯示有效票券。')
            elif not hmac.compare_digest(ticket['token_hash'],hashlib.sha256(body.qrPayload.encode()).hexdigest()):
                fail('票券已到期、已更新或已核銷，請重新顯示有效票券。')
            conn.execute(text('UPDATE booking_tickets SET redeemed_at=:now,redeemed_by=:actor,token_hash=NULL WHERE booking_no=:id'),{'id':row['booking_no'],'now':now,'actor':actor['uid']})
            conn.execute(text("UPDATE bookings SET status='REDEEMED' WHERE booking_no=:id"),{'id':row['booking_no']})
            audit(conn,actor['uid'],row['snapshot']['storeId'],'REDEEM',row['booking_no'],now,method='CODE' if body.redemptionCode is not None else 'QR')
            return response({'status':'REDEEMED','bookingNo':row['booking_no']})
