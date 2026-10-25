"""Merged new catalog→collection→quote→payment→mail→QR→rental, isolated only."""
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import tempfile
import uuid
from unittest.mock import patch
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.database import get_engine
from app.main import create_app,JAPAN
from app.seed_database import load_seeds,import_seeds
from app.import_outfit_catalog import import_catalog
from app.import_belt_previews import import_previews
from app.notifications import sweep
from app.refunds import reconcile
from tests.verify_lifecycle import Bank


def main():
    engine=get_engine()
    with engine.connect() as conn:
        if not conn.execute(text('SELECT current_database()')).scalar_one().endswith('_core_journey_check'):raise RuntimeError('isolated DB required')
        if conn.execute(text('SELECT count(*) FROM stores')).scalar_one():raise RuntimeError('empty DB required')
    seeds=load_seeds(Path('/app/data/seeds'));first=min(date.fromisoformat(s['date']) for s in seeds['slots']);import_seeds(engine,seeds,first)
    def read(name):return json.loads((Path('/catalog')/name).read_text())
    import_catalog(engine,read('outfit-preview-manifest.json'),read('outfit-inventory-2026-10-22.json'),actor='core-fixture')
    belts=read('female-belt-combinations-v1.json');import_previews(engine,belts,read('female-belt-inventory-v1.json'),actor='core-fixture')
    belt=belts['belts'][0]['id'];kimono='kimono-female-202610-f2'
    clock=[datetime.combine(first,datetime.min.time(),JAPAN).replace(hour=8)]
    os.environ['RETENTION_DIRECTORY']=tempfile.mkdtemp(prefix='core-retention-')
    os.environ['VOUCHER_SIGNING_SECRET']='core-fixture-only-signing-secret-over-32-characters'
    bank=Bank();app=create_app(engine,lambda:clock[0],lambda token:{'sub':token,'email_verified':True,'email':token+'@example.invalid','auth_time':clock[0].timestamp()},bank)
    checks=[];messages=[]
    def ok(name,condition=True):
        if not condition:raise AssertionError(name)
        checks.append(name)
    class SMTP:
        def __init__(self,*args,**kwargs):pass
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def starttls(self,**kwargs):pass
        def login(self,*args):pass
        def send_message(self,message):messages.append(message);return {}
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO staff_grants VALUES ('admin','store-tokyo-asakusa','ADMIN',true,true)"))
    with TestClient(app) as client:
        def call(method,path,body=None,uid='owner',expected=200,key=None):
            res=client.request(method,path,json=body,headers={'Authorization':'Bearer '+uid,'Idempotency-Key':key or str(uuid.uuid4())})
            if res.status_code!=expected:raise AssertionError((path,res.status_code,res.text[:500]))
            return res.json().get('data')
        look=call('POST','/api/looks',{'planId':'plan-classic','participants':[{'id':'g','role':'FEMALE','kimonoId':kimono,'beltId':belt}]})
        restored=call('GET','/api/looks/'+look['id'])
        expected=next(v['imageUrl'] for v in belts['combinations'] if v['kimonoId']==kimono and v['beltId']==belt)
        ok('new belt image and TWD price survive collection read',restored['images'][0]['url']==expected and restored['price']==12300)
        call('GET','/api/looks/'+look['id'],uid='other',expected=404);ok('collection remains owner scoped')
        def reserve(when):
            slot=next(s for s in seeds['slots'] if s['storeId']=='store-tokyo-asakusa' and s['date']==str(when))
            person=restored['participants'][0]
            body={'planId':'plan-classic','city':'tokyo','storeId':slot['storeId'],'date':str(when),'slot':slot['id'],
                'participants':[{'participantId':'g','role':person['role'],'kimonoId':person['kimonoId'],'beltId':person['beltId']}],
                'photography':False,'name':'Fixture','email':'fixture@example.invalid','phone':'+886900000000','acceptedPolicy':True}
            draft=call('POST','/api/booking-drafts',body);quote=call('POST','/api/pricing/quote',draft)
            ok('collection selection gets matching server quote',quote['total']==12300)
            key=str(uuid.uuid4());payload={'draftId':draft['draftId'],'quoteToken':quote['quoteToken']}
            hold=call('POST','/api/availability/holds',payload,key=key)
            repeated=call('POST','/api/availability/holds',payload,key=key);loaded=call('GET','/api/availability/holds/'+hold['holdId'])
            ok('hold retry and reload preserve original deadline',repeated['holdId']==hold['holdId'] and loaded['expiresAt']==hold['expiresAt'])
            order=call('POST','/api/bookings',{'holdId':hold['holdId'],'quoteToken':quote['quoteToken'],'prime':'fixture-only',
                'contact':{k:body[k] for k in ('name','email','phone')},'cancellationPolicyVersion':'2026-10-19','acceptedCancellationPolicy':True})
            detail=call('GET','/api/bookings/'+order['bookingNo'])
            ok('same kimono and belt become allocated booking',detail['guests'][0]['kimonoId']==kimono and detail['guests'][0]['beltId']==belt and len(detail['inventoryIds'])==2)
            ok('new booking freezes store address',bool(detail.get('storeAddress')))
            return order,detail
        order,detail=reserve(first+timedelta(days=10));base='/api/bookings/'+order['bookingNo']
        with patch.dict(os.environ,{'SMTP_HOST':'fixture.invalid','SMTP_PORT':'587','SMTP_FROM':'fixture@example.invalid','SMTP_USER':'fixture','SMTP_PASSWORD':'fixture','WEB_BASE_URL':'https://fixture.example.invalid'}),patch('app.notifications.smtplib.SMTP',SMTP):
            sweep(engine,clock[0]);sweep(engine,clock[0])
        ok('booking event sends one confirmation with protected ticket entry',len(messages)==1 and order['bookingNo']+'?ticket=1' in messages[0].get_content() and detail['guests'][0]['beltName'] in messages[0].get_content())
        call('GET',base+'/voucher',uid='other',expected=404);ok('email link does not bypass voucher ownership')
        clock[0]=datetime.fromisoformat(detail['startTime'])
        ticket=call('GET',base+'/voucher')
        call('POST','/api/admin/bookings/'+order['bookingNo']+'/check-in',{'identityConfirmed':True},uid='admin')
        call('POST','/api/admin/vouchers/redeem',{'identityConfirmed':True,'bookingNo':order['bookingNo'],'qrPayload':ticket['qrPayload']},uid='admin')
        call('POST','/api/admin/vouchers/redeem',{'identityConfirmed':True,'bookingNo':order['bookingNo'],'qrPayload':ticket['qrPayload']},uid='admin',expected=409)
        ok('new catalog booking checks in and redeems only once')
        rental=call('POST','/api/admin/bookings/'+order['bookingNo']+'/rentals',{'inventoryIds':detail['inventoryIds']},uid='admin')
        call('POST','/api/admin/rentals/'+rental['rentalId']+'/return',{'returned':True},uid='admin')
        ok('kimono and belt both enter cleaning',all(call('GET','/api/admin/inventory/'+identifier,uid='admin')['status']=='CLEANING' for identifier in detail['inventoryIds']))
        stock=call('GET','/api/stores/store-tokyo-asakusa/inventory?date='+detail['date'])
        ok('returned single kimono cannot be rented again that day',next(v['remainingQuantity'] for v in stock if v['resourceId']==kimono)==0)
        # Independent direct reservation, then merchant-authorized simulated reversal.
        for identifier in detail['inventoryIds']:
            call('PATCH','/api/admin/inventory/'+identifier,{'status':'AVAILABLE','reason':'Fixture cleaning completed'},uid='admin')
        second,second_detail=reserve(first+timedelta(days=20));base2='/api/bookings/'+second['bookingNo']
        quote=call('GET',base2+'/cancellation-quote');ok('whole new outfit cancellation uses original TWD total',quote['amount']==12300)
        call('POST',base2+'/cancel',{'confirmed':True,'quotedRefundAmount':12300})
        operation={'confirmed':True,'reason':'isolated-core-reversal'}
        refund=call('POST','/api/admin/bookings/'+second['bookingNo']+'/refunds',operation,uid='admin')
        bank.mode='complete'
        with engine.begin() as conn:conn.execute(text('UPDATE refunds SET next_check_at=:now WHERE id=:id'),{'now':clock[0],'id':refund['id']})
        reconcile(app,refund['id'])
        final=call('GET',base2)
        ok('simulated reversal resolves original booking without a second payment',final['status']=='CANCELLED' and final['paymentStatus']=='VOIDED' and bank.payments==2)
        call('GET',base2+'/voucher',expected=409);ok('cancelled outfit has no redeemable ticket')
        ok('saved outfit survives booking return and separate cancellation',call('GET','/api/looks/'+look['id'])['id']==look['id'])
    print(json.dumps({'checksPassed':len(checks),'checks':checks,'externalCalls':0,'identity':'synthetic','bank':'substitute','smtp':'substitute'},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
