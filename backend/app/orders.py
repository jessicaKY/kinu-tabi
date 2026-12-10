"""Step 6 orders: commit the attempt before dispatch, reconcile only through Record API."""
from datetime import datetime, timedelta
import json
import hmac
import secrets
from typing import Annotated, Literal

from fastapi import Depends, Header, HTTPException, Request
from pydantic import Field, StrictBool
from sqlalchemy import text

from app.booking import (Id, Model, digest, fail, instant, key_value, lock, member, owned)
from app.tappay import ProviderUnavailable, payment_url, notify_token

POLICY_VERSION = '2026-10-19'
PENDING = ('PAYMENT_PENDING', 'REVIEW_REQUIRED', 'REFUND_REQUIRED')


class Contact(Model):
    name: Annotated[str, Field(min_length=1, max_length=40)]
    email: Annotated[str, Field(min_length=3, max_length=40)]
    phone: Annotated[str, Field(min_length=4, max_length=16, pattern=r'^\+?[1-9][0-9]{3,14}$')]


class PaymentInput(Model):
    paymentEnvironment: Literal['sandbox', 'production'] = 'sandbox'
    holdId: Id
    quoteToken: Id
    prime: Annotated[str, Field(min_length=1, max_length=128, exclude=True)]
    contact: Contact
    cancellationPolicyVersion: Id
    acceptedCancellationPolicy: StrictBool


def order_result(conn, row):
    from app.sandbox_release import released
    sandbox_released = released(conn, row)
    booking = conn.execute(text('SELECT booking_no FROM bookings WHERE order_no=:id'), {'id': row['order_no']}).scalar_one_or_none()
    booking_status=conn.execute(text('SELECT status FROM bookings WHERE order_no=:id'),{'id':row['order_no']}).scalar_one_or_none()
    from app.lifecycle import booking_payment_accepted
    if booking_status == 'CONFIRMED' and not booking_payment_accepted(conn,row):
        booking_status = 'PAYMENT_PENDING'
        booking = None
    messages={'PAYMENT_PENDING':'付款結果確認中，請勿再次付款。','REVIEW_REQUIRED':'交易需查核，請勿再次付款。',
      'REFUND_REQUIRED':'付款授權已確認，但無法成立預約；已建立全額退款申請。',
      'AUTHORIZED':'已付款，預約已成立。','PAID':'已付款，預約已成立。',
      'REFUNDED':'退款結果已確認。','PARTIALLY_REFUNDED':'部分退款結果已確認。','VOIDED':'授權已撤銷。',
      'FAILED':'已確認付款未成功，資源已釋放。'}
    redirect = None
    if row['payment_status'] == 'PAYMENT_PENDING' and not sandbox_released:
        details = conn.execute(text("SELECT details FROM operation_audits WHERE action='PAYMENT_3DS_REDIRECT' AND target_id=:id ORDER BY id DESC LIMIT 1"), {'id': row['order_no']}).scalar_one_or_none()
        if details:
            redirect = payment_url(details.get('paymentUrl'))
    return {'paymentUrl': redirect, 'orderNo': row['order_no'], 'paymentStatus': row['payment_status'], 'bookingNo': booking,
            'status':'CANCELLED' if sandbox_released else booking_status,
            'currency': row['currency'], 'total': row['total'], 'holdId': row['hold_id'],
            'finance':{'captureStatus':row['capture_status'],'capturedAmount':row['captured_amount'],'refundedAmount':None,'netCapturedAmount':None,'settlementStatus':'NOT_CONNECTED'},
            'refunds':[dict(r) for r in conn.execute(text('SELECT id,amount,currency,status,is_captured FROM refunds WHERE order_no=:id ORDER BY created_at'),{'id':row['order_no']}).mappings()],
            'message': 'Sandbox 測試已終止，資源保留已解除；金流結果獨立追蹤。' if sandbox_released else ('預約已取消，請查看付款與退款進度。' if booking_status=='CANCELLED' else messages.get(row['payment_status'],'交易結果查核中。'))}


def event(conn, order_no, kind, now, status=None):
    conn.execute(text('INSERT INTO payment_events(order_no,event_type,provider_status,created_at) VALUES (:id,:kind,:status,:now)'),
                 {'id': order_no, 'kind': kind, 'status': status, 'now': now})


def booking_snapshot(conn, order):
    from app.main import JAPAN
    row = conn.execute(text('''SELECT q.snapshot,s.name store_name,s.address store_address,sl.start_time
      FROM pricing_quotes q JOIN resource_holds h ON h.quote_id=q.id
      JOIN stores s ON s.id=h.store_id JOIN slots sl ON sl.id=h.slot_id
      WHERE q.id=:id'''), {'id': order['quote_id']}).mappings().one()
    draft = row['snapshot']['draft']
    guests = []
    for p in draft['participants']:
        kimono = conn.execute(text('SELECT name FROM kimonos WHERE id=:id'), {'id': p['kimonoId']}).scalar_one()
        belt = conn.execute(text('SELECT name FROM belts WHERE id=:id'), {'id': p.get('beltId')}).scalar_one_or_none()
        guests.append({'role': p['role'], 'kimonoId': p['kimonoId'], 'kimonoName': kimono, 'beltId': p.get('beltId'), 'beltName': belt})
    start = datetime.combine(datetime.fromisoformat(draft['date']).date(), row['start_time'], tzinfo=JAPAN)
    return {'storeId': draft['storeId'], 'storeName': row['store_name'], 'storeAddress': row['store_address'], 'date': draft['date'],
            'startTime': start.isoformat(), 'planId': draft['planId'], 'guests': guests,
            'planName':row['snapshot']['lineItems'][0]['label'],'lineItems':row['snapshot']['lineItems'],
            'currency': order['currency'], 'total': order['total']}


def begin_order(app, uid, body, key):
    # No prime in DB, JSON logs, idempotency hash, or any persistent cache.
    hashed = digest(body.model_dump(exclude={'paymentEnvironment'}) if body.paymentEnvironment == 'sandbox' else body.model_dump())
    with app.state.engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout='5s'"))
        lock(conn, 'owner:' + uid)
        prior = conn.execute(text('SELECT * FROM payment_orders WHERE owner_uid=:uid AND request_key=:key'), {'uid': uid, 'key': key}).mappings().first()
        if prior:
            if prior['request_hash'] != hashed:
                fail('相同付款識別不能用於不同內容。')
            return dict(prior), False
        hold = owned(conn, 'resource_holds', body.holdId, uid)
        lock(conn, 'day:' + hold['store_id'] + ':' + hold['date'].isoformat())
        hold = owned(conn, 'resource_holds', body.holdId, uid, True)
        old_order = conn.execute(text('SELECT * FROM payment_orders WHERE hold_id=:id'), {'id': hold['id']}).mappings().first()
        if old_order:
            if old_order['request_hash'] != hashed:
                fail('此保留已有付款訂單，不能變更付款內容或建立第二筆。')
            return dict(old_order), False
        now = app.state.clock()
        if hold['status'] != 'HELD' or hold['expires_at'] <= now:
            fail('保留已到期或已使用，不能付款。')
        quote = owned(conn, 'pricing_quotes', body.quoteToken, uid)
        if quote['id'] != hold['quote_id'] or quote['currency'] != 'TWD' or quote['total'] <= 0:
            fail('付款報價不符或幣別已更新，請重新取得台幣報價。')
        draft = quote['snapshot']['draft']
        if (not body.acceptedCancellationPolicy or body.cancellationPolicyVersion != POLICY_VERSION or
                not draft['acceptedPolicy']):
            fail('請先確認目前取消退款政策。', 422)
        if body.contact.model_dump() != {k: draft[k] for k in ('name','email','phone')}:
            fail('聯絡資料與已確認報價不符，請返回修改草稿並重新報價。', 422)
        gateway = app.state.payment_gateway
        if not gateway.enabled:
            fail('付款環境尚未設定完成。', 503)
        environment = getattr(gateway, 'environment', 'sandbox')
        if body.paymentEnvironment != environment:
            fail('付款欄位與後端環境不一致，請重新載入並聯絡管理員。', 409)
        number = 'KT' + secrets.token_hex(10).upper()
        bank_id = 'KT' + secrets.token_hex(8).upper()
        row = conn.execute(text('''INSERT INTO payment_orders
          (order_no,owner_uid,hold_id,quote_id,request_key,request_hash,currency,total,merchant_id,bank_transaction_id,
           payment_status,created_at,updated_at,next_check_at,payment_environment)
          VALUES (:no,:uid,:hold,:quote,:key,:hash,'TWD',:total,:merchant,:bank,'PAYMENT_PENDING',:now,:now,:next,:environment) RETURNING *'''),
          {'no': number, 'uid': uid, 'hold': hold['id'], 'quote': quote['id'], 'key': key, 'hash': hashed,
           'environment': environment, 'total': quote['total'], 'merchant': gateway.merchant_id, 'bank': bank_id, 'now': now,
           'next': now + timedelta(seconds=40)}).mappings().one()
        conn.execute(text("UPDATE resource_holds SET status='PAYMENT_PENDING' WHERE id=:id"), {'id': hold['id']})
        event(conn, number, 'ATTEMPT_RESERVED_BEFORE_DISPATCH', now)
        return dict(row), True


def classify_record(order, rows):
    if not rows:
        return 'PAYMENT_PENDING', None, None, 'RECORD_NOT_VISIBLE'
    if len(rows) != 1 or not isinstance(rows[0], dict):
        return 'REVIEW_REQUIRED', None, None, 'AMBIGUOUS_RECORDS'
    record = rows[0]
    status, rec_id = record.get('record_status'), record.get('rec_trade_id')
    if (record.get('order_number') != order['order_no'] or record.get('bank_transaction_id') != order['bank_transaction_id'] or
            record.get('merchant_id') != order['merchant_id'] or record.get('currency') != order['currency'] or
            type(record.get('amount')) is not int or record['amount'] != order['total'] or
            not isinstance(rec_id, str) or not 1 <= len(rec_id) <= 64 or
            (order['rec_trade_id'] and order['rec_trade_id'] != rec_id)):
        return 'REVIEW_REQUIRED', None, None, 'RECORD_MISMATCH'
    if type(status) is not int:
        return 'REVIEW_REQUIRED', None, rec_id, 'INVALID_RECORD_STATUS'
    if status == 1:
        from app.financial_records import capture_amount
        if capture_amount(order, record) != order['total']:
            return 'REVIEW_REQUIRED', status, rec_id, 'FULL_CAPTURE_NOT_CONFIRMED'
        return 'PAID', status, rec_id, None
    if status in (-1, 5):
        return 'FAILED', status, rec_id, None
    if status == 0:
        return 'AUTHORIZED', status, rec_id, None
    if status == 4:
        return 'PAYMENT_PENDING', status, rec_id, 'PROVIDER_PENDING'
    return 'REVIEW_REQUIRED', status, rec_id, 'REFUND_OR_UNSUPPORTED_STATE'


def reconcile(app, order_no):
    # DB lease prevents concurrent browser/worker/callback queries and orders state regressions.
    now = app.state.clock()
    with app.state.engine.begin() as conn:
        order = conn.execute(text('''UPDATE payment_orders SET last_checked_at=:now,next_check_at=:next,
          reconcile_attempts=reconcile_attempts+1 WHERE order_no=:id AND payment_status IN ('PAYMENT_PENDING','AUTHORIZED','PARTIALLY_REFUNDED')
          AND next_check_at<=:now RETURNING *'''), {'id': order_no, 'now': now, 'next': now+timedelta(seconds=45)}).mappings().first()
        if not order:
            return
        order = dict(order)
    try:
        records = app.state.payment_gateway.records(order)
    except ProviderUnavailable:
        return  # Never infer a failed charge from a timeout or empty response.
    outcome, status, rec_id, reason = classify_record(order, records)
    with app.state.engine.begin() as conn:
        lock(conn, 'owner:' + order['owner_uid'])
        current = owned(conn, 'payment_orders', order_no, order['owner_uid'], True)
        if current['payment_status'] not in ('PAYMENT_PENDING','AUTHORIZED','PARTIALLY_REFUNDED'):
            return
        hold = owned(conn, 'resource_holds', current['hold_id'], current['owner_uid'])
        lock(conn, 'day:' + hold['store_id'] + ':' + hold['date'].isoformat())
        hold = owned(conn, 'resource_holds', current['hold_id'], current['owner_uid'], True)
        now = app.state.clock()
        from app.sandbox_release import reconcile_released
        if reconcile_released(conn, current, records, now):
            return
        existing_booking = conn.execute(text('SELECT booking_no FROM bookings WHERE order_no=:id'), {'id':order_no}).scalar_one_or_none()
        refund_in_flight=conn.execute(text("SELECT 1 FROM refunds WHERE order_no=:id AND status IN ('PROCESSING','REVIEW_REQUIRED','SUCCEEDED') LIMIT 1"),{'id':order_no}).first()
        if refund_in_flight:
            from app.financial_records import matches,capture_state,capture_amount
            if len(records)==1 and matches(current,records[0]):
                capture=capture_state(records[0])
                amount=capture_amount(current,records[0])
                if capture!='UNKNOWN':
                    conn.execute(text('''UPDATE payment_orders SET capture_status=CASE WHEN capture_status='CAPTURED' AND :capture='AUTHORIZED' THEN capture_status ELSE :capture END,
                      captured_amount=COALESCE(:amount,captured_amount) WHERE order_no=:id'''),{'id':order_no,'capture':capture,'amount':amount})
            return  # Never regress refund status or recreate a cancelled reservation.
        if existing_booking and outcome in ('FAILED','PAYMENT_PENDING'):
            outcome, reason = ('AUTHORIZED', 'CAPTURE_STILL_PENDING') if outcome == 'PAYMENT_PENDING' else ('REVIEW_REQUIRED', 'FAILURE_AFTER_AUTHORIZATION')
        if outcome in ('AUTHORIZED','PAID'):
            if existing_booking:
                pass
            elif hold['status'] != 'PAYMENT_PENDING':
                outcome, reason = 'REFUND_REQUIRED', 'AUTHORIZED_WITHOUT_PENDING_RESOURCES'
            else:
                try:
                    with conn.begin_nested():
                        # The same row remains allocated continuously: there is no release-and-reacquire gap.
                        number = 'KB' + secrets.token_hex(8).upper()
                        snapshot = booking_snapshot(conn, current)
                        conn.execute(text('''INSERT INTO bookings VALUES (:no,:uid,:order,:hold,'CONFIRMED',CAST(:snapshot AS jsonb),:now)'''),
                                     {'no': number, 'uid': current['owner_uid'], 'order': order_no,
                                      'hold': hold['id'], 'snapshot': json.dumps(snapshot), 'now': now})
                        conn.execute(text("UPDATE resource_holds SET status='CONFIRMED' WHERE id=:id"), {'id': hold['id']})
                        from app.lifecycle import notify
                        booking=conn.execute(text('SELECT * FROM bookings WHERE booking_no=:id'),{'id':number}).mappings().one()
                        from app.operations import allocate_units
                        allocate_units(conn,booking)
                        notify(conn,booking,'BOOKING_CONFIRMED',number+':CONFIRMED',now)
                except HTTPException as exc:
                    if exc.status_code!=409: raise
                    outcome,reason='REFUND_REQUIRED','PHYSICAL_ALLOCATION_UNAVAILABLE'
        elif outcome == 'FAILED':
            if hold['status'] == 'PAYMENT_PENDING':
                conn.execute(text("UPDATE resource_holds SET status='RELEASED' WHERE id=:id"), {'id': hold['id']})
        if outcome=='REFUND_REQUIRED':
            conn.execute(text('''INSERT INTO refunds(id,order_no,amount,currency,status,bank_refund_id,created_at,updated_at)
              VALUES (:id,:order,:amount,'TWD','REQUESTED',:bank,:now,:now)
              ON CONFLICT(order_no) WHERE booking_no IS NULL DO NOTHING'''),
              {'id':'KR'+secrets.token_hex(10).upper(),'order':order_no,'amount':current['total'],'bank':'KR'+secrets.token_hex(8).upper(),'now':now})
            from app.lifecycle import notify_unfulfilled
            notify_unfulfilled(conn,current,now)
        from app.financial_records import matches,capture_state,capture_amount
        captured=capture_state(records[0]) if len(records)==1 and matches(current,records[0]) else 'UNKNOWN'
        amount=capture_amount(current,records[0]) if len(records)==1 and matches(current,records[0]) else None
        conn.execute(text('''UPDATE payment_orders SET payment_status=:status,provider_status=:provider,
          rec_trade_id=COALESCE(:rec,rec_trade_id),review_reason=:reason,updated_at=:now,
          capture_status=CASE WHEN :capture='UNKNOWN' THEN capture_status
            WHEN capture_status='CAPTURED' AND :capture='AUTHORIZED' THEN capture_status ELSE :capture END,
          captured_amount=COALESCE(:amount,captured_amount) WHERE order_no=:id'''),
          {'status': outcome, 'provider': status, 'rec': rec_id, 'reason': reason, 'now': now, 'id': order_no,'capture':captured,'amount':amount})
        event(conn, order_no, 'RECORD_' + outcome, now, status)


def dispatch(app, order, prime, contact):
    # Only the caller which durably inserted the order may reach this function.
    try:
        result = app.state.payment_gateway.pay(order, prime, contact)
    except ProviderUnavailable:
        return
    rec_id = result.get('rec_trade_id')
    provider_status = result.get('status')
    redirect = payment_url(result.get('payment_url')) if type(provider_status) is int and provider_status == 0 else None
    with app.state.engine.begin() as conn:
        # The raw response may include card_secret/card info. Persist only this allowlist.
        if isinstance(rec_id, str) and 1 <= len(rec_id) <= 64:
            conn.execute(text('UPDATE payment_orders SET rec_trade_id=:rec WHERE order_no=:id'), {'rec': rec_id, 'id': order['order_no']})
        if type(provider_status) is int:
            conn.execute(text('UPDATE payment_orders SET provider_status=:status WHERE order_no=:id'), {'status': provider_status, 'id': order['order_no']})
        conn.execute(text('UPDATE payment_orders SET next_check_at=:now WHERE order_no=:id'), {'now': app.state.clock(), 'id': order['order_no']})
        if redirect:
            conn.execute(text('''INSERT INTO operation_audits(actor_uid,action,target_id,details,created_at)
              VALUES (:uid,'PAYMENT_3DS_REDIRECT',:id,CAST(:details AS jsonb),:now)'''),
              {'uid': order['owner_uid'], 'id': order['order_no'],
               'details': json.dumps({'paymentUrl': redirect}), 'now': app.state.clock()})
            # Let the customer visit 3DS before querying the transaction result.
            conn.execute(text('UPDATE payment_orders SET next_check_at=:next WHERE order_no=:id'),
                         {'id': order['order_no'], 'next': app.state.clock() + timedelta(seconds=45)})
        event(conn, order['order_no'], 'PROVIDER_REPLY_REQUIRES_RECORD', app.state.clock(), provider_status if type(provider_status) is int else None)
    if not redirect:
        reconcile(app, order['order_no'])


def install(app):
    from app.booking import write_connection
    from app.main import response
    UID = Annotated[str, Depends(member)]
    DB = Annotated[object, Depends(write_connection)]

    @app.post('/api/payments/tappay/notify', tags=['訂單與預約'])
    def tappay_notify(request: Request, order: str, token: str):
        # The signed URL is order-bound. Callback body/status never establishes success.
        if len(order) > 64 or len(token) != 64:
            raise HTTPException(400, 'Invalid notification')
        with request.app.state.engine.begin() as conn:
            row = conn.execute(text('SELECT * FROM payment_orders WHERE order_no=:id'), {'id': order}).mappings().first()
            try:
                valid = row is not None and hmac.compare_digest(token, notify_token(request.app.state.payment_gateway, row))
            except ProviderUnavailable:
                valid = False
            if not valid:
                raise HTTPException(400, 'Invalid notification')
            # Existing reconciliation lease limits duplicate notifications to one query per 45 seconds.
        reconcile(request.app, order)
        return response({'received': True})

    @app.get('/api/orders',tags=['訂單與預約'])
    def own_orders(request: Request,conn: DB,uid: UID):
        rows=conn.execute(text('SELECT * FROM payment_orders WHERE owner_uid=:uid ORDER BY created_at DESC LIMIT 100'),{'uid':uid}).mappings()
        return response([order_result(conn,r) for r in rows])

    @app.post('/api/bookings', tags=['訂單與預約'])
    def pay(body: PaymentInput, request: Request, uid: UID,
            key: Annotated[str | None, Header(alias='Idempotency-Key')] = None):
        key = key_value(key)
        order, is_new = begin_order(request.app, uid, body, key)
        if is_new:
            dispatch(request.app, order, body.prime, body.contact.model_dump())
        with request.app.state.engine.connect() as conn:
            return response(order_result(conn, owned(conn, 'payment_orders', order['order_no'], uid)))

    @app.get('/api/orders/by-hold/{hold_id}', tags=['訂單與預約'])
    def recover(hold_id: str, request: Request, conn: DB, uid: UID):
        owned(conn, 'resource_holds', hold_id, uid)
        row = conn.execute(text('SELECT * FROM payment_orders WHERE hold_id=:id AND owner_uid=:uid'), {'id': hold_id, 'uid': uid}).mappings().first()
        return response(order_result(conn, row) if row else None)

    @app.get('/api/orders/{order_no}', tags=['訂單與預約'])
    def get_order(order_no: str, request: Request, uid: UID):
        with request.app.state.engine.connect() as conn:
            owned(conn, 'payment_orders', order_no, uid)
        reconcile(request.app, order_no)
        with request.app.state.engine.connect() as conn:
            return response(order_result(conn, owned(conn, 'payment_orders', order_no, uid)))

    @app.get('/api/bookings', tags=['訂單與預約'])
    def bookings(request: Request, conn: DB, uid: UID):
        rows = conn.execute(text('SELECT * FROM bookings WHERE owner_uid=:uid ORDER BY created_at DESC LIMIT 100'), {'uid': uid}).mappings()
        from app.lifecycle import booking_result
        return response([booking_result(conn,r,request.app.state.clock()) for r in rows])

    @app.get('/api/bookings/{booking_no}', tags=['訂單與預約'])
    def detail(booking_no: str, request: Request, conn: DB, uid: UID):
        row = conn.execute(text('SELECT * FROM bookings WHERE booking_no=:id AND owner_uid=:uid'), {'id': booking_no, 'uid': uid}).mappings().first()
        if not row:
            fail('查無本人預約。', 404)
        from app.lifecycle import booking_result
        return response(booking_result(conn,row,request.app.state.clock()))
