"""Only the newly authorized-before-capture policy; isolated DB and fake bank."""
from datetime import datetime,date,timedelta
from pathlib import Path
import json,os,uuid
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.database import get_engine
from app.main import JAPAN,create_app
from app.seed_database import load_seeds,import_seeds
from app.lifecycle import payment_accepted,payment_collected
from app.lifecycle_worker import no_shows
from tests.verify_lifecycle import Bank

class RecordBank(Bank):
    visibility='pending'
    def records(self,order):
        if self.visibility=='pending':return []
        rows=super().records(order)
        if self.visibility=='mismatch':rows[0]['amount']=1
        return rows

def main():
    engine=get_engine()
    with engine.connect() as c:
        assert c.execute(text('SELECT current_database()')).scalar_one().endswith('_same_day_check')
        assert c.execute(text('SELECT count(*) FROM stores')).scalar_one()==0
    seed=load_seeds(Path('/app/data/seeds'));first=min(date.fromisoformat(s['date']) for s in seed['slots']);import_seeds(engine,seed,first)
    initial=datetime.combine(first,datetime.min.time(),JAPAN).replace(hour=8);clock=[initial]
    os.environ['VOUCHER_SIGNING_SECRET']='authorized-policy-isolated-secret-over-32-characters'
    bank=RecordBank();bank.visibility='visible';bank.captured=True;app=create_app(engine,lambda:clock[0],lambda token:{'sub':token,'email_verified':True,'email':token+'@example.invalid'},bank)
    with engine.begin() as c:c.execute(text("INSERT INTO staff_grants VALUES ('admin','store-tokyo-asakusa','ADMIN',false,true)"))
    checks=[]
    def ok(label,value=True):assert value,label;checks.append(label)
    with TestClient(app) as client:
        def call(method,path,body=None,uid='owner',status=200,key=None):
            r=client.request(method,path,json=body,headers={'Authorization':'Bearer '+uid,'Idempotency-Key':key or str(uuid.uuid4())})
            assert r.status_code==status,(path,r.status_code,r.text)
            return r.json().get('data')
        index=[9]
        def start():
            clock[0]=initial;index[0]+=1;day=first+timedelta(days=index[0]);slot=next(s for s in seed['slots'] if s['storeId']=='store-tokyo-asakusa' and s['date']==str(day))
            body={'planId':'plan-classic','city':'tokyo','storeId':slot['storeId'],'date':str(day),'slot':slot['id'],'participants':[{'participantId':'g','role':'FEMALE','kimonoId':'kimono-female-01','beltId':None}],'photography':False,'name':'Authorization fixture','email':'fixture@example.invalid','phone':'+886900000000','acceptedPolicy':True}
            d=call('POST','/api/booking-drafts',body);q=call('POST','/api/pricing/quote',d);h=call('POST','/api/availability/holds',{'draftId':d['draftId'],'quoteToken':q['quoteToken']})
            return call('POST','/api/bookings',{'holdId':h['holdId'],'quoteToken':q['quoteToken'],'prime':'fixture-only','contact':{k:body[k] for k in ('name','email','phone')},'cancellationPolicyVersion':'2026-10-19','acceptedCancellationPolicy':True})
        def fixture():
            o=start();n=o['bookingNo'];b=call('GET','/api/bookings/'+n)
            begin=datetime.fromisoformat(b['startTime']).replace(hour=0,minute=0,second=0,microsecond=0)
            return n,begin
        n,begin=fixture();bp='/api/bookings/'+n;ap='/api/admin/bookings/'+n
        clock[0]=begin-timedelta(microseconds=1)
        call('POST',ap+'/check-in',{'identityConfirmed':True},uid='admin',status=409)
        ok('previous Japan day cannot check in')
        clock[0]=begin.astimezone(__import__('datetime').timezone.utc)
        v=call('GET',bp+'/voucher')
        ok('deadline is last microsecond of Japan date',datetime.fromisoformat(v['checkInDeadline'])==begin+timedelta(days=1,microseconds=-1))
        call('POST',ap+'/check-in',{'identityConfirmed':True},uid='admin')
        ok('midnight checkin accepted before appointment hour, including UTC input')
        clock[0]=begin+timedelta(days=1,microseconds=-1);v=call('GET',bp+'/voucher')
        r=call('POST','/api/admin/vouchers/redeem',{'identityConfirmed':True,'bookingNo':n,'redemptionCode':v['redemptionCode']},uid='admin')
        ok('last microsecond redemption succeeds',r['status']=='REDEEMED')
        call('POST','/api/admin/vouchers/redeem',{'identityConfirmed':True,'bookingNo':n,'redemptionCode':v['redemptionCode']},uid='admin',status=409)
        ok('one-time redemption retained')
        n,begin=fixture();bp='/api/bookings/'+n;ap='/api/admin/bookings/'+n
        clock[0]=begin+timedelta(hours=23,minutes=59);no_shows(engine,clock[0])
        ok('worker does not expire same day after former 30 minute limit',call('GET',bp)['status']=='CONFIRMED')
        v=call('GET',bp+'/voucher');call('POST',ap+'/check-in',{'identityConfirmed':True},uid='admin')
        ok('late same day checkin allowed')
        clock[0]=begin+timedelta(days=1);call('GET',bp+'/voucher',status=409)
        call('POST','/api/admin/vouchers/redeem',{'identityConfirmed':True,'bookingNo':n,'redemptionCode':v['redemptionCode']},uid='admin',status=409)
        ok('next midnight blocks voucher and redemption even after checkin')
        n,begin=fixture();bp='/api/bookings/'+n;ap='/api/admin/bookings/'+n
        clock[0]=begin+timedelta(days=1,microseconds=-1);no_shows(engine,clock[0])
        ok('last microsecond unattended stays CONFIRMED',call('GET',bp)['status']=='CONFIRMED')
        clock[0]+=timedelta(microseconds=1)
        call('POST',ap+'/check-in',{'identityConfirmed':True},uid='admin',status=409)
        no_shows(engine,clock[0]);no_shows(engine,clock[0])
        ok('worker expires exactly next midnight',call('GET',bp)['status']=='NO_SHOW')
        with engine.connect() as c:
            ok('no-show occurs once and releases allocations',c.execute(text("SELECT count(*) FROM operation_audits WHERE target_id=:n AND action='NO_SHOW'"),{'n':n}).scalar_one()==1 and not c.execute(text('SELECT 1 FROM unit_allocations WHERE booking_no=:n AND NOT released'),{'n':n}).first())
    print(json.dumps({'passed':True,'checks':checks,'count':len(checks),'externalProviderCalls':0},ensure_ascii=False))

if __name__=='__main__':main()
