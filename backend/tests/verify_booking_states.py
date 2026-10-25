"""Only changed ticket/state rules and the reported whole-day stock risk; fake bank, fresh DB."""
from datetime import datetime,date,timedelta
from pathlib import Path
import json,os,uuid
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.database import get_engine
from app.main import create_app,JAPAN
from app.seed_database import load_seeds,import_seeds
from tests.verify_lifecycle import Bank

def main():
 engine=get_engine()
 with engine.connect() as c:
  assert c.execute(text('SELECT current_database()')).scalar_one().endswith('_booking_states_check')
  assert c.execute(text('SELECT count(*) FROM stores')).scalar_one()==0
 seeds=load_seeds(Path('/app/data/seeds'));first=min(date.fromisoformat(s['date']) for s in seeds['slots']);import_seeds(engine,seeds,first)
 initial=datetime.combine(first,datetime.min.time(),JAPAN).replace(hour=8);clock=[initial]
 os.environ['VOUCHER_SIGNING_SECRET']='isolated-booking-states-secret-over-thirty-two-characters'
 bank=Bank();app=create_app(engine,lambda:clock[0],lambda token:{'sub':token,'email_verified':True},bank)
 checks=[]
 def ok(label,condition=True):assert condition,label;checks.append(label)
 with engine.begin() as c:
  c.execute(text("INSERT INTO staff_grants VALUES ('admin','store-tokyo-asakusa','ADMIN',true,true)"))
  c.execute(text("UPDATE kimono_inventory SET quantity=1 WHERE kimono_id='kimono-female-01'"))
  c.execute(text("DELETE FROM inventory_units WHERE resource_id='kimono-female-01' AND id NOT LIKE '%-001'"))
 with TestClient(app) as client:
  def call(method,path,body=None,uid='owner',status=200):
   r=client.request(method,path,json=body,headers={'Authorization':'Bearer '+uid,'Idempotency-Key':str(uuid.uuid4())})
   assert r.status_code==status,(path,r.status_code,r.text)
   return r.json().get('data')
  def draft(day,time='10:00',photo=False,uid='owner'):
   slot=next(s for s in seeds['slots'] if s['storeId']=='store-tokyo-asakusa' and s['date']==str(day) and s['startTime']==time)
   body={'planId':'plan-classic','city':'tokyo','storeId':slot['storeId'],'date':str(day),'slot':slot['id'],'participants':[{'participantId':'g','role':'FEMALE','kimonoId':'kimono-female-01','beltId':None}],'photography':photo,'name':'Isolated state fixture','email':'fixture@example.invalid','phone':'+886900000000','acceptedPolicy':True}
   return call('POST','/api/booking-drafts',body,uid),body
  def book(offset,photo=False):
   clock[0]=initial;day=first+timedelta(days=offset);d,body=draft(day,photo=photo)
   q=call('POST','/api/pricing/quote',d);h=call('POST','/api/availability/holds',{'draftId':d['draftId'],'quoteToken':q['quoteToken']})
   o=call('POST','/api/bookings',{'holdId':h['holdId'],'quoteToken':q['quoteToken'],'prime':'fake-only','contact':{k:body[k] for k in ('name','email','phone')},'cancellationPolicyVersion':'2026-10-19','acceptedCancellationPolicy':True})
   assert o['bookingNo'];return '/api/bookings/'+o['bookingNo'],o,day
  def remaining(day,store='store-tokyo-asakusa'):
   return next(i.get('remaining_quantity',i.get('remainingQuantity')) for i in call('GET',f'/api/stores/{store}/inventory?date={day}') if i.get('resource_id',i.get('resourceId'))=='kimono-female-01')
  bp,o,day=book(10);n=o['bookingNo'];b=call('GET',bp);v=call('GET',bp+'/voucher')
  ok('authorization confirms booking and opens both QR and code',b['ticketEligible'] and len(v['redemptionCode'])==6 and v['qrPayload'].startswith('KT1.'))
  ok('10am sole garment reserves the whole store day',remaining(day)==0)
  ok('another day and another store retain their own stock',remaining(day+timedelta(days=1))==1 and remaining(day,'store-kyoto-gion')>0)
  d,body=draft(day,'12:00',uid='second')
  r=client.post('/api/pricing/quote',json=d,headers={'Authorization':'Bearer second'})
  if r.status_code==200:
   q=r.json()['data'];call('POST','/api/availability/holds',{'draftId':d['draftId'],'quoteToken':q['quoteToken']},uid='second',status=409)
  else:assert r.status_code==409,r.text
  ok('noon cannot reserve the same garment and never reaches fake payment',bank.payments==1)
  clock[0]=datetime.fromisoformat(b['startTime']);v=call('GET',bp+'/voucher');call('POST','/api/admin/bookings/'+n+'/check-in',{'identityConfirmed':True},uid='admin')
  ok('checkin keeps both ticket methods valid',call('GET',bp)['ticketEligible'])
  call('POST','/api/admin/vouchers/redeem',{'bookingNo':n,'identityConfirmed':True,'redemptionCode':v['redemptionCode']},uid='admin')
  ok('redemption disables eligibility',not call('GET',bp)['ticketEligible'])
  call('GET',bp+'/voucher',status=409);call('POST','/api/admin/vouchers/redeem',{'bookingNo':n,'identityConfirmed':True,'qrPayload':v['qrPayload']},uid='admin',status=409)
  ok('saved QR cannot redeem after code redemption')
  with engine.begin() as c:
   c.execute(text("UPDATE bookings SET status='COMPLETED' WHERE booking_no=:n"),{'n':n})
   c.execute(text("UPDATE inventory_units SET status='AVAILABLE' WHERE id IN (SELECT unit_id FROM unit_allocations WHERE booking_no=:n)"),{'n':n})
  ok('even a returned and ready garment is not rented twice that day',remaining(day)==0)
  bp,o,day=book(11,photo=True);n=o['bookingNo'];v=call('GET',bp+'/voucher')
  b=call('POST','/api/admin/bookings/'+n+'/weather-cancellation',{'confirmed':True,'reason':'fixture photography cancellation'},uid='admin')
  ok('partial refund request preserves service and ticket',b['status']=='CONFIRMED' and b['refunds'][0]['status']=='REQUESTED' and b['ticketEligible'])
  # A confirmed partial adjustment on the existing verified authorization (not a new payment).
  with engine.begin() as c:
   c.execute(text("UPDATE refunds SET status='SUCCEEDED',is_captured=false WHERE booking_no=:n"),{'n':n})
   c.execute(text("UPDATE payment_orders SET payment_status='PARTIALLY_REFUNDED' WHERE order_no=:n"),{'n':o['orderNo']})
  ok('partial refund before capture retains authenticated ticket eligibility',call('GET',bp)['ticketEligible'])
  call('GET',bp+'/voucher')
  with engine.begin() as c:
   total=c.execute(text('SELECT total FROM payment_orders WHERE order_no=:n'),{'n':o['orderNo']}).scalar_one()
   refunded=c.execute(text('SELECT sum(amount) FROM refunds WHERE booking_no=:n'),{'n':n}).scalar_one()
   c.execute(text("UPDATE payment_orders SET capture_status='CAPTURED',captured_amount=:amount WHERE order_no=:n"),{'n':o['orderNo'],'amount':total-refunded})
  ok('partial pre-capture refund plus reduced capture still covers retained service',call('GET',bp)['ticketEligible'])
  bp,o,day=book(12);n=o['bookingNo'];v=call('GET',bp+'/voucher')
  b=call('POST',bp+'/cancel',{'confirmed':True,'quotedRefundAmount':call('GET',bp+'/cancellation-quote')['amount']})
  ok('full cancellation disables ticket at refund request, before bank completion',b['status']=='CANCELLED' and b['refunds'][0]['status']=='REQUESTED' and not b['ticketEligible'])
  call('GET',bp+'/voucher',status=409)
  clock[0]=datetime.combine(day,datetime.min.time(),JAPAN).replace(hour=10)
  for credential in [{'qrPayload':v['qrPayload']},{'redemptionCode':v['redemptionCode']}]:call('POST','/api/admin/vouchers/redeem',{'bookingNo':n,'identityConfirmed':True,**credential},uid='admin',status=409)
  ok('both saved credentials fail immediately after full cancellation')
  bp,o,day=book(13);n=o['bookingNo'];clock[0]=datetime.fromisoformat(call('GET',bp)['startTime'])-timedelta(days=1)
  b=call('POST',bp+'/cancel',{'confirmed':True,'quotedRefundAmount':0})
  ok('nonrefundable cancellation retains money state but revokes ticket',b['paymentStatus']=='AUTHORIZED' and not b['refunds'] and not b['ticketEligible'])
  bp,o,day=book(14);clock[0]=datetime.combine(day+timedelta(days=1),datetime.min.time(),JAPAN)
  b=call('GET',bp)
  ok('expiry is immediate without waiting for a worker',b['displayStatus']=='NO_SHOW' and not b['ticketEligible'])
  call('GET',bp+'/voucher',status=409)
  ok('expired voucher cannot be reissued')
 print(json.dumps({'passed':True,'checks':checks,'count':len(checks),'realProviderCalls':0},indent=2))

if __name__=='__main__':main()
