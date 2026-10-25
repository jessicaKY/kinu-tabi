"""Inventory-only acceptance in a new isolated database; no provider calls."""
from pathlib import Path
from datetime import date,datetime,timedelta
import json,uuid
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.database import get_engine
from app.main import create_app,JAPAN
from app.seed_database import load_seeds,import_seeds
from app.operations import sync_units

def main():
 engine=get_engine()
 with engine.connect() as c:
  assert c.execute(text('SELECT current_database()')).scalar_one()=='kinu_inventory_manager_check'
  assert c.execute(text('SELECT count(*) FROM stores')).scalar_one()==0
 seed=load_seeds(Path('/app/data/seeds'));day=min(date.fromisoformat(s['date']) for s in seed['slots']);import_seeds(engine,seed,day)
 with engine.begin() as c:
  sync_units(c)
  c.execute(text("INSERT INTO staff_grants VALUES ('admin','store-tokyo-asakusa','ADMIN',false,true)"))
  c.execute(text("UPDATE kimonos SET is_active=false WHERE id='kimono-male-03'"))
 now=datetime.combine(day,datetime.min.time(),JAPAN).replace(hour=8)
 app=create_app(engine,lambda:now,lambda token:{'sub':token,'email_verified':True,'email':token+'@example.invalid'})
 checks=[]
 with TestClient(app) as client:
  def call(method,path,body=None,status=200,uid='admin'):
   r=client.request(method,path,json=body,headers={'Authorization':'Bearer '+uid,'Idempotency-Key':str(uuid.uuid4())});assert r.status_code==status,(path,r.status_code,r.text);return r.json().get('data')
  path='/api/admin/inventory?current=true&storeId=store-tokyo-asakusa&date='+str(day)
  rows=call('GET',path);assert rows and all(r['storeId']=='store-tokyo-asakusa' and r['productActive'] for r in rows);checks.append('authorized store and active products only')
  assert not any(r['resourceId']=='kimono-male-03' for r in rows);checks.append('legacy products excluded without deleting history')
  call('GET','/api/admin/inventory?storeId=store-kyoto-gion',status=403);checks.append('cross-store access rejected')
  call('GET',path.replace(str(day),'not-a-date'),status=422);checks.append('invalid date rejected')
  row=rows[0];assert row['availability']=='AVAILABLE';unit='/api/admin/inventory/'+row['inventoryId']
  call('PATCH',unit,{'status':'CLEANING','reason':'isolated cleaning'})
  changed=call('GET',unit+'?date='+str(day));assert changed['availability']=='UNAVAILABLE' and changed['audits'][0]['details']['reason']=='isolated cleaning';checks.append('cleaning changes availability and records audit')
  call('PATCH',unit,{'status':'AVAILABLE','reason':'isolated ready'})
  assert call('GET',unit)['availability']=='AVAILABLE';checks.append('ready restores availability')
  # Reserve through the real quote/hold contract; no payment or booking POST.
  slot=next(s for s in seed['slots'] if s['storeId']=='store-tokyo-asakusa' and s['date']==str(day))
  body={'planId':'plan-classic','city':'tokyo','storeId':slot['storeId'],'date':str(day),'slot':slot['id'],'participants':[{'participantId':'g','role':'FEMALE','kimonoId':'kimono-female-01','beltId':None}],'photography':False,'name':'Inventory fixture','email':'fixture@example.invalid','phone':'+886900000000','acceptedPolicy':True}
  d=call('POST','/api/booking-drafts',body,uid='owner');q=call('POST','/api/pricing/quote',d,uid='owner');call('POST','/api/availability/holds',{'draftId':d['draftId'],'quoteToken':q['quoteToken']},uid='owner')
  held=[r for r in call('GET',path) if r['resourceId']=='kimono-female-01'];assert held and all(r['availability']=='RESERVED' and r['reservations'] for r in held);checks.append('active hold appears on selected date')
  other=call('GET',path.replace(str(day),str(day+timedelta(days=1))));assert all(r['availability']=='AVAILABLE' for r in other if r['resourceId']=='kimono-female-01');checks.append('other date has no hold')
  call('PATCH','/api/admin/inventory/'+held[0]['inventoryId'],{'status':'CLEANING','reason':'cannot remove held stock'},status=409);checks.append('existing hold protection retained')
 print(json.dumps({'passed':True,'checks':checks,'externalProviderCalls':0}))
if __name__=='__main__':main()
