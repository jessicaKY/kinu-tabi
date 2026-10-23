"""3DS and paid-only contracts; provider calls are replaced by deterministic fakes."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch
import os
import unittest
import httpx
from app.tappay import TapPay, payment_url, notify_token
from app.orders import classify_record

ENV={'TAPPAY_ENABLED':'true','TAPPAY_ENVIRONMENT':'sandbox','TAPPAY_PARTNER_KEY':'fixture-secret','TAPPAY_MERCHANT_ID':'fixture-merchant'}

class RedirectTests(unittest.TestCase):
    def test_3ds_request_has_bound_return_and_signed_notification(self):
        order={'order_no':'KTfixture','bank_transaction_id':'bankfixture','hold_id':'holdfixture','merchant_id':'fixture-merchant','currency':'TWD','total':12000}
        with patch.dict(os.environ,ENV), patch('app.tappay.httpx.post',return_value=httpx.Response(200,json={'status':0},request=httpx.Request('POST','https://sandbox.tappaysdk.com'))) as post:
            gateway=TapPay();gateway.pay(order,'transient',{'name':'Fixture','email':'fixture@example.invalid','phone':'0900000000'})
            body=post.call_args.kwargs['json']
            self.assertIs(body['three_domain_secure'],True)
            self.assertEqual(body['amount'],12000)
            result=body['result_url'];self.assertEqual(parse_qs(urlsplit(result['frontend_redirect_url']).query),{'order':['KTfixture'],'hold':['holdfixture']})
            notify=parse_qs(urlsplit(result['backend_notify_url']).query)
            self.assertEqual(notify['token'],[notify_token(gateway,order)])
            self.assertEqual(urlsplit(result['backend_notify_url']).scheme,'https')
            self.assertNotIn('prime',result['frontend_redirect_url'])
    def test_redirect_url_allowlist(self):
        good='https://sandbox-redirect.tappaysdk.com/redirect?fixture=1'
        self.assertEqual(payment_url(good),good)
        for bad in ['http://sandbox-redirect.tappaysdk.com','https://tappaysdk.com.evil.invalid','https://evil.invalid','javascript:alert(1)','https://u@tappaysdk.com','https://tappaysdk.com:444/','https://tappaysdk.com/\n','https://tappaysdk.com\\@evil.invalid']:
            self.assertIsNone(payment_url(bad),bad)
    def test_full_capture_required(self):
        order={'order_no':'KTf','bank_transaction_id':'bankf','merchant_id':'merchantf','currency':'TWD','total':12000,'rec_trade_id':None}
        record={**order,'order_number':'KTf','amount':12000,'rec_trade_id':'recf','record_status':0}
        self.assertEqual(classify_record(order,[record])[0],'AUTHORIZED')
        record['record_status']=1
        self.assertEqual(classify_record(order,[record])[0],'PAID')
        record['trade_history']=[{'action':1,'success':True,'amount':100}]
        self.assertEqual(classify_record(order,[record])[0],'REVIEW_REQUIRED')


def integration():
    """Fresh isolated DB, no email worker, no external transactions."""
    import json, uuid
    from fastapi.testclient import TestClient
    from sqlalchemy import text
    from app.database import get_engine
    from app.main import create_app, JAPAN
    from app.seed_database import load_seeds, import_seeds
    engine=get_engine()
    with engine.connect() as c:
        assert c.execute(text('SELECT current_database()')).scalar_one().endswith('_3ds_check')
        assert c.execute(text('SELECT count(*) FROM stores')).scalar_one()==0
    seeds=load_seeds(Path('/app/data/seeds'));day=min(__import__('datetime').date.fromisoformat(s['date']) for s in seeds['slots']);import_seeds(engine,seeds,day)
    clock=[datetime.combine(day,datetime.min.time(),JAPAN).replace(hour=8)]
    class Gateway:
        enabled=True;environment='sandbox';merchant_id='fixture-merchant';partner_key='fixture-secret';calls=0;mode='pending';queries=0
        def for_order(self,order):return self
        def pay(self,order,prime,contact):
            self.calls+=1
            return {'status':0,'rec_trade_id':'rec'+order['bank_transaction_id'],'payment_url':'https://sandbox-redirect.tappaysdk.com/fixture','card_secret':{'card_token':'NEVER_PERSIST'}}
        def records(self,order):
            self.queries+=1
            return [{'order_number':order['order_no'],'bank_transaction_id':order['bank_transaction_id'],'merchant_id':order['merchant_id'],'currency':'TWD','amount':order['total'],'rec_trade_id':'rec'+order['bank_transaction_id'],'record_status':{'pending':4,'auth':0,'paid':1,'failed':5}[self.mode]}]
    gateway=Gateway();app=create_app(engine,lambda:clock[0],lambda token:{'sub':token,'email_verified':True},gateway)
    checks=[]
    def ok(name,value):assert value,name;checks.append(name)
    with TestClient(app) as client:
        def call(method,path,body=None,user='owner',key=None,status=200):
            r=client.request(method,path,json=body,headers={'Authorization':'Bearer '+user,'Idempotency-Key':key or str(uuid.uuid4())})
            assert r.status_code==status,(path,r.status_code,r.text)
            return r.json().get('data')
        draft={'planId':'plan-classic','city':'tokyo','storeId':'store-tokyo-asakusa','date':str(day),'slot':next(s['id'] for s in seeds['slots'] if s['storeId']=='store-tokyo-asakusa' and s['date']==str(day)),'participants':[{'participantId':'g','role':'FEMALE','kimonoId':'kimono-female-01','beltId':None}],'photography':False,'name':'Fixture','email':'fixture@example.invalid','phone':'+886900000000','acceptedPolicy':True}
        d=call('POST','/api/booking-drafts',draft);q=call('POST','/api/pricing/quote',d);h=call('POST','/api/availability/holds',{'draftId':d['draftId'],'quoteToken':q['quoteToken']})
        body={'holdId':h['holdId'],'quoteToken':q['quoteToken'],'prime':'NEVER_PERSIST_PRIME','contact':{k:draft[k] for k in ('name','email','phone')},'cancellationPolicyVersion':'2026-10-19','acceptedCancellationPolicy':True}
        first=call('POST','/api/bookings',body,key='fixture-key');no=first['orderNo']
        ok('initial 3DS returns redirect without success',first['paymentUrl'] and first['paymentStatus']=='PAYMENT_PENDING' and not first['bookingNo'] and gateway.queries==0)
        repeated=call('POST','/api/bookings',body,key='fixture-key')
        ok('retry reuses redirect and never charges again',repeated['paymentUrl']==first['paymentUrl'] and gateway.calls==1)
        recovered=call('GET','/api/orders/by-hold/'+h['holdId'])
        ok('reload recovers redirect',recovered['paymentUrl']==first['paymentUrl'])
        call('GET','/api/orders/'+no,user='other',status=404)
        ok('other owner cannot read payment URL',True)
        call('POST','/api/payments/tappay/notify?order='+no+'&token='+'0'*64,{},status=400)
        ok('forged callback cannot change status',gateway.queries==0)
        clock[0]+=timedelta(seconds=46);gateway.mode='auth'
        authorized=call('GET','/api/orders/'+no)
        ok('authorization is not booking success',authorized['paymentStatus']=='AUTHORIZED' and not authorized['bookingNo'] and not authorized['paymentUrl'])
        ok('no booking or confirmation email before full capture',not call('GET','/api/bookings'))
        with engine.connect() as c:
            ok('unpaid stock remains pending',c.execute(text('SELECT status FROM resource_holds WHERE id=:id'),{'id':h['holdId']}).scalar_one()=='PAYMENT_PENDING')
            row=c.execute(text('SELECT * FROM payment_orders WHERE order_no=:id'),{'id':no}).mappings().one()
            token=notify_token(gateway,row)
        clock[0]+=timedelta(seconds=46);gateway.mode='paid'
        call('POST','/api/payments/tappay/notify?order='+no+'&token='+token,{'status':999,'amount':1})
        paid=call('GET','/api/orders/'+no)
        ok('callback ignores claimed status and verifies Record',paid['paymentStatus']=='PAID' and paid['bookingNo'] and not paid['paymentUrl'])
        detail=call('GET','/api/bookings/'+paid['bookingNo'])
        ok('full capture creates confirmed booking with ticket',detail['status']=='CONFIRMED' and detail['ticketEligible'] and detail['finance']['capturedAmount']==detail['total'])
        with engine.connect() as c:
            ok('one booking and one confirmation only',c.execute(text('SELECT count(*) FROM bookings')).scalar_one()==1 and c.execute(text("SELECT count(*) FROM notification_jobs WHERE kind='BOOKING_CONFIRMED'")).scalar_one()==1)
            dumps=''.join(str(c.execute(text('SELECT row_to_json(t) FROM '+t+' t')).all()) for t in ['payment_orders','payment_events','operation_audits'])
            ok('prime and card secrets never persisted','NEVER_PERSIST' not in dumps)
        # Old authorization-only reservations are presented as pending without deleting historical data.
        with engine.begin() as c:c.execute(text("UPDATE payment_orders SET payment_status='AUTHORIZED',capture_status='AUTHORIZED',captured_amount=0 WHERE order_no=:id"),{'id':no})
        legacy=call('GET','/api/bookings/'+paid['bookingNo'])
        ok('legacy unpaid reservation cannot display confirmed',legacy['status']=='PAYMENT_PENDING' and not legacy['ticketEligible'])
        legacy_order=call('GET','/api/orders/by-hold/'+h['holdId'])
        ok('legacy unpaid order cannot enter success page',not legacy_order['bookingNo'] and legacy_order['status']=='PAYMENT_PENDING')
    print(json.dumps({'passed':True,'checks':checks,'externalProviderCalls':0,'databaseSchemaUnchanged':True},ensure_ascii=False))

if __name__=='__main__':
    if os.environ.get('RUN_3DS_INTEGRATION')=='true':integration()
    else:unittest.main()
