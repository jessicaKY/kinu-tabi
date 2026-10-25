"""Isolated date-window and schedule tests; no bookings, payments or images."""
from datetime import datetime,date,timedelta
from pathlib import Path
from sqlalchemy import text
from fastapi.testclient import TestClient
from app.database import get_engine
from app.seed_database import load_seeds,import_seeds
from app.main import create_app,JAPAN
from app.booking_schedule import ensure_schedule,booking_window

def main():
 engine=get_engine();now=[datetime(2026,10,24,8,tzinfo=JAPAN)];checks=[]
 def ok(label,value=True):assert value,label;checks.append(label)
 with engine.connect() as c:
  assert c.execute(text('SELECT current_database()')).scalar_one().endswith('_schedule_check')
  assert c.execute(text('SELECT count(*) FROM stores')).scalar_one()==0
 import_seeds(engine,load_seeds(Path('/app/data/seeds')),date(2026,10,21))
 with engine.begin() as c:
  c.execute(text("UPDATE slots SET capacity=2,photography_capacity=1,is_active=false WHERE id='slot-kyoto-2026-10-25-0900'"))
  c.execute(text("UPDATE stores SET special_closures=ARRAY['2026-12-26']::date[] WHERE id='store-kyoto-gion'"))
 app=create_app(engine,lambda:now[0],lambda token:{'sub':token,'email_verified':True})
 with TestClient(app) as client:
  def get(day,party=2,store='store-kyoto-gion'):
   r=client.get(f'/api/stores/{store}/availability?from={day}&to={day}&partySize={party}');assert r.status_code==200,r.text;return r.json()
  w=client.get('/api/booking-window').json()['data']
  ok('server Japan twelve calendar month window',w['from']=='2026-10-24' and w['through']=='2027-10-24')
  for store in ('store-kyoto-gion','store-tokyo-asakusa'):
   for day in ('2026-12-25','2027-01-03','2027-10-24'):
    r=get(day,2,store);ok(store+' '+day+' 09:00 can receive two',any(x['startTime']=='09:00' and x['remainingCapacity']==6 for x in r['data']))
  with engine.connect() as c:
   row=c.execute(text("SELECT capacity,photography_capacity,is_active FROM slots WHERE id='slot-kyoto-2026-10-25-0900'")).one()
   ok('staff closure and edited capacities preserved',tuple(row)==(2,1,False))
   count=c.execute(text('SELECT count(*) FROM slots')).scalar_one()
  ensure_schedule(engine,now[0])
  with engine.connect() as c:ok('same day restart does not duplicate rows',c.execute(text('SELECT count(*) FROM slots')).scalar_one()==count)
  r=get('2026-12-26');ok('store special closure stays closed',not r['data'] and r['meta']['days'][0]['status']=='CLOSED')
  r=get('2027-10-25');ok('beyond horizon is not mistaken for full',not r['data'] and r['meta']['days'][0]['status']=='NOT_OPEN')
  with engine.begin() as c:c.execute(text("UPDATE slots SET capacity=1 WHERE store_id='store-kyoto-gion' AND date='2026-12-25'"))
  ok('two guests capacity failure explicitly reported',get('2026-12-25')['meta']['days'][0]['status']=='FULL')
  ok('one guest still has slots',bool(get('2026-12-25',1)['data']))
  with engine.begin() as c:c.execute(text("DELETE FROM slots WHERE store_id='store-kyoto-gion' AND date='2026-12-27'"))
  ok('missing schedule never reported as booked out',get('2026-12-27')['meta']['days'][0]['status']=='NOT_SCHEDULED')
  now[0]=datetime(2026,10,25,0,1,tzinfo=JAPAN);ensure_schedule(engine,now[0])
  ok('next Japan day adds new last day',bool(get('2027-10-25')['data']))
  now[0]=datetime(2026,10,25,9,tzinfo=JAPAN)
  ok('same day started slots excluded',all(x['startTime']>'09:00' for x in get('2026-10-25')['data']))
  ok('past day explicitly reported',get('2026-10-24')['meta']['days'][0]['status']=='PAST')
  ok('leap day clamps to calendar month end',booking_window(datetime(2028,2,29,0,tzinfo=JAPAN))['through']=='2029-02-28')
  r=client.get('/api/stores/store-kyoto-gion/availability?from=2026-12-01&to=2026-12-31')
  ok('30 day request bound preserved independently of booking horizon',r.status_code==422)
 print({'passed':True,'checks':checks,'count':len(checks)})
if __name__=='__main__':main()
