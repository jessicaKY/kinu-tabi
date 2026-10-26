"""Durable, staff-authorized refunds. Never resubmit an uncertain bank action."""
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import text

from app.booking import fail, lock
from app.lifecycle import StaffCancelInput, audit, locked_booking, notify, scope, staff
from app.tappay import ProviderUnavailable


def result(row):
    return {k:row[k] for k in ('id','booking_no','amount','currency','status','created_at','updated_at','is_captured')}


def reserve(app, number, actor, reason):
    with app.state.engine.begin() as conn:
        if number.startswith('KT'):
            order=conn.execute(text('''SELECT p.*,h.store_id FROM payment_orders p JOIN resource_holds h ON h.id=p.hold_id
              WHERE p.order_no=:id'''),{'id':number}).mappings().first()
            if not order:fail('查無付款訂單。',404)
            scope(actor,order['store_id'],refund=True)
            lock(conn,'owner:'+order['owner_uid'])
            conn.execute(text('SELECT order_no FROM payment_orders WHERE order_no=:id FOR UPDATE'),{'id':number})
            booking={'order_no':number,'snapshot':{'storeId':order['store_id']}}
        else:
            booking=locked_booking(conn,number);scope(actor,booking['snapshot']['storeId'],refund=True)
        active=conn.execute(text("SELECT * FROM refunds WHERE order_no=:id AND status IN ('PROCESSING','REVIEW_REQUIRED') ORDER BY created_at LIMIT 1"),{'id':booking['order_no']}).mappings().first()
        if active: return dict(active),None
        row=conn.execute(text('''SELECT * FROM refunds WHERE order_no=:id AND status='REQUESTED'
          ORDER BY created_at FOR UPDATE LIMIT 1'''),{'id':booking['order_no']}).mappings().first()
        if not row:
            prior=conn.execute(text('SELECT * FROM refunds WHERE order_no=:id ORDER BY created_at DESC LIMIT 1'),{'id':booking['order_no']}).mappings().first()
            if not prior: fail('目前沒有可執行的退款申請。')
            return dict(prior),None
        order=conn.execute(text('SELECT * FROM payment_orders WHERE order_no=:id'),{'id':row['order_no']}).mappings().one()
        if not app.state.payment_gateway.enabled or not order['rec_trade_id']: fail('交易尚未完成查核，不能退款。')
        if order['payment_status'] not in ('AUTHORIZED','PAID','PARTIALLY_REFUNDED','REFUND_REQUIRED'): fail('交易狀態需要先查核，不能直接退款。')
        now=app.state.clock()
        conn.execute(text("UPDATE refunds SET status='PROCESSING',actor_uid=:actor,attempts=attempts+1,updated_at=:now,next_check_at=:next WHERE id=:id"),
          {'id':row['id'],'actor':actor['uid'],'now':now,'next':now+timedelta(seconds=45)})
        audit(conn,actor['uid'],booking['snapshot']['storeId'],'REFUND_DISPATCH_RESERVED',row['id'],now,amount=row['amount'],reason=reason)
        return dict(row),dict(order)


def execute(app, number, actor, reason):
    refund,order=reserve(app,number,actor,reason)
    if order is None: return refund
    try:
        reply=app.state.payment_gateway.refund(order,refund)
    except ProviderUnavailable:
        reply=None
    with app.state.engine.begin() as conn:
        status=reply.get('status') if reply else None
        rid=reply.get('refund_id') if reply else None
        captured=reply.get('is_captured') if reply else None
        # Acknowledgement is not bank completion. A malformed success is also unresolved.
        valid=bool(reply and status==0 and reply.get('currency')=='TWD' and
                   type(reply.get('refund_amount')) is int and reply['refund_amount']==refund['amount'] and
                   isinstance(rid,str) and 0<len(rid)<=128 and type(captured) is bool)
        conn.execute(text('''UPDATE refunds SET provider_status=:provider,provider_refund_id=:rid,is_captured=:captured,
          status=:status,updated_at=:now,next_check_at=:now WHERE id=:id AND status='PROCESSING' '''),
          {'id':refund['id'],'provider':status if type(status) is int else None,'rid':rid if valid else None,
           'captured':captured if valid else None,'status':'PROCESSING' if valid else 'REVIEW_REQUIRED','now':app.state.clock()})
    reconcile(app,refund['id'])
    with app.state.engine.connect() as conn:
        return dict(conn.execute(text('SELECT * FROM refunds WHERE id=:id'),{'id':refund['id']}).mappings().one())


def reconcile(app, identifier):
    now=app.state.clock()
    with app.state.engine.begin() as conn:
        row=conn.execute(text('''UPDATE refunds SET next_check_at=:next WHERE id=:id
          AND status IN ('PROCESSING','REVIEW_REQUIRED') AND next_check_at<=:now RETURNING *'''),
          {'id':identifier,'now':now,'next':now+timedelta(seconds=60)}).mappings().first()
        if not row: return
        refund=dict(row)
        order=dict(conn.execute(text('SELECT * FROM payment_orders WHERE order_no=:id'),{'id':row['order_no']}).mappings().one())
    try: records=app.state.payment_gateway.records(order)
    except ProviderUnavailable: return
    if len(records)!=1: return
    record=records[0]
    from app.financial_records import matches as record_matches,capture_state,capture_amount
    if not record_matches(order,record): return
    verified_capture=capture_state(record)
    verified_amount=capture_amount(order,record)
    if verified_capture!='UNKNOWN':
        with app.state.engine.begin() as conn:
            lock(conn,'owner:'+order['owner_uid'])
            conn.execute(text('''UPDATE payment_orders SET capture_status=CASE WHEN capture_status='CAPTURED' AND :capture='AUTHORIZED' THEN capture_status ELSE :capture END,
              captured_amount=COALESCE(:amount,captured_amount),payment_status=CASE WHEN payment_status='AUTHORIZED' AND :capture='CAPTURED' THEN 'PAID' ELSE payment_status END
              WHERE order_no=:id'''),{'id':order['order_no'],'capture':verified_capture,'amount':verified_amount})
    history=record.get('trade_history',[])
    if not isinstance(history,list): return
    matches=[h for h in history if isinstance(h,dict) and
             ((refund['provider_refund_id'] and h.get('refund_id')==refund['provider_refund_id']) or h.get('bank_refund_id')==refund['bank_refund_id']) and
             h.get('action') in (3,5) and type(h.get('amount')) is int and h['amount']==refund['amount']]
    # Full transaction cancellation is conclusive even when its action=5 has no refund_id.
    voided=(record.get('record_status')==5 and refund['amount']==order['total'] and refund['is_captured'] is not True)
    if voided:
        success=True
    else:
        if len(matches)!=1 or matches[0].get('is_pending') is not False: return
        success=matches[0].get('success')
        if type(success) is not bool: return
    with app.state.engine.begin() as conn:
        lock(conn,'owner:'+order['owner_uid'])
        conn.execute(text('SELECT order_no FROM payment_orders WHERE order_no=:id FOR UPDATE'),{'id':order['order_no']})
        current=conn.execute(text('SELECT * FROM refunds WHERE id=:id FOR UPDATE'),{'id':identifier}).mappings().one()
        if current['status'] not in ('PROCESSING','REVIEW_REQUIRED'): return
        state='SUCCEEDED' if success else 'FAILED'
        captured=capture_state(record)
        if captured=='UNKNOWN':captured=order['capture_status']
        conn.execute(text('''UPDATE refunds SET status=:status,updated_at=:now,
          is_captured=COALESCE(is_captured,:captured) WHERE id=:id'''),
          {'id':identifier,'status':state,'now':now,'captured':True if captured=='CAPTURED' else False if captured in ('AUTHORIZED','VOIDED') else None})
        if success:
            total=conn.execute(text("SELECT COALESCE(sum(amount),0) FROM refunds WHERE order_no=:id AND status='SUCCEEDED'"),{'id':order['order_no']}).scalar_one()
            if total>order['total']: fail('退款紀錄超出訂單總額，須人工查核。')
            payment=('VOIDED' if record.get('record_status')==5 else 'REFUNDED') if total==order['total'] else 'PARTIALLY_REFUNDED'
            conn.execute(text('''UPDATE payment_orders SET payment_status=:status,updated_at=:now,
              capture_status=CASE WHEN :capture='UNKNOWN' THEN capture_status ELSE :capture END,
              captured_amount=COALESCE(:amount,captured_amount) WHERE order_no=:id'''),
              {'id':order['order_no'],'status':payment,'now':now,'capture':captured,'amount':capture_amount(order,record)})
            if total==order['total'] and not current['booking_no']:
                hold=conn.execute(text('SELECT store_id,date FROM resource_holds WHERE id=:id'),{'id':order['hold_id']}).mappings().one()
                lock(conn,'day:'+hold['store_id']+':'+hold['date'].isoformat())
                conn.execute(text("UPDATE resource_holds SET status='RELEASED' WHERE id=:id AND status='PAYMENT_PENDING'"),{'id':order['hold_id']})
        if current['booking_no']:
            booking=conn.execute(text('SELECT * FROM bookings WHERE booking_no=:id'),{'id':current['booking_no']}).mappings().one()
            notify(conn,booking,'REFUND_'+state,identifier+':'+state,now,refundAmount=current['amount'])
            audit(conn,current['actor_uid'] or 'SYSTEM',booking['snapshot']['storeId'],'REFUND_'+state,identifier,now,amount=current['amount'])


def install(app):
    from app.main import response
    STAFF=Annotated[dict,Depends(staff)]

    @app.post('/api/admin/bookings/{number}/refunds')
    @app.post('/api/admin/orders/{number}/refunds')
    def refund(number: str,body: StaffCancelInput,request: Request,actor: STAFF):
        if not body.confirmed: fail('請確認執行退款。',422)
        row=execute(request.app,number,actor,body.reason)
        return response({**result(row),'refundId':row['id'],'message':'退款已送出或正在查核，只有銀行結果確認後才顯示完成。'})

    @app.get('/api/admin/refunds/{identifier}')
    def query(identifier: str,request: Request,actor: STAFF):
        with request.app.state.engine.connect() as conn:
            row=conn.execute(text('''SELECT r.*,h.store_id FROM refunds r JOIN payment_orders p ON p.order_no=r.order_no
              JOIN resource_holds h ON h.id=p.hold_id WHERE r.id=:id'''),{'id':identifier}).mappings().first()
            if not row: fail('查無退款紀錄。',404)
            scope(actor,row['store_id'],refund=True)
        reconcile(request.app,identifier)
        with request.app.state.engine.connect() as conn:
            row=conn.execute(text('SELECT * FROM refunds WHERE id=:id'),{'id':identifier}).mappings().one()
            return response(result(row))
