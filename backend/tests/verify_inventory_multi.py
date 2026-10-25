"""Changed inventory contracts only. Synthetic SQL fixtures, no bank/checkin/rental requests."""
from pathlib import Path
from datetime import date,datetime,timedelta
import json,uuid
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.database import get_engine
from app.main import create_app,JAPAN
from app.seed_database import load_seeds,import_seeds
from app.operations import sync_units,allocate_units

def main():
 engine=get_engine()
 with engine.connect() as c:
  assert c.execute(text('SELECT current_database()')).scalar_one().endswith('_inventory_multi_check')
  assert c.execute(text('SELECT count(*) FROM stores')).scalar_one()==0
 seeds=load_seeds(Path('/app/data/seeds'));day=min(date.fromisoformat(s['date']) for s in seeds['slots']);import_seeds(engine,seeds,day)
 now=datetime.combine(day,datetime.min.time(),JAPAN).replace(hour=8)
 with engine.begin() as c:
  c.execute(text("UPDATE kimono_inventory SET quantity=5 WHERE kimono_id='kimono-female-01' AND store_id='store-tokyo-asakusa'"));sync_units(c)
  c.execute(text("INSERT INTO staff_grants VALUES ('admin','store-tokyo-asakusa','ADMIN',false,true)"))
 app=create_app(engine,lambda:now,lambda token:{'sub':token,'email_verified':True});checks=[]
 def ok(name,value=True):assert value,name;checks.append(name)
 with TestClient(app) as client:
  def call(method,path,body=None,status=200,uid='admin'):
   r=client.request(method,path,json=body,headers={'Authorization':'Bearer '+uid,'Idempotency-Key':str(uuid.uuid4())})
   assert r.status_code==status,(path,r.status_code,r.text)
   return r.json().get('data')
  def rows(d=day):return [r for r in call('GET',f'/api/admin/inventory?current=true&storeId=store-tokyo-asakusa&date={d}') if r['resourceId']=='kimono-female-01']
  def patch(identifier,state,status=200):return call('PATCH','/api/admin/inventory/'+identifier,{'status':state,'reason':'isolated multi-unit case'},status)
  def hold(uid,d=day,quantity=1):
   slot=next(s for s in seeds['slots'] if s['storeId']=='store-tokyo-asakusa' and s['date']==str(d))
   body={'planId':'plan-classic','city':'tokyo','storeId':slot['storeId'],'date':str(d),'slot':slot['id'],'participants':[{'participantId':str(i),'role':'FEMALE','kimonoId':'kimono-female-01','beltId':None} for i in range(quantity)],'photography':False,'name':'Fixture','email':'fixture@example.invalid','phone':'+886900000000','acceptedPolicy':True}
   draft=call('POST','/api/booking-drafts',body,uid=uid);q=call('POST','/api/pricing/quote',draft,uid=uid)
   h=call('POST','/api/availability/holds',{'draftId':draft['draftId'],'quoteToken':q['quoteToken']},uid=uid)
   return h['holdId']
  ok('five copies start available',len(rows())==5 and all(r['availability']=='AVAILABLE' for r in rows()))
  h=hold('one');r=rows();ok('one pending promise occupies one of five',sum(x['availability']=='RESERVED' for x in r)==1 and sum(x['availability']=='AVAILABLE' for x in r)==4)
  patch(r[-1]['inventoryId'],'CLEANING');ok('spare piece may be cleaned with a pending reservation',sum(x['status']=='CLEANING' for x in rows())==1)
  patch(r[-1]['inventoryId'],'AVAILABLE')
  h2=hold('two',quantity=2);ok('multi-quantity hold occupies exactly three in total',sum(x['availability']=='RESERVED' for x in rows())==3)
  for x in r[-2:]:patch(x['inventoryId'],'MAINTENANCE')
  patch(r[0]['inventoryId'],'CLEANING',409);ok('cannot reduce below all active holds')
  for x in r[-2:]:patch(x['inventoryId'],'AVAILABLE')
  with engine.begin() as c:
   c.execute(text("UPDATE resource_holds SET status='PAYMENT_PENDING' WHERE id=:id"),{'id':h2})
  ok('payment-pending quantities retained',sum(x['availability']=='RESERVED' for x in rows())==3)
  # Manufacture one confirmed booking locally without running any payment/checkin flow.
  with engine.begin() as c:
   hr=c.execute(text('SELECT * FROM resource_holds WHERE id=:id'),{'id':h}).mappings().one();q=c.execute(text('SELECT * FROM pricing_quotes WHERE id=:id'),{'id':hr['quote_id']}).mappings().one()
   args={'id':'ORDER-MULTI','h':h,'q':q['id'],'uid':hr['owner_uid'],'now':now,'total':q['total'],'snapshot':json.dumps({'storeId':'store-tokyo-asakusa','date':str(day)})}
   c.execute(text("""INSERT INTO payment_orders(order_no,owner_uid,hold_id,quote_id,request_key,request_hash,currency,total,merchant_id,bank_transaction_id,payment_status,created_at,updated_at,next_check_at,payment_environment)
    VALUES(:id,:uid,:h,:q,'fixture','fixture','TWD',:total,'fixture',:id,'AUTHORIZED',:now,:now,:now,'sandbox')"""),args)
   c.execute(text("INSERT INTO bookings VALUES ('KBMULTI',:uid,:id,:h,'CONFIRMED',CAST(:snapshot AS jsonb),:now)"),args)
   c.execute(text("UPDATE resource_holds SET status='CONFIRMED' WHERE id=:id"),{'id':h})
   booking=c.execute(text("SELECT * FROM bookings WHERE booking_no='KBMULTI'")).mappings().one();allocate_units(c,booking)
  r=rows();assigned=next(x for x in r if any(a['bookingNo']=='KBMULTI' for a in x['allocations']))
  ok('confirmed reservation appears only on assigned piece',sum(any(a.get('bookingNo')=='KBMULTI' for a in x['reservations']) for x in r)==1)
  patch(assigned['inventoryId'],'CLEANING',409);ok('assigned piece cannot enter maintenance despite spare copies')
  free=next(x for x in r if x['inventoryId']!=assigned['inventoryId']);patch(free['inventoryId'],'CLEANING');patch(free['inventoryId'],'AVAILABLE');ok('unassigned spare can enter and leave cleaning')
  with engine.begin() as c:
   c.execute(text("UPDATE bookings SET status='RENTED' WHERE booking_no='KBMULTI'"));c.execute(text("UPDATE inventory_units SET status='RENTED' WHERE id=:id"),{'id':assigned['inventoryId']})
  r=rows();ok('borrowed state reaches reservation display without extra reservation',next(x for x in r if x['inventoryId']==assigned['inventoryId'])['reservations'][0]['bookingStatus']=='RENTED' and sum(len(x['reservations']) for x in r)==3)
  patch(assigned['inventoryId'],'AVAILABLE',409);ok('rental cannot be bypassed via maintenance')
  with engine.begin() as c:
   c.execute(text("UPDATE bookings SET status='RETURNED' WHERE booking_no='KBMULTI'"));c.execute(text("UPDATE inventory_units SET status='CLEANING' WHERE id=:id"),{'id':assigned['inventoryId']})
  ok('returned label supplied on exact piece',next(x for x in rows() if x['inventoryId']==assigned['inventoryId'])['reservations'][0]['bookingStatus']=='RETURNED')
  patch(assigned['inventoryId'],'AVAILABLE')
  ok('completed booking retains same-day reservation',next(x for x in rows() if x['inventoryId']==assigned['inventoryId'])['availability']=='RESERVED')
  ok('other date contains no current-day promises',all(not x['reservations'] for x in rows(day+timedelta(days=1))))
  future=hold('future',day+timedelta(days=1),quantity=2)
  # Current day requires three units; future requires two. Keep both promises covered.
  for x in [x for x in rows() if x['inventoryId']!=assigned['inventoryId']][-2:]:patch(x['inventoryId'],'CLEANING')
  candidate=next(x for x in rows() if x['status']=='AVAILABLE' and x['inventoryId']!=assigned['inventoryId']);patch(candidate['inventoryId'],'MAINTENANCE',409)
  ok('capacity check covers promised days and does not double subtract assigned completed stock')
  call('GET','/api/admin/inventory?current=true&storeId=store-kyoto-gion',status=403);ok('store boundary retained')
 print(json.dumps({'passed':True,'checks':checks,'count':len(checks),'providerCalls':0,'checkinCalls':0,'productionWrites':0},indent=2))
if __name__=='__main__':main()
