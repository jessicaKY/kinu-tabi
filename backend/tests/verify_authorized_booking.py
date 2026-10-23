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
        assert c.execute(text('SELECT current_database()')).scalar_one().endswith('_authorized_check')
        assert c.execute(text('SELECT count(*) FROM stores')).scalar_one()==0
    seed=load_seeds(Path('/app/data/seeds'));first=min(date.fromisoformat(s['date']) for s in seed['slots']);import_seeds(engine,seed,first)
    initial=datetime.combine(first,datetime.min.time(),JAPAN).replace(hour=8);clock=[initial]
    os.environ['VOUCHER_SIGNING_SECRET']='authorized-policy-isolated-secret-over-32-characters'
    bank=RecordBank();app=create_app(engine,lambda:clock[0],lambda token:{'sub':token,'email_verified':True,'email':token+'@example.invalid'},bank)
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
        o=start();path='/api/orders/'+o['orderNo']
        ok('pay response alone cannot confirm reservation',o['bookingNo'] is None and o['paymentStatus']=='PAYMENT_PENDING')
        bank.visibility='visible';clock[0]+=timedelta(seconds=46);o=call('GET',path);n=o['bookingNo'];bp='/api/bookings/'+n
        ok('matching Record authorization immediately confirms booking before capture',bool(n) and o['status']=='CONFIRMED' and o['paymentStatus']=='AUTHORIZED')
        b=call('GET',bp)
        ok('financial capture and settlement stay truthful',b['finance']['capturedAmount']==0 and b['finance']['captureStatus']=='AUTHORIZED' and b['finance']['settlementStatus']=='NOT_CONNECTED')
        ok('server enables owner ticket on verified authorization',b['ticketEligible'] is True)
        v=call('GET',bp+'/voucher');ok('authorized booking receives both QR and manual code',v['qrPayload'].startswith('KT1.') and len(v['redemptionCode'])==6)
        def counts():
            with engine.connect() as c:return [c.execute(text(sql),{'id':n}).scalar_one() for sql in ["SELECT count(*) FROM unit_allocations WHERE booking_no=:id","SELECT count(*) FROM notification_jobs WHERE booking_no=:id AND kind='BOOKING_CONFIRMED'"]]
        before=counts();clock[0]+=timedelta(seconds=46);again=call('GET',path)
        ok('repeated authorization keeps one booking allocation and confirmation',again['bookingNo']==n and counts()==before and before==[1,1])
        admin=next(r for r in call('GET','/api/admin/bookings',uid='admin') if r['bookingNo']==n)
        ok('staff sees confirmed authorization and accurate capture',admin['ticketEligible'] and admin['finance']['capturedAmount']==0)
        orders=call('GET','/api/admin/orders',uid='admin');admin_order=next(r for r in orders if r['orderNo']==o['orderNo'])
        ok('staff transactions separately expose capture status',admin_order['paymentStatus']=='AUTHORIZED' and admin_order['finance']['captureStatus']=='AUTHORIZED')
        clock[0]=datetime.fromisoformat(b['startTime']);v=call('GET',bp+'/voucher')
        call('POST','/api/admin/bookings/'+n+'/check-in',{'identityConfirmed':True},uid='admin')
        result=call('POST','/api/admin/vouchers/redeem',{'bookingNo':n,'identityConfirmed':True,'redemptionCode':v['redemptionCode']},uid='admin')
        ok('verified authorization permits checkin and manual redemption',result['status']=='REDEEMED')
        bank.captured=True;clock[0]+=timedelta(seconds=46);paid=call('GET',path)
        ok('later capture updates finance without a second booking',paid['paymentStatus']=='PAID' and paid['bookingNo']==n and counts()==before)
        b=call('GET',bp);ok('capture does not reset redemption or invent settlement',b['status']=='REDEEMED' and b['finance']['capturedAmount']==b['total'] and b['finance']['settlementStatus']=='NOT_CONNECTED')
        bank.captured=False;bank.visibility='mismatch';bad=start()
        ok('mismatched authorized record cannot create booking',bad['bookingNo'] is None and bad['paymentStatus']=='REVIEW_REQUIRED')
        base={'payment_status':'AUTHORIZED','capture_status':'AUTHORIZED','captured_amount':0,'total':12300,'provider_status':0,'rec_trade_id':'verified'}
        ok('authorization does not masquerade as captured payment',payment_accepted(base) and not payment_collected(base))
        for changes in [{'payment_status':'PAYMENT_PENDING'},{'payment_status':'FAILED'},{'payment_status':'REVIEW_REQUIRED'},{'rec_trade_id':None},{'provider_status':4},{'capture_status':'VOIDED'}]:
            assert not payment_accepted({**base,**changes}),changes
        ok('pending failed revoked incomplete and review states remain blocked')
        bank.visibility='visible';second=start();n2=second['bookingNo'];b2=call('GET','/api/bookings/'+n2);clock[0]=datetime.fromisoformat(b2['startTime']);v2=call('GET','/api/bookings/'+n2+'/voucher')
        call('POST','/api/admin/bookings/'+n2+'/check-in',{'identityConfirmed':True},uid='admin')
        qr=call('POST','/api/admin/vouchers/redeem',{'bookingNo':n2,'identityConfirmed':True,'qrPayload':v2['qrPayload']},uid='admin')
        ok('scanner QR also works before capture after verified authorization',qr['status']=='REDEEMED')
        ok('only fixture setup pays through injected fake bank; no refund requests',bank.payments==3 and bank.refund_calls==0)
    print(json.dumps({'passed':True,'checks':checks,'count':len(checks),'externalProviderCalls':0},ensure_ascii=False))

if __name__=='__main__':main()
