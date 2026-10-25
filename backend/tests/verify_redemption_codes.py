"""Only new code redemption and QR coexistence; isolated DB and injected bank. No live provider."""
from datetime import datetime,date,timedelta
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import os,re,uuid
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.database import get_engine
from app.main import JAPAN,create_app
from app.seed_database import load_seeds,import_seeds
from app.lifecycle import redemption_code
from tests.verify_lifecycle import Bank

def main():
 engine=get_engine()
 with engine.connect() as c:
  assert c.execute(text('SELECT current_database()')).scalar_one().endswith('_redemption_code_check')
  assert c.execute(text('SELECT count(*) FROM stores')).scalar_one()==0
 seed=load_seeds(Path('/app/data/seeds'));first=min(date.fromisoformat(s['date']) for s in seed['slots']);import_seeds(engine,seed,first)
 initial=datetime.combine(first,datetime.min.time(),JAPAN).replace(hour=8);clock=[initial]
 secret='redemption-code-isolated-secret-over-32-characters';os.environ['VOUCHER_SIGNING_SECRET']=secret
 os.environ['RETENTION_DIRECTORY']='/tmp/redemption-code-isolated-retention'
 bank=Bank();bank.captured=True
 app=create_app(engine,lambda:clock[0],lambda token:{'sub':token,'email_verified':True,'email':token+'@example.invalid'},bank)
 with engine.begin() as c:
  for uid,store in [('admin','store-tokyo-asakusa'),('otherstaff','store-kyoto-gion')]:
   c.execute(text("INSERT INTO staff_grants VALUES (:uid,:store,'ADMIN',false,true)"),{'uid':uid,'store':store})
 checks=[]
 def ok(label,value=True):assert value,label;checks.append(label)
 with TestClient(app) as client:
  def call(method,path,body=None,uid='owner',status=200):
   r=client.request(method,path,json=body,headers={'Authorization':'Bearer '+uid,'Idempotency-Key':str(uuid.uuid4())})
   assert r.status_code==status,(method,path,r.status_code,r.text)
   return r.json().get('data')
  index=[5]
  def booking(checked=True):
   clock[0]=initial;index[0]+=1;day=first+timedelta(days=index[0]);slot=next(s for s in seed['slots'] if s['storeId']=='store-tokyo-asakusa' and s['date']==str(day))
   body={'planId':'plan-classic','city':'tokyo','storeId':slot['storeId'],'date':str(day),'slot':slot['id'],'participants':[{'participantId':'g','role':'FEMALE','kimonoId':'kimono-female-01','beltId':None}],'photography':False,'name':'Isolated code fixture','email':'fixture@example.invalid','phone':'+886900000000','acceptedPolicy':True}
   d=call('POST','/api/booking-drafts',body);q=call('POST','/api/pricing/quote',d);h=call('POST','/api/availability/holds',{'draftId':d['draftId'],'quoteToken':q['quoteToken']})
   order=call('POST','/api/bookings',{'holdId':h['holdId'],'quoteToken':q['quoteToken'],'prime':'fixture-only','contact':{k:body[k] for k in ('name','email','phone')},'cancellationPolicyVersion':'2026-10-19','acceptedCancellationPolicy':True})
   number=order['bookingNo'];detail=call('GET','/api/bookings/'+number);clock[0]=datetime.fromisoformat(detail['startTime'])
   voucher=call('GET','/api/bookings/'+number+'/voucher')
   if checked:call('POST','/api/admin/bookings/'+number+'/check-in',{'identityConfirmed':True},uid='admin')
   return number,order,voucher
  def redeem(number,code=None,qr=None,status=200,uid='admin',identity=True):
   body={'bookingNo':number,'identityConfirmed':identity}
   if code is not None:body['redemptionCode']=code
   if qr is not None:body['qrPayload']=qr
   return call('POST','/api/admin/vouchers/redeem',body,uid=uid,status=status)
  n,o,v=booking(False)
  ok('member receives six digits and same expiry as QR',bool(re.fullmatch('[0-9]{6}',v['redemptionCode'])) and v['codeExpiresAt']==v['qrExpiresAt'])
  ok('code stable while ticket bucket unchanged',call('GET','/api/bookings/'+n+'/voucher')['redemptionCode']==v['redemptionCode'])
  ok('derivation preserves leading zero',any(redemption_code(secret,'fixture',i).startswith('0') for i in range(100)))
  call('GET','/api/bookings/'+n+'/voucher',uid='other',status=404)
  ok('new code remains member-only')
  for code in ['12345','1234567','１２３４５６','abcdef',123456]:redeem(n,code=code,status=422)
  redeem(n,status=422);redeem(n,code=v['redemptionCode'],qr=v['qrPayload'],status=422)
  ok('malformed code and ambiguous credentials rejected')
  redeem(n,code=v['redemptionCode'],identity=False,status=422);redeem(n,code=v['redemptionCode'],uid='otherstaff',status=403)
  redeem(n,code=v['redemptionCode'],status=409)
  ok('code requires identity store scope and completed checkin')
  call('POST','/api/admin/bookings/'+n+'/check-in',{'identityConfirmed':True},uid='admin')
  with engine.begin() as c:c.execute(text("UPDATE payment_orders SET payment_status='AUTHORIZED',capture_status='AUTHORIZED',captured_amount=0 WHERE order_no=:id"),{'id':o['orderNo']})
  call('GET','/api/bookings/'+n+'/voucher',status=409);redeem(n,code=v['redemptionCode'],status=409)
  ok('new code cannot bypass actual collected-payment requirement')
  with engine.begin() as c:c.execute(text("UPDATE payment_orders SET payment_status='PAID',capture_status='CAPTURED',captured_amount=total WHERE order_no=:id"),{'id':o['orderNo']})
  ok('valid code redeems paid checked-in booking',redeem(n,code=v['redemptionCode'])['status']=='REDEEMED')
  redeem(n,qr=v['qrPayload'],status=409);redeem(n,code=v['redemptionCode'],status=409)
  ok('code redemption invalidates both QR and code')
  n,o,v=booking();ok('existing scanner QR path remains accepted',redeem(n,qr=v['qrPayload'])['status']=='REDEEMED');redeem(n,code=v['redemptionCode'],status=409)
  ok('QR redemption invalidates manual code')
  n,o,v=booking();wrong='000000' if v['redemptionCode']!='000000' else '111111'
  for _ in range(5):redeem(n,code=wrong,status=409)
  with engine.connect() as c:
   audits=c.execute(text("SELECT details FROM operation_audits WHERE target_id=:id AND action='REDEEM_CODE_FAILED'"),{'id':n}).scalars().all()
   ok('failed-attempt audits persist and contain no plaintext code',len(audits)==5 and all(set(a)=={'bucket'} for a in audits))
  redeem(n,code=v['redemptionCode'],status=429)
  ok('five failures block further guesses in current bucket')
  ok('manual lockout does not disable valid scanner ticket',redeem(n,qr=v['qrPayload'])['status']=='REDEEMED')
  n,o,v=booking();old=v['redemptionCode'];clock[0]=datetime.fromisoformat(v['codeExpiresAt'])
  redeem(n,code=old,status=409);ok('code expires at exact server deadline')
  fresh=call('GET','/api/bookings/'+n+'/voucher');redeem(n,code=old,status=409)
  ok('refresh replaces expired code',fresh['redemptionCode']!=old)
  ok('fresh code succeeds after expiry',redeem(n,code=fresh['redemptionCode'])['status']=='REDEEMED')
  n,o,v=booking();code_a=v['redemptionCode'];n2,o2,v2=booking();redeem(n2,code=code_a,status=409)
  ok('code bound to selected booking')
  with engine.begin() as c:c.execute(text("UPDATE bookings SET status='CANCELLED' WHERE booking_no=:id"),{'id':n2})
  redeem(n2,code=v2['redemptionCode'],status=409);ok('cancelled booking cannot use manual code')
  n,o,v=booking();wrong='000000' if v['redemptionCode']!='000000' else '111111'
  for _ in range(5):redeem(n,code=wrong,status=409)
  clock[0]=datetime.fromisoformat(v['codeExpiresAt']);fresh=call('GET','/api/bookings/'+n+'/voucher')
  ok('new bucket resets guess limit',redeem(n,code=fresh['redemptionCode'])['status']=='REDEEMED')
  n,o,v=booking()
  def race(credential):return client.post('/api/admin/vouchers/redeem',json={'bookingNo':n,'identityConfirmed':True,**credential},headers={'Authorization':'Bearer admin'}).status_code
  with ThreadPoolExecutor(max_workers=2) as pool:statuses=list(pool.map(race,[{'redemptionCode':v['redemptionCode']},{'qrPayload':v['qrPayload']}]))
  ok('simultaneous QR and manual redemption allow exactly one winner',sorted(statuses)==[200,409])
  with engine.connect() as c:ok('one shared redemption audit',c.execute(text("SELECT count(*) FROM operation_audits WHERE target_id=:id AND action='REDEEM'"),{'id':n}).scalar_one()==1)
 print(f'{len(checks)} targeted redemption-code checks passed; fake bank only, no live charges')
 for label in checks:print('PASS '+label)
if __name__=='__main__':main()
