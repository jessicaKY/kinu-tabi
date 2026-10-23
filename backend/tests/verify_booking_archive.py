"""Only member archive/restore; isolated PostgreSQL and injected fake bank."""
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
        assert c.execute(text('SELECT current_database()')).scalar_one().endswith('_archive_check')
        assert c.execute(text('SELECT count(*) FROM stores')).scalar_one()==0
    seed=load_seeds(Path('/app/data/seeds'));first=min(date.fromisoformat(s['date']) for s in seed['slots']);import_seeds(engine,seed,first)
    now=datetime.combine(first,datetime.min.time(),JAPAN).replace(hour=8)
    bank=Bank();app=create_app(engine,lambda:now,lambda token:{'sub':token,'email_verified':True,'email':token+'@example.invalid'},bank)
    with engine.begin() as c:c.execute(text("INSERT INTO staff_grants VALUES ('admin','store-tokyo-asakusa','ADMIN',false,true)"))
    checks=[]
    def ok(label,value=True):assert value,label;checks.append(label)
    with TestClient(app) as client:
        def call(method,path,body=None,uid='owner',status=200):
            headers={'Authorization':'Bearer '+uid,'Idempotency-Key':str(uuid.uuid4())} if uid else {}
            r=client.request(method,path,json=body,headers=headers)
            assert r.status_code==status,(method,path,r.status_code,r.text)
            return r.json().get('data')
        day=first+timedelta(days=10);slot=next(s for s in seed['slots'] if s['storeId']=='store-tokyo-asakusa' and s['date']==str(day))
        body={'planId':'plan-classic','city':'tokyo','storeId':slot['storeId'],'date':str(day),'slot':slot['id'],'participants':[{'participantId':'g','role':'FEMALE','kimonoId':'kimono-female-01','beltId':None}],'photography':False,'name':'Archive fixture','email':'fixture@example.invalid','phone':'+886900000000','acceptedPolicy':True}
        d=call('POST','/api/booking-drafts',body);q=call('POST','/api/pricing/quote',d);h=call('POST','/api/availability/holds',{'draftId':d['draftId'],'quoteToken':q['quoteToken']})
        order=call('POST','/api/bookings',{'holdId':h['holdId'],'quoteToken':q['quoteToken'],'prime':'fixture-only','contact':{k:body[k] for k in ('name','email','phone')},'cancellationPolicyVersion':'2026-10-19','acceptedCancellationPolicy':True})
        number=order['bookingNo'];path='/api/bookings/'+number
        def financial_snapshot():
            with engine.connect() as c:
                return {table:[dict(r) for r in c.execute(text('SELECT * FROM '+table)).mappings()] for table in ['payment_orders','refunds','booking_cancellations','unit_allocations','notification_jobs','booking_tickets']}
        before=financial_snapshot();payments=bank.payments
        ok('existing booking defaults to unarchived',call('GET',path)['memberArchived'] is False)
        for state in ['CONFIRMED','CHECKED_IN','REDEEMED','RENTED','RETURNED','NO_SHOW']:
            with engine.begin() as c:c.execute(text('UPDATE bookings SET status=:status WHERE booking_no=:id'),{'status':state,'id':number})
            call('POST',path+'/archive',{'archived':True},status=409)
        ok('only cancelled/completed may be archived')
        call('POST',path+'/archive',{'archived':True},uid='other',status=404)
        call('POST',path+'/archive',{'archived':True},uid=None,status=401)
        ok('ownership and authentication enforced')
        for value in ['true',1,None]:call('POST',path+'/archive',{'archived':value},status=422)
        ok('archive input strictly boolean')
        for state in ['CANCELLED','COMPLETED']:
            with engine.begin() as c:c.execute(text('UPDATE bookings SET status=:status WHERE booking_no=:id'),{'status':state,'id':number})
            call('POST',path+'/archive',{'archived':True})
            ok(state+' archive survives fresh member detail',call('GET',path)['memberArchived'] is True)
            call('POST',path+'/archive',{'archived':True})
            rows=call('GET','/api/bookings')
            ok(state+' member list includes archived record for archived view',next(r for r in rows if r['bookingNo']==number)['memberArchived'] is True)
            ok(state+' staff still sees complete booking',any(r['bookingNo']==number for r in call('GET','/api/admin/bookings',uid='admin')))
            call('POST',path+'/archive',{'archived':False})
            ok(state+' restore persists',call('GET',path)['memberArchived'] is False)
        with engine.connect() as c:
            actions=c.execute(text("SELECT action FROM operation_audits WHERE target_id=:id AND action IN ('MEMBER_ARCHIVE','MEMBER_RESTORE') ORDER BY id"),{'id':number}).scalars().all()
        ok('duplicate submissions idempotent and equal-time operations ordered',actions==['MEMBER_ARCHIVE','MEMBER_RESTORE']*2)
        ok('other member list never exposes archived booking',call('GET','/api/bookings',uid='other')==[])
        ok('archive/restore does not alter financial records tickets allocations or notifications',financial_snapshot()==before)
        ok('no payment/refund provider calls from archive/restore',bank.payments==payments and bank.refund_calls==0)
    print(json.dumps({'passed':True,'checks':checks,'count':len(checks),'liveProviderCalls':0},ensure_ascii=False))

if __name__=='__main__':main()
