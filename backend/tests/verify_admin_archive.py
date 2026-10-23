"""Archive contract only. Fresh isolated DB; injected fake identity/bank, no network providers."""
from datetime import datetime,date,timedelta
from pathlib import Path
import json,uuid
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.database import get_engine
from app.main import JAPAN,create_app
from app.seed_database import load_seeds,import_seeds
from tests.verify_lifecycle import Bank

def main():
 engine=get_engine()
 with engine.connect() as c:
  assert c.execute(text('SELECT current_database()')).scalar_one().endswith('_admin_archive_check')
  assert c.execute(text('SELECT count(*) FROM stores')).scalar_one()==0
 seed=load_seeds(Path('/app/data/seeds'));first=min(date.fromisoformat(s['date']) for s in seed['slots']);import_seeds(engine,seed,first)
 now=datetime.combine(first,datetime.min.time(),JAPAN).replace(hour=8);bank=Bank();bank.captured=True
 app=create_app(engine,lambda:now,lambda token:{'sub':token,'email_verified':True,'email':token+'@example.invalid'},bank)
 with engine.begin() as c:
  for uid,store in [('staff','store-tokyo-asakusa'),('coworker','store-tokyo-asakusa'),('otherstore','store-kyoto-gion')]:
   c.execute(text("INSERT INTO staff_grants VALUES (:uid,:store,'STAFF',false,true)"),{'uid':uid,'store':store})
 checks=[]
 def ok(label,value=True):assert value,label;checks.append(label)
 with TestClient(app) as client:
  def call(method,path,body=None,uid='staff',status=200):
   r=client.request(method,path,json=body,headers={'Authorization':'Bearer '+uid,'Idempotency-Key':str(uuid.uuid4())})
   assert r.status_code==status,(path,r.status_code,r.text)
   return r.json().get('data')
  day=first+timedelta(days=10);slot=next(s for s in seed['slots'] if s['storeId']=='store-tokyo-asakusa' and s['date']==str(day))
  body={'planId':'plan-classic','city':'tokyo','storeId':slot['storeId'],'date':str(day),'slot':slot['id'],'participants':[{'participantId':'g','role':'FEMALE','kimonoId':'kimono-female-01','beltId':None}],'photography':False,'name':'Archive fixture','email':'fixture@example.invalid','phone':'+886900000000','acceptedPolicy':True}
  d=call('POST','/api/booking-drafts',body,uid='owner');q=call('POST','/api/pricing/quote',d,uid='owner');h=call('POST','/api/availability/holds',{'draftId':d['draftId'],'quoteToken':q['quoteToken']},uid='owner')
  o=call('POST','/api/bookings',{'holdId':h['holdId'],'quoteToken':q['quoteToken'],'prime':'fixture-only','contact':{k:body[k] for k in ('name','email','phone')},'cancellationPolicyVersion':'2026-10-19','acceptedCancellationPolicy':True},uid='owner');n=o['bookingNo'];assert n
  bp='/api/admin/bookings/'+n;ap=bp+'/archive'
  def state():
   with engine.connect() as c:
    return [c.execute(text('SELECT to_jsonb(t) FROM '+table+' t ORDER BY to_jsonb(t)::text')).scalars().all() for table in ('payment_orders','resource_holds','unit_allocations','inventory_units','notification_jobs','refunds','rental_records','bookings')]
  before=state()
  call('POST',ap,{'archived':True},status=409)
  call('POST',ap,{'archived':'true'},status=422)
  call('POST',ap,{'archived':True},uid='owner',status=403)
  call('POST',ap,{'archived':False},uid='otherstore',status=403)
  ok('active booking, non-boolean, non-staff and wrong store rejected',state()==before)
  def terminal(status):
   with engine.begin() as c:c.execute(text('UPDATE bookings SET status=:status WHERE booking_no=:n'),{'status':status,'n':n})
  def audits():
   with engine.connect() as c:return c.execute(text("SELECT count(*) FROM operation_audits WHERE target_id=:n AND action IN ('STAFF_ARCHIVE','STAFF_RESTORE')"),{'n':n}).scalar_one()
  for status in ('CANCELLED','REDEEMED'):
   terminal(status);before=state();a=audits()
   r=call('POST',ap,{'archived':True});ok(status+' may archive',r['staffArchived'] and r['status']==status)
   call('POST',ap,{'archived':True});ok(status+' repeat archive idempotent',audits()==a+1)
   ok(status+' shared by same-store colleague',call('GET',bp,uid='coworker')['staffArchived'])
   ok(status+' current view excludes archived',not any(x['bookingNo']==n for x in call('GET','/api/admin/bookings?archived=false')))
   ok(status+' archived view preserves search date',any(x['bookingNo']==n for x in call('GET','/api/admin/bookings?archived=true&date='+str(day))))
   ok(status+' other workflows still include booking',any(x['bookingNo']==n for x in call('GET','/api/admin/bookings')))
   ok(status+' member archive remains independent',not call('GET','/api/bookings/'+n,uid='owner')['memberArchived'])
   r=call('POST',ap,{'archived':False},uid='coworker');call('POST',ap,{'archived':False})
   ok(status+' restore and repeat restore idempotent',not r['staffArchived'] and audits()==a+2)
   ok(status+' restored into current list',any(x['bookingNo']==n for x in call('GET','/api/admin/bookings?archived=false')))
   ok(status+' all booking finance stock rental and notification rows unchanged',state()==before)
  terminal('CANCELLED');call('POST','/api/bookings/'+n+'/archive',{'archived':True},uid='owner')
  call('POST',ap,{'archived':True});call('POST',ap,{'archived':False})
  ok('staff restore cannot undo member archive',call('GET','/api/bookings/'+n,uid='owner')['memberArchived'])
  ok('other store list never reveals archive',call('GET','/api/admin/bookings?archived=true',uid='otherstore')==[])
 print(json.dumps({'passed':True,'checks':checks,'count':len(checks),'externalProviderCalls':0,'databaseOnlyFixture':True},ensure_ascii=False))
if __name__=='__main__':main()
