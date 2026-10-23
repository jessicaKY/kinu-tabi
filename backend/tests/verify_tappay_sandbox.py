"""Opt-in real Sandbox smoke test, official test prime and synthetic contact only.
Runs only in an empty *_sandbox_step6_check database with explicit LIVE_SANDBOX_CHECK=true.
"""
from datetime import date, datetime, timedelta
from pathlib import Path
import json
import os
import time
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import text
from app.database import get_engine
from app.main import JAPAN, create_app
from app.seed_database import import_seeds, load_seeds
from app.tappay import TapPay


def main():
    assert os.environ.get('LIVE_SANDBOX_CHECK')=='true'
    gateway=TapPay();assert gateway.enabled
    engine=get_engine()
    with engine.connect() as conn:
        assert conn.execute(text('SELECT current_database()')).scalar_one().endswith('_sandbox_step6_check')
        assert conn.execute(text('SELECT count(*) FROM stores')).scalar_one()==0
    today=datetime.now(JAPAN).date();seed=load_seeds(Path('/app/data/seeds'));import_seeds(engine,seed,today)
    day=today+timedelta(days=1)
    slot=next(s for s in seed['slots'] if s['storeId']=='store-tokyo-asakusa' and s['date']==str(day))
    app=create_app(engine=engine,identity_verifier=lambda token:{'sub':'sandbox-fixture-only','email_verified':True},payment_gateway=gateway)
    headers={'Authorization':'Bearer fixture-only','Idempotency-Key':str(uuid.uuid4())}
    def post(client,path,body):
        res=client.post(path,json=body,headers=headers)
        assert res.status_code==200,(path,res.status_code)
        return res.json()['data']
    with TestClient(app) as client:
        data={'planId':'plan-classic','city':'tokyo','storeId':'store-tokyo-asakusa','date':str(day),'slot':slot['id'],
              'participants':[{'participantId':'guest','role':'FEMALE','kimonoId':'kimono-female-01','beltId':None}],
              'photography':False,'name':'Sandbox Fixture','email':'fixture@example.invalid','phone':'+886900000000','acceptedPolicy':True}
        draft=post(client,'/api/booking-drafts',data);quote=post(client,'/api/pricing/quote',draft)
        hold=post(client,'/api/availability/holds',{'draftId':draft['draftId'],'quoteToken':quote['quoteToken']})
        order=post(client,'/api/bookings',{'holdId':hold['holdId'],'quoteToken':quote['quoteToken'],
                   'prime':'test_3a2fb2b7e892b914a03c95dd4dd5dc7970c908df67a49527c0a648b2bc9',
                   'contact':{k:data[k] for k in ['name','email','phone']},'cancellationPolicyVersion':'2026-10-19','acceptedCancellationPolicy':True})
        with engine.connect() as conn:
            row=conn.execute(text('SELECT * FROM payment_orders WHERE order_no=:id'),{'id':order['orderNo']}).mappings().one()
            facts={'sandboxOnly':True,'officialTestPrime':True,'currency':row['currency'],'total':row['total'],
                   'providerStatus':row['provider_status'],'orderStatus':row['payment_status'],'reviewReason':row['review_reason'],
                   'bookingCreated':bool(order['bookingNo'])}
        print(json.dumps(facts))
        # Read-only provider inspection helps distinguish AUTH/pending from a fully captured payment.
        records=gateway.records(row)
        print(json.dumps({'recordCount':len(records),'recordStatuses':[x.get('record_status') for x in records],
                          'amountMatches':[x.get('amount')==12000 for x in records],
                          'currencyMatches':[x.get('currency')=='TWD' for x in records]}))


if __name__=='__main__':main()


def recheck():
    from app.orders import reconcile
    assert os.environ.get('LIVE_SANDBOX_CHECK')=='true'
    engine=get_engine()
    with engine.connect() as conn:
        assert conn.execute(text('SELECT current_database()')).scalar_one().endswith('_sandbox_step6_check')
        identifiers=list(conn.execute(text('SELECT order_no FROM payment_orders')).scalars())
        assert len(identifiers)==1
    app=create_app(engine=engine,payment_gateway=TapPay())
    with TestClient(app):
        with engine.begin() as conn:conn.execute(text('UPDATE payment_orders SET next_check_at=:now WHERE order_no=:id'),{'now':datetime.now(JAPAN),'id':identifiers[0]})
        reconcile(app,identifiers[0])
        with engine.connect() as conn:
            row=conn.execute(text('SELECT payment_status,currency,total FROM payment_orders WHERE order_no=:id'),{'id':identifiers[0]}).mappings().one()
            count=conn.execute(text('SELECT count(*) FROM bookings')).scalar_one()
            facts={'sandboxOnly':True,'orderStatus':row['payment_status'],'currency':row['currency'],'total':row['total'],'bookingCreated':count==1,'paymentResubmitted':False}
            print(json.dumps(facts))
            assert row['payment_status'] in ('AUTHORIZED','PAID') and count==1


def refund_existing_fixture():
    """One real Sandbox refund of the isolated synthetic fixture, never a member order."""
    assert os.environ.get('LIVE_SANDBOX_CHECK')=='true'
    engine=get_engine()
    with engine.connect() as conn:
        assert conn.execute(text('SELECT current_database()')).scalar_one()=='kinu_tabi_live_sandbox_step6_check'
        orders=conn.execute(text('SELECT * FROM payment_orders')).mappings().all()
        assert len(orders)==1 and orders[0]['owner_uid']=='sandbox-fixture-only' and orders[0]['total']==12000
        order=dict(orders[0])
        original=conn.execute(text("SELECT snapshot->'draft' FROM pricing_quotes WHERE id=:id"),{'id':order['quote_id']}).scalar_one()
        assert original['email']=='fixture@example.invalid' and original['name']=='Sandbox Fixture'
        booking=conn.execute(text('SELECT booking_no FROM bookings WHERE order_no=:id'),{'id':order['order_no']}).scalar_one()
    gateway=TapPay();assert gateway.enabled
    def no_pay(*args):raise AssertionError('This test may query/refund only, never pay again')
    gateway.pay=no_pay
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO staff_grants VALUES ('isolated-refund-admin','store-tokyo-asakusa','ADMIN',true,true) ON CONFLICT DO NOTHING"))
    app=create_app(engine=engine,identity_verifier=lambda token:{'sub':'isolated-refund-admin','email_verified':True,'email':'fixture-admin@example.invalid'},payment_gateway=gateway)
    headers={'Authorization':'Bearer isolated-fixture-only'}
    with TestClient(app) as client:
        cancel=client.post('/api/admin/bookings/'+booking+'/cancel',headers=headers,json={'confirmed':True,'reason':'Isolated Sandbox synthetic fixture full refund test'})
        assert cancel.status_code==200,cancel.status_code
        response=client.post('/api/admin/bookings/'+booking+'/refunds',headers=headers,json={'confirmed':True,'reason':'Sandbox fixture only; no development member order'})
        assert response.status_code==200,response.status_code
        value=response.json()['data']
    with engine.connect() as conn:
        refund=conn.execute(text('SELECT status,provider_status,is_captured FROM refunds WHERE id=:id'),{'id':value['id']}).mappings().one()
        payment=conn.execute(text('SELECT payment_status FROM payment_orders WHERE order_no=:id'),{'id':order['order_no']}).scalar_one()
    print(json.dumps({'sandboxOnly':True,'syntheticFixtureOnly':True,'currency':'TWD','amount':12000,
      'refundStatus':refund['status'],'providerAccepted':refund['provider_status']==0,'isCaptured':refund['is_captured'],
      'paymentStatus':payment,'paymentResubmitted':False}))
    assert refund['provider_status']==0 or refund['status']=='SUCCEEDED','Sandbox refund not yet acknowledged; do not claim completion'


def query_existing_refund():
    from app.refunds import reconcile
    from types import SimpleNamespace
    engine=get_engine()
    with engine.begin() as conn:
        assert conn.execute(text('SELECT current_database()')).scalar_one()=='kinu_tabi_live_sandbox_step6_check'
        order=dict(conn.execute(text("SELECT * FROM payment_orders WHERE owner_uid='sandbox-fixture-only'")).mappings().one())
        row=conn.execute(text('SELECT id FROM refunds WHERE order_no=:id'),{'id':order['order_no']}).mappings().one()
        conn.execute(text('UPDATE refunds SET next_check_at=:now WHERE id=:id'),{'id':row['id'],'now':datetime.now(JAPAN)})
    gateway=TapPay();app=SimpleNamespace(state=SimpleNamespace(engine=engine,payment_gateway=gateway,clock=lambda:datetime.now(JAPAN)))
    reconcile(app,row['id'])
    records=gateway.records(order)
    safe=[{'recordStatus':r.get('record_status'),'amount':r.get('amount'),'originalAmount':r.get('original_amount'),
           'history':[{'action':h.get('action'),'amount':h.get('amount'),'success':h.get('success'),'pending':h.get('is_pending')} for h in r.get('trade_history',[])]} for r in records]
    with engine.connect() as conn:
        refund=conn.execute(text('SELECT status FROM refunds WHERE id=:id'),{'id':row['id']}).scalar_one()
        state=conn.execute(text('SELECT payment_status,capture_status,captured_amount FROM payment_orders WHERE order_no=:id'),{'id':order['order_no']}).mappings().one()
    print(json.dumps({'sandboxOnly':True,'queryOnly':True,'refundStatus':refund,'state':dict(state),'providerFacts':safe}))
