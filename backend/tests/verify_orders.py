"""Payment orchestration tests in an isolated *_step6_check database; never contacts TapPay."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date, datetime, timedelta
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
from unittest.mock import patch
import uuid

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.database import get_engine
from app.main import JAPAN, create_app
from app.seed_database import load_seeds, import_seeds
from app.expire_holds import expire
from app.orders import reconcile, classify_record
from app.identity import verify_current_member
from app.tappay import TapPay, ProviderUnavailable, BASE


class Gateway:
    enabled=True
    merchant_id='sandbox-fixture'
    def __init__(self):
        self.calls=0;self.mode='success';self.orders={};self.lock=Lock()
    def pay(self,order,prime,contact):
        with self.lock:self.calls+=1;self.orders[order['order_no']]=dict(order)
        if self.mode=='timeout':raise ProviderUnavailable()
        return {'status':0,'rec_trade_id':'R'+order['bank_transaction_id'],'card_secret':{'card_token':'DO_NOT_PERSIST_CARD_TOKEN'},'card_info':{'last_four':'DO_NOT_PERSIST_LAST_FOUR'}}
    def records(self,order):
        if self.mode in ('timeout','unavailable'):raise ProviderUnavailable()
        if self.mode=='empty':return []
        status={'success':1,'decline':-1,'cancel':5,'auth':0,'pending':4,'refund':3}.get(self.mode,1)
        row={'order_number':order['order_no'],'bank_transaction_id':order['bank_transaction_id'],'merchant_id':order['merchant_id'],
             'currency':'TWD','amount':order['total'],'rec_trade_id':'R'+order['bank_transaction_id'],'record_status':status}
        if self.mode=='wrong_amount':row['amount']+=1
        if self.mode=='wrong_currency':row['currency']='USD'
        if self.mode=='wrong_order':row['order_number']='other'
        if self.mode=='duplicates':return [row,row]
        return [row]


def main():
    engine=get_engine()
    with engine.connect() as conn:
        assert conn.execute(text('SELECT current_database()')).scalar_one().endswith('_step6_check')
        assert conn.execute(text('SELECT count(*) FROM stores')).scalar_one()==0
    seeds=load_seeds(Path('/app/data/seeds'));day=min(date.fromisoformat(x['date']) for x in seeds['slots']);import_seeds(engine,seeds,day)
    clock=[datetime.combine(day,datetime.min.time(),JAPAN).replace(hour=8)]
    gateway=Gateway();app=create_app(engine,lambda:clock[0],lambda token:{'sub':token,'email_verified':token!='unverified'},gateway)
    checks=[]
    def ok(name,condition=True):assert condition,name;checks.append(name)
    with TestClient(app) as client:
        def call(method,path,body=None,user='owner',key=None,status=200):
            headers={'Authorization':'Bearer '+user,'Idempotency-Key':key or str(uuid.uuid4())} if user else {}
            res=client.request(method,path,json=body,headers=headers)
            assert res.status_code==status,(method,path,res.status_code,res.text)
            return res.json().get('data')
        def fixture():
            data={'planId':'plan-classic','city':'tokyo','storeId':'store-tokyo-asakusa','date':str(day),
                  'slot':next(s['id'] for s in seeds['slots'] if s['storeId']=='store-tokyo-asakusa' and s['date']==str(day)),
                  'participants':[{'participantId':'g','role':'FEMALE','kimonoId':'kimono-female-01','beltId':None}],
                  'photography':False,'name':'Fixture User','email':'fixture@example.invalid','phone':'+886900000000','acceptedPolicy':True}
            d=call('POST','/api/booking-drafts',data);q=call('POST','/api/pricing/quote',d)
            h=call('POST','/api/availability/holds',{'draftId':d['draftId'],'quoteToken':q['quoteToken']})
            return {'holdId':h['holdId'],'quoteToken':q['quoteToken'],'prime':'DO_NOT_PERSIST_PRIME','contact':{k:data[k] for k in ['name','email','phone']},'cancellationPolicyVersion':'2026-10-19','acceptedCancellationPolicy':True}
        def reset():
            with engine.begin() as conn:
                for table in ['notification_jobs','unit_allocations','rental_records','booking_tickets','booking_checkins','refunds','booking_cancellations','bookings','payment_events','payment_orders','hold_items','resource_holds','pricing_quotes','booking_drafts']:
                    conn.execute(text('DELETE FROM '+table))
            gateway.mode='success';gateway.calls=0;gateway.enabled=True
        def hold_status(identifier):
            with engine.connect() as conn:return conn.execute(text('SELECT status FROM resource_holds WHERE id=:id'),{'id':identifier}).scalar_one()
        def count(table):
            with engine.connect() as conn:return conn.execute(text('SELECT count(*) FROM '+table)).scalar_one()
        def force_due(no):
            with engine.begin() as conn:conn.execute(text('UPDATE payment_orders SET next_check_at=:now WHERE order_no=:id'),{'now':clock[0],'id':no})
        body=fixture()
        call('POST','/api/bookings',body,user=None,status=401);call('POST','/api/bookings',body,user='unverified',status=403)
        ok('payment requires verified member',gateway.calls==0)
        call('POST','/api/bookings',body,user='other',status=404);ok('hold ownership before dispatch',gateway.calls==0)
        for change in [{'amount':1},{'currency':'USD'},{'acceptedCancellationPolicy':False},{'cancellationPolicyVersion':'old'},{'contact':{**body['contact'],'name':'other'}}]:
            call('POST','/api/bookings',{**body,**change},status=422);ok('reject client tampering '+str(list(change)),gateway.calls==0)
        call('POST','/api/bookings',{**body,'paymentEnvironment':'production'},status=409)
        ok('frontend environment mismatch never creates order or dispatches',gateway.calls==0 and count('payment_orders')==0)
        order=call('POST','/api/bookings',body,key='stable-payment-key')
        with engine.connect() as conn:
            ok('order persists its original sandbox environment',conn.execute(text('SELECT payment_environment FROM payment_orders WHERE order_no=:id'),{'id':order['orderNo']}).scalar_one()=='sandbox')
        ok('verified Record API completes order',order['paymentStatus']=='PAID' and bool(order['bookingNo']))
        ok('same allocated hold converted without release',hold_status(body['holdId'])=='CONFIRMED')
        ok('booking is persisted exactly once',count('bookings')==1)
        repeated=call('POST','/api/bookings',{**body,'prime':'a-new-prime-must-not-dispatch'},key='stable-payment-key')
        ok('same key safe even with newly obtained prime',repeated['orderNo']==order['orderNo'] and gateway.calls==1)
        repeated2=call('POST','/api/bookings',body,key='different-payment-key')
        ok('same hold different key cannot double pay',repeated2['orderNo']==order['orderNo'] and gateway.calls==1)
        detail=call('GET','/api/bookings/'+order['bookingNo']);ok('confirmed booking snapshot has TWD, guests and store',detail['currency']=='TWD' and detail['total']==12000 and len(detail['guests'])==1 and detail['storeId']=='store-tokyo-asakusa')
        ok('member booking list',len(call('GET','/api/bookings'))==1)
        for path in ['/api/orders/'+order['orderNo'],'/api/bookings/'+order['bookingNo'],'/api/orders/by-hold/'+body['holdId']]:
            call('GET',path,user='other',status=404);ok('private ownership '+path.split('/')[2])
        ok('recovery by hold independent of browser cache',call('GET','/api/orders/by-hold/'+body['holdId'])['orderNo']==order['orderNo'])
        with engine.connect() as conn:
            dump=''.join(str(conn.execute(text('SELECT row_to_json(t) FROM '+table+' t')).all()) for table in ['payment_orders','payment_events','bookings'])
        ok('no prime card secret or card details persisted',all(x not in dump for x in ['DO_NOT_PERSIST_PRIME','DO_NOT_PERSIST_CARD_TOKEN','DO_NOT_PERSIST_LAST_FOUR']))
        call('DELETE','/api/availability/holds/'+body['holdId'],status=409);ok('confirmed booking cannot be released as unpaid hold')
        reset();body=fixture();key=str(uuid.uuid4())
        with ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(lambda _:client.post('/api/bookings',json=body,headers={'Authorization':'Bearer owner','Idempotency-Key':key}),range(8)))
        ok('8 concurrent submits dispatch payment only once',all(r.status_code==200 for r in results) and gateway.calls==1 and count('payment_orders')==1 and count('bookings')==1)
        for mode in ['timeout','empty','pending','unavailable']:
            reset();gateway.mode=mode;body=fixture();order=call('POST','/api/bookings',body)
            ok(mode+' cannot claim paid',order['paymentStatus']=='PAYMENT_PENDING' and order['bookingNo'] is None)
            with engine.begin() as conn:conn.execute(text("UPDATE resource_holds SET created_at=CURRENT_TIMESTAMP-interval '11 minutes',expires_at=CURRENT_TIMESTAMP-interval '1 minute' WHERE id=:id"),{'id':body['holdId']})
            expire(engine);ok(mode+' remains allocated after deadline',hold_status(body['holdId'])=='PAYMENT_PENDING')
            call('DELETE','/api/availability/holds/'+body['holdId'],status=409)
            same=call('POST','/api/bookings',body);ok(mode+' retry cannot resend payment',same['orderNo']==order['orderNo'] and gateway.calls==1)
            gateway.mode='success';force_due(order['orderNo']);reconcile(app,order['orderNo'])
            recovered=call('GET','/api/orders/'+order['orderNo']);ok(mode+' later Record confirmation recovers original order',recovered['paymentStatus']=='PAID' and recovered['bookingNo'] and gateway.calls==1)
        reset();gateway.mode='auth';body=fixture();authorized=call('POST','/api/bookings',body)
        ok('verified authorization confirms booking before capture',authorized['paymentStatus']=='AUTHORIZED' and bool(authorized['bookingNo']) and hold_status(body['holdId'])=='CONFIRMED')
        gateway.mode='success';force_due(authorized['orderNo']);reconcile(app,authorized['orderNo'])
        captured=call('GET','/api/orders/'+authorized['orderNo']);ok('capture updates same booking without new charge',captured['paymentStatus']=='PAID' and captured['bookingNo']==authorized['bookingNo'] and count('bookings')==1 and gateway.calls==1)
        for mode in ['decline','cancel']:
            reset();gateway.mode=mode;body=fixture();order=call('POST','/api/bookings',body)
            ok(mode+' verified failure releases resources',order['paymentStatus']=='FAILED' and hold_status(body['holdId'])=='RELEASED' and count('bookings')==0)
        for mode in ['wrong_amount','wrong_currency','wrong_order','duplicates','refund']:
            reset();gateway.mode=mode;body=fixture();order=call('POST','/api/bookings',body)
            ok(mode+' requires review without releasing stock',order['paymentStatus']=='REVIEW_REQUIRED' and order['bookingNo'] is None and hold_status(body['holdId'])=='PAYMENT_PENDING')
        reset();body=fixture()
        with engine.begin() as conn:conn.execute(text("UPDATE resource_holds SET status='EXPIRED' WHERE id=:id"),{'id':body['holdId']})
        call('POST','/api/bookings',body,status=409);ok('expired hold cannot dispatch',gateway.calls==0)
        reset();body=fixture();gateway.enabled=False
        call('POST','/api/bookings',body,status=503);ok('missing configuration cannot create payable order',count('payment_orders')==0 and gateway.calls==0)
    # Verify current identity lookup revocation checks without using real tokens or account changes.
    claims={'sub':'fixture','email_verified':True,'auth_time':100}
    with patch('app.identity.verify_firebase',return_value=claims),patch.dict('os.environ',{'FIREBASE_WEB_API_KEY':'public-fixture-key'}):
        for data,status in [({'users':[{'localId':'fixture','emailVerified':True,'validSince':'50'}]},200),
                            ({'users':[{'localId':'fixture','emailVerified':True,'disabled':True}]},401),
                            ({'users':[{'localId':'fixture','emailVerified':True,'validSince':'101'}]},401),
                            ({'users':[{'localId':'fixture','emailVerified':False}]},403),({'users':[]},401)]:
            with patch('app.identity.httpx.post',return_value=httpx.Response(200,json=data,request=httpx.Request('POST','https://identitytoolkit.googleapis.com/'))):
                try:verify_current_member('fixture-token')
                except Exception as exc:ok('live identity denied '+str(status),getattr(exc,'status_code',None)==status)
                else:ok('live identity active',status==200)
    # Ensure real adapter request shape and explicit Sandbox target, with mocked HTTP transport.
    with patch.dict('os.environ',{'TAPPAY_PARTNER_KEY':'server-secret','TAPPAY_MERCHANT_ID':'sandbox-fixture','TAPPAY_ENABLED':'true','TAPPAY_ENVIRONMENT':'sandbox'}):
        adapter=TapPay();sample={'currency':'TWD','merchant_id':'sandbox-fixture','total':12000,'order_no':'KT123','bank_transaction_id':'KT456','created_at':clock[0],'rec_trade_id':None}
        with patch('app.tappay.httpx.post',return_value=httpx.Response(200,json={'status':0},request=httpx.Request('POST',BASE))) as post:
            adapter.pay(sample,'transient-prime',{'name':'Fixture','email':'fixture@example.invalid','phone':'+886900000000'})
            args,kw=post.call_args;ok('adapter uses the sandbox order environment and server total',args[0].startswith('https://sandbox.') and kw['json']['amount']==12000 and kw['json']['currency']=='TWD' and kw['json']['remember'] is False)
        with patch.dict('os.environ',{'TAPPAY_ENVIRONMENT':'production','TAPPAY_PRODUCTION_READY':'false'}):ok('production payment requires explicit readiness',not TapPay().enabled)
    print(str(len(checks))+' step-6 checks passed; no external payment requests')
    for name in checks:print('PASS '+name)


if __name__=='__main__':main()
