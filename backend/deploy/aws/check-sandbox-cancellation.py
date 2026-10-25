"""Read-only evidence for the explicitly selected cloud Sandbox test booking."""
import json
from sqlalchemy import text
from app.database import get_engine
from app.tappay import TapPay
from app.financial_records import capture_state

engine=get_engine()
with engine.connect() as conn:
    assert conn.execute(text('SELECT current_database()')).scalar_one()=='kinu_test'
    booking=dict(conn.execute(text('SELECT * FROM bookings WHERE booking_no=:id'),{'id':'KBF5755D43377BCD5B'}).mappings().one())
    order=dict(conn.execute(text('SELECT * FROM payment_orders WHERE order_no=:id'),{'id':booking['order_no']}).mappings().one())
    assert order['payment_environment']=='sandbox' and order['total']==12300
    refunds=[dict(r) for r in conn.execute(text('SELECT status,amount,is_captured,attempts FROM refunds WHERE order_no=:id'),{'id':order['order_no']}).mappings()]
    hold=conn.execute(text('SELECT status FROM resource_holds WHERE id=:id'),{'id':order['hold_id']}).scalar_one()
    active=conn.execute(text('SELECT count(*) FROM unit_allocations WHERE booking_no=:id AND NOT released'),{'id':booking['booking_no']}).scalar_one()
    ticket=conn.execute(text('SELECT token_hash IS NULL AND expires_at IS NULL FROM booking_tickets WHERE booking_no=:id'),{'id':booking['booking_no']}).scalar_one()
records=TapPay('sandbox').records(order)
print(json.dumps({'bookingNo':booking['booking_no'],'bookingStatus':booking['status'],
 'paymentStatus':order['payment_status'],'captureStatus':order['capture_status'],'capturedAmount':order['captured_amount'],
 'holdStatus':hold,'activePhysicalAllocations':active,'ticketInvalidated':ticket,'refunds':refunds,
 'providerRecords':[{'status':r.get('record_status'),'verifiedCaptureState':capture_state(r),'amount':r.get('amount'),
 'history':[{k:h.get(k) for k in ('action','success','is_pending','amount')} for h in r.get('trade_history',[])]} for r in records]},default=str))
