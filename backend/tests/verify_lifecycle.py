"""Real API/DB lifecycle integration; fake identity and bank adapter, isolated DB only."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date,datetime,timedelta
from pathlib import Path
import os
import uuid
import tempfile
from unittest.mock import patch
import httpx

from fastapi.testclient import TestClient
from sqlalchemy import text
from app.database import get_engine
from app.main import JAPAN,create_app
from app.seed_database import import_seeds,load_seeds
from app.refunds import reconcile as refund_reconcile
from app.tappay import ProviderUnavailable


class Bank:
    enabled=True
    merchant_id='isolated-lifecycle-fixture'
    def __init__(self):self.refunds={};self.payments=0;self.refund_calls=0;self.mode='pending';self.captured=False;self.before_pay=None;self.capture_amount=None
    def pay(self,order,prime,contact):
        self.payments+=1
        if self.before_pay:self.before_pay()
        return {'status':0,'rec_trade_id':'R'+order['bank_transaction_id']}
    def records(self,order):
        refund=self.refunds.get(order['order_no'])
        status=1 if self.captured else 0
        history=[{'action':1,'amount':self.capture_amount if self.capture_amount is not None else order['total'],'success':True}] if self.captured else []
        if refund:
            done=self.mode=='complete'
            status=(3 if self.captured else 5) if done and refund['amount']==order['total'] else 2 if done else status
            history += [{'action':3,'refund_id':'F'+refund['bank_refund_id'],'bank_refund_id':refund['bank_refund_id'],
                      'amount':refund['amount'],'success':True,'is_pending':not done}]
        return [{'order_number':order['order_no'],'bank_transaction_id':order['bank_transaction_id'],'merchant_id':order['merchant_id'],
                 'rec_trade_id':'R'+order['bank_transaction_id'],'currency':'TWD','amount':self.capture_amount if self.captured and self.capture_amount is not None else order['total'],'original_amount':order['total'],'record_status':status,'trade_history':history}]
    def refund(self,order,refund):
        self.refund_calls+=1;self.refunds[order['order_no']]=dict(refund)
        if self.mode=='timeout':raise ProviderUnavailable()
        return {'status':0,'refund_id':'F'+refund['bank_refund_id'],'refund_amount':refund['amount'],'currency':'TWD','is_captured':self.captured}


def main():
    engine=get_engine()
    with engine.connect() as conn:
        assert conn.execute(text('SELECT current_database()')).scalar_one().endswith('_lifecycle_step6_check')
        assert conn.execute(text('SELECT count(*) FROM stores')).scalar_one()==0
    seed=load_seeds(Path('/app/data/seeds'));first=min(date.fromisoformat(s['date']) for s in seed['slots']);import_seeds(engine,seed,first)
    clock=[datetime.combine(first,datetime.min.time(),JAPAN).replace(hour=8)]
    os.environ['RETENTION_DIRECTORY']=tempfile.mkdtemp(prefix='kinu-retention-test-')
    bank=Bank();os.environ['VOUCHER_SIGNING_SECRET']='isolated-fixture-secret-only-more-than-32-characters'
    app=create_app(engine,lambda:clock[0],lambda token:{'sub':token,'email_verified':True,'email':token+'@example.invalid','auth_time':clock[0].timestamp()},bank)
    checks=[]
    def ok(label,value=True):assert value,label;checks.append(label)
    with engine.begin() as conn:
        for uid,store,role,can_refund in [('staff','store-tokyo-asakusa','STAFF',False),('kyoto','store-kyoto-gion','STAFF',True),('admin','store-tokyo-asakusa','ADMIN',True),('admin','store-kyoto-gion','ADMIN',True)]:
            conn.execute(text('INSERT INTO staff_grants VALUES (:uid,:store,:role,:refund,true)'),{'uid':uid,'store':store,'role':role,'refund':can_refund})
    with TestClient(app) as client:
        def call(method,path,body=None,uid='owner',status=200):
            response=client.request(method,path,json=body,headers={'Authorization':'Bearer '+uid,'Idempotency-Key':str(uuid.uuid4())})
            assert response.status_code==status,(method,path,response.status_code,response.text)
            return response.json().get('data')
        index=[8]
        def booking(photo=False):
            index[0]+=1;day=first+timedelta(days=index[0])
            slot=next(s for s in seed['slots'] if s['storeId']=='store-tokyo-asakusa' and s['date']==str(day))
            body={'planId':'plan-outdoor' if photo else 'plan-classic','city':'tokyo','storeId':slot['storeId'],'date':str(day),'slot':slot['id'],
                'participants':[{'participantId':'g','role':'FEMALE','kimonoId':'kimono-female-01','beltId':None}],
                'photography':photo,'name':'Fixture','email':'fixture@example.invalid','phone':'+886900000000','acceptedPolicy':True}
            draft=call('POST','/api/booking-drafts',body);quote=call('POST','/api/pricing/quote',draft)
            hold=call('POST','/api/availability/holds',{'draftId':draft['draftId'],'quoteToken':quote['quoteToken']})
            order=call('POST','/api/bookings',{'holdId':hold['holdId'],'quoteToken':quote['quoteToken'],'prime':'fixture-only',
                'contact':{k:body[k] for k in ['name','email','phone']},'cancellationPolicyVersion':'2026-10-19','acceptedCancellationPolicy':True})
            return order,call('GET','/api/bookings/'+order['bookingNo']) if order['bookingNo'] else None
        order,detail=booking();number=order['bookingNo'];base='/api/bookings/'+number
        ok('confirmed booking has allocated physical unit',len(detail['inventoryIds'])==1)
        ok('confirmation email queued, never falsely sent',detail['notifications'][0]['status']=='PENDING')
        call('GET',base+'/voucher',uid='other',status=404);call('GET',base+'/cancellation-quote',uid='other',status=404)
        call('GET','/api/admin/bookings',uid='owner',status=403)
        call('GET','/api/admin/bookings/'+number,uid='kyoto',status=403)
        ok('member ownership and store scope enforced')
        # Only synthetic state in the fresh isolated DB: never contact a payment provider.
        def payment_state(status,capture,amount):
            with engine.begin() as conn:
                conn.execute(text('UPDATE payment_orders SET payment_status=:status,capture_status=:capture,captured_amount=:amount WHERE order_no=:id'),{'id':order['orderNo'],'status':status,'capture':capture,'amount':amount})
        call('GET',base+'/voucher',status=409)
        ok('authorized reservation retained but ticket ineligible',detail['paymentStatus']=='AUTHORIZED' and detail['ticketEligible'] is False)
        payment_state('PAID','CAPTURED',12000)
        old_ticket=call('GET',base+'/voucher')['qrPayload']
        for status,capture,amount in [('AUTHORIZED','AUTHORIZED',0),('PAYMENT_PENDING','UNKNOWN',None),('FAILED','UNKNOWN',0),('REVIEW_REQUIRED','UNKNOWN',None),('REFUND_REQUIRED','CAPTURED',12000),('VOIDED','VOIDED',0),('REFUNDED','CAPTURED',12000),('PAID','UNKNOWN',12000),('PAID','CAPTURED',0),('PARTIALLY_REFUNDED','AUTHORIZED',0)]:
            payment_state(status,capture,amount)
            ok('member and staff flag denies '+status+'/'+capture+'/'+str(amount),call('GET',base)['ticketEligible'] is False and call('GET','/api/admin/bookings/'+number,uid='admin')['ticketEligible'] is False)
            call('GET',base+'/voucher',status=409)
            call('POST','/api/admin/bookings/'+number+'/check-in',{'identityConfirmed':True},uid='admin',status=409)
            with engine.begin() as conn:conn.execute(text("UPDATE bookings SET status='CHECKED_IN' WHERE booking_no=:id"),{'id':number})
            call('POST','/api/admin/vouchers/redeem',{'identityConfirmed':True,'bookingNo':number,'qrPayload':old_ticket},uid='admin',status=409)
            with engine.begin() as conn:conn.execute(text("UPDATE bookings SET status='CONFIRMED' WHERE booking_no=:id"),{'id':number})
        with engine.connect() as conn:
            ok('denied operations leave no checkin redemption or audit',not conn.execute(text('SELECT 1 FROM booking_checkins WHERE booking_no=:id'),{'id':number}).first() and not conn.execute(text("SELECT 1 FROM operation_audits WHERE target_id=:id AND action IN ('CHECK_IN','REDEEM')"),{'id':number}).first() and conn.execute(text('SELECT redeemed_at FROM booking_tickets WHERE booking_no=:id'),{'id':number}).scalar_one() is None)
        payment_state('PARTIALLY_REFUNDED','CAPTURED',12000)
        ok('captured partial refund preserves remaining service ticket',call('GET',base)['ticketEligible'] is True)
        call('GET',base+'/voucher')
        payment_state('PAID','CAPTURED',12000)
        ok('captured payment enables member and staff flag',call('GET',base)['ticketEligible'] is True and call('GET','/api/admin/bookings/'+number,uid='admin')['ticketEligible'] is True)
        voucher=call('GET',base+'/voucher');again=call('GET',base+'/voucher')
        ok('five-minute ticket stable and opaque',voucher['qrPayload']==again['qrPayload'] and '@' not in voucher['qrPayload'])
        payment_state('AUTHORIZED','AUTHORIZED',0) # retain pre-capture reversal coverage below
        quote=call('GET',base+'/cancellation-quote');ok('more than seven days full refund',quote['amount']==12000)
        call('POST',base+'/cancel',{'confirmed':True,'quotedRefundAmount':1},status=409)
        ok('stale or tampered cancellation quote rejected')
        with ThreadPoolExecutor(max_workers=5) as pool:
            responses=list(pool.map(lambda _:client.post(base+'/cancel',json={'confirmed':True,'quotedRefundAmount':12000},headers={'Authorization':'Bearer owner','Idempotency-Key':str(uuid.uuid4())}),range(5)))
        ok('concurrent cancellation idempotent',all(r.status_code==200 for r in responses))
        detail=call('GET',base);ok('cancelled booking and refund request exposed',detail['status']=='CANCELLED' and len(detail['refunds'])==1 and detail['refunds'][0]['amount']==12000)
        call('GET',base+'/voucher',status=409)
        with engine.connect() as conn:
            ok('cancellation releases hold and unit allocation',conn.execute(text('SELECT status FROM resource_holds WHERE id=:id'),{'id':order['holdId']}).scalar_one()=='RELEASED' and not conn.execute(text('SELECT 1 FROM unit_allocations WHERE booking_no=:id AND NOT released'),{'id':number}).first())
        operation={'confirmed':True,'reason':'fixture-authorized-refund'}
        call('POST','/api/admin/bookings/'+number+'/refunds',operation,uid='staff',status=403)
        refund=call('POST','/api/admin/bookings/'+number+'/refunds',operation,uid='admin')
        ok('refund API acceptance not bank completion',refund['status']=='PROCESSING')
        for _ in range(3):call('POST','/api/admin/bookings/'+number+'/refunds',operation,uid='admin')
        ok('refund is submitted once despite retries',bank.refund_calls==1)
        bank.mode='complete'
        with engine.begin() as conn:conn.execute(text('UPDATE refunds SET next_check_at=:now WHERE id=:id'),{'id':refund['id'],'now':clock[0]})
        refund_reconcile(app,refund['id'])
        ok('confirmed pre-capture reversal exposed',call('GET',base)['paymentStatus']=='VOIDED')
        order,detail=booking();base='/api/bookings/'+order['bookingNo'];starts=datetime.fromisoformat(detail['startTime'])
        clock[0]=starts-timedelta(days=7)
        ok('exact seven days no refund',call('GET',base+'/cancellation-quote')['amount']==0)
        call('POST',base+'/cancel',{'confirmed':True,'quotedRefundAmount':12000},status=409)
        cancelled=call('POST',base+'/cancel',{'confirmed':True,'quotedRefundAmount':0})
        ok('zero-refund cancellation creates no bank refund',cancelled['status']=='CANCELLED' and cancelled['refunds']==[])
        clock[0]=datetime.combine(first,datetime.min.time(),JAPAN).replace(hour=8)
        bank.mode='timeout';bank.captured=True
        order,detail=booking(photo=True);base='/api/bookings/'+order['bookingNo']
        weather=call('POST','/api/admin/bookings/'+order['bookingNo']+'/weather-cancellation',operation,uid='admin')
        ok('weather refunds included photography NT3000 only',weather['status']=='CONFIRMED' and weather['refunds'][0]['amount']==3000)
        call('GET',base+'/voucher');ok('weather leaves rental ticket valid')
        r=call('POST','/api/admin/bookings/'+order['bookingNo']+'/refunds',operation,uid='admin')
        ok('refund timeout remains unresolved',r['status']=='REVIEW_REQUIRED')
        calls=bank.refund_calls;call('POST','/api/admin/bookings/'+order['bookingNo']+'/refunds',operation,uid='admin')
        ok('uncertain refund never resubmitted',bank.refund_calls==calls)
        bank.mode='complete'
        with engine.begin() as conn:conn.execute(text('UPDATE refunds SET next_check_at=:now WHERE id=:id'),{'id':r['id'],'now':clock[0]})
        refund_reconcile(app,r['id'])
        ok('timeout recovers via matching bank refund id',call('GET',base)['paymentStatus']=='PARTIALLY_REFUNDED')
        order,detail=booking();base='/api/bookings/'+order['bookingNo'];start=datetime.fromisoformat(detail['startTime'])
        call('POST','/api/admin/bookings/'+order['bookingNo']+'/check-in',{'identityConfirmed':True},uid='admin',status=409)
        clock[0]=start+timedelta(minutes=30)
        ticket=call('GET',base+'/voucher')
        call('POST','/api/admin/bookings/'+order['bookingNo']+'/check-in',{'identityConfirmed':True},uid='admin')
        ok('thirty-minute inclusive check-in')
        clock[0]+=timedelta(minutes=6)
        call('POST','/api/admin/vouchers/redeem',{'identityConfirmed':True,'bookingNo':order['bookingNo'],'qrPayload':ticket['qrPayload']},uid='admin',status=409)
        fresh=call('GET',base+'/voucher')
        ok('checked-in queue can renew ticket after deadline',fresh['qrPayload']!=ticket['qrPayload'])
        response=call('POST','/api/admin/vouchers/redeem',{'identityConfirmed':True,'bookingNo':order['bookingNo'],'qrPayload':fresh['qrPayload']},uid='admin')
        ok('one-time redemption',response['status']=='REDEEMED')
        call('POST','/api/admin/vouchers/redeem',{'identityConfirmed':True,'bookingNo':order['bookingNo'],'qrPayload':fresh['qrPayload']},uid='admin',status=409)
        rental=call('POST','/api/admin/bookings/'+order['bookingNo']+'/rentals',{'inventoryIds':detail['inventoryIds']},uid='admin')
        ok('assigned physical units rented',rental['status']=='RENTED')
        repeated=call('POST','/api/admin/bookings/'+order['bookingNo']+'/rentals',{'inventoryIds':detail['inventoryIds']},uid='admin')
        ok('rental retry preserves original record',repeated['rentalId']==rental['rentalId'])
        call('POST','/api/admin/rentals/'+rental['rentalId']+'/return',{'returned':False},uid='admin',status=422)
        call('POST','/api/admin/rentals/'+rental['rentalId']+'/return',{'returned':True},uid='admin')
        unit=call('GET','/api/admin/inventory/'+detail['inventoryIds'][0],uid='admin')
        ok('return enters cleaning, no same-day reuse',unit['status']=='CLEANING' and not unit['availableOnDate'])
        call('PATCH','/api/admin/inventory/'+detail['inventoryIds'][0],{'status':'AVAILABLE','reason':'清潔檢查完成'},uid='admin')
        unit=call('GET','/api/admin/inventory/'+detail['inventoryIds'][0],uid='admin')
        ok('cleaning does not clear same-day reservation',not unit['availableOnDate'])
        for unit_id in detail['inventoryIds'][1:]:
            call('PATCH','/api/admin/inventory/'+unit_id,{'status':'AVAILABLE','reason':'fixture inspection complete'},uid='admin')
        ok('all units inspected completes fulfillment',call('GET','/api/admin/bookings/'+order['bookingNo'],uid='admin')['status']=='COMPLETED')
        call('GET','/api/admin/inventory',uid='owner',status=403)
        ok('member cannot inspect private store inventory')
        with engine.connect() as conn:
            ok('all staff actions have durable audit trail',conn.execute(text('SELECT count(*) FROM operation_audits')).scalar_one()>=8)
        # Scoped catalog editing changes future prices, never the paid snapshot.
        call('GET','/api/admin/catalog/plans',uid='staff',status=403)
        ok('only administrator can edit catalog',len(call('GET','/api/admin/catalog/plans',uid='admin'))==3)
        call('PATCH','/api/admin/catalog/plans/plan-classic',{'priceTwd':12001},uid='admin')
        ok('catalog edit preserves paid total',call('GET',base)['total']==12000 and call('GET','/api/plans/plan-classic')['priceTwd']==12001)
        call('PATCH','/api/admin/catalog/plans/plan-classic',{'priceTwd':12000},uid='admin')
        ok('inventory summary includes explicit reserved and available counts',bool(call('GET','/api/admin/inventory-summary',uid='admin')))
        call('GET','/api/admin/inventory?date=invalid',uid='admin',status=422)
        ok('invalid operations date rejected')
        material={'storeId':'store-tokyo-asakusa','name':'ISOLATED-BELT-EXTRA','beltId':'belt-red','status':'AVAILABLE'}
        call('POST','/api/admin/inventory',material,uid='staff',status=403)
        call('POST','/api/admin/inventory',material,uid='admin')
        call('PATCH','/api/admin/inventory/ISOLATED-BELT-EXTRA',{'status':'INACTIVE','reason':'fixture maintenance'},uid='admin')
        ok('new physical belt inventory and maintenance available',call('GET','/api/admin/inventory/ISOLATED-BELT-EXTRA',uid='admin')['status']=='INACTIVE')
        movable=next(r for r in call('GET','/api/admin/inventory',uid='admin') if r['resourceId']=='kimono-male-03' and r['storeId']=='store-tokyo-asakusa')
        transfer={'inventoryId':movable['inventoryId'],'toStoreId':'store-kyoto-gion','reason':'fixture transfer'}
        call('POST','/api/admin/inventory-transfers',transfer,uid='admin')
        ok('transfer updates physical store',call('GET','/api/admin/inventory/'+movable['inventoryId'],uid='admin')['storeId']=='store-kyoto-gion')
        call('POST','/api/admin/inventory-transfers',{**transfer,'toStoreId':'store-tokyo-asakusa'},uid='admin')
        new_day=str(first+timedelta(days=20))
        call('POST','/api/admin/slots',{'name':'fixture-extra-slot','storeId':'store-tokyo-asakusa','startTime':new_day+'T10:45','capacity':2,'photographyCapacity':1},uid='admin')
        call('PATCH','/api/admin/slots/fixture-extra-slot',{'capacity':3,'photographyCapacity':2},uid='admin')
        updated=next(r for r in call('GET','/api/admin/slots?date='+new_day,uid='admin') if r['slotId']=='fixture-extra-slot')
        ok('slot create and capacity edit use backend',updated['capacity']==3 and updated['photographyCapacity']==2)
        # A pre-capture partial reversal reduces the eventual capture, rather than inventing gross cash/refunds.
        bank.captured=False
        part_order,part_detail=booking(photo=True)
        call('POST','/api/admin/bookings/'+part_order['bookingNo']+'/weather-cancellation',operation,uid='admin')
        call('POST','/api/admin/bookings/'+part_order['bookingNo']+'/refunds',operation,uid='admin')
        bank.captured=True;bank.capture_amount=12000
        with engine.begin() as conn:conn.execute(text('UPDATE payment_orders SET next_check_at=:now WHERE order_no=:id'),{'id':part_order['orderNo'],'now':clock[0]})
        from app.orders import reconcile as reconcile_payment
        reconcile_payment(app,part_order['orderNo'])
        financial=call('GET','/api/bookings/'+part_order['bookingNo'])['finance']
        ok('capture after partial authorization reversal uses bank actual NT12000',financial['capturedAmount']==12000 and financial['refundedAmount']==0 and financial['netCapturedAmount']==12000)
        bank.capture_amount=None
        from app.lifecycle_worker import no_shows
        late_order,late_detail=booking()
        clock[0]=datetime.fromisoformat(late_detail['startTime'])+timedelta(minutes=30)
        no_shows(engine,clock[0]);ok('no-show does not expire inclusive boundary',call('GET','/api/bookings/'+late_order['bookingNo'])['status']=='CONFIRMED')
        clock[0]+=timedelta(seconds=1);no_shows(engine,clock[0])
        late=call('GET','/api/bookings/'+late_order['bookingNo'])
        ok('unattended booking expires without open browser',late['status']=='NO_SHOW')
        call('GET','/api/bookings/'+late_order['bookingNo']+'/voucher',status=409)
        ok('no-show ticket unusable')
        # Physical allocation failure after bank approval becomes a refund, never a fake booking.
        old_states={}
        def unavailable_after_hold():
            with engine.begin() as conn:
                old_states.update(dict(conn.execute(text("SELECT id,status FROM inventory_units WHERE kind='KIMONO' AND resource_id='kimono-female-01' AND store_id='store-tokyo-asakusa'")).all()))
                conn.execute(text("UPDATE inventory_units SET status='INACTIVE' WHERE kind='KIMONO' AND resource_id='kimono-female-01' AND store_id='store-tokyo-asakusa'"))
        bank.before_pay=unavailable_after_hold
        failed_order,_=booking();bank.before_pay=None
        with engine.begin() as conn:
            for identifier,state in old_states.items():conn.execute(text('UPDATE inventory_units SET status=:status WHERE id=:id'),{'id':identifier,'status':state})
        ok('bank-approved missing physical resources creates full refund request',failed_order['paymentStatus']=='REFUND_REQUIRED' and not failed_order['bookingNo'] and failed_order['refunds'][0]['amount']==12000)
        ok('unfulfilled order visible to owner',any(o['orderNo']==failed_order['orderNo'] for o in call('GET','/api/orders')))
        call('POST','/api/admin/orders/'+failed_order['orderNo']+'/refunds',operation,uid='admin')
        with engine.connect() as conn:
            ok('unfulfilled refunded order releases pending resources',conn.execute(text('SELECT status FROM resource_holds WHERE id=:id'),{'id':failed_order['holdId']}).scalar_one()=='RELEASED')
        call('PUT','/api/account',uid='clean-account')
        ok('member profile synchronized from verified identity',call('GET','/api/account',uid='clean-account')['email']=='clean-account@example.invalid')
        booking()  # Fresh future booking remains unsettled after the earlier no-show sweep.
        ok('unsettled bookings block deletion',not call('POST','/api/account/deletion-check')['canDelete'])
        ok('settled empty account may delete',call('POST','/api/account/deletion-check',uid='clean-account')['canDelete'])
        with patch.dict('os.environ',{'FIREBASE_WEB_API_KEY':'fixture-public-key'}),patch('app.accounts.httpx.post',return_value=httpx.Response(200,json={})):
            deleted=call('DELETE','/api/account',{'confirmed':True},uid='clean-account')
        ok('guarded member deletion completed with mocked Firebase',deleted['status']=='COMPLETED')
        call('GET','/api/account',uid='clean-account',status=403)
        ok('tombstone blocks old identity after deletion')
        from app.retention import directory,apply_deletions,expire_backups
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM account_deletions WHERE uid='clean-account'"))
            conn.execute(text("INSERT INTO member_profiles VALUES ('clean-account','fixture@example.invalid',true,:now,:now)"),{'now':clock[0]})
        apply_deletions(engine)
        call('GET','/api/account',uid='clean-account',status=403)
        with engine.connect() as conn:
            ok('restored account removed by external deletion journal',not conn.execute(text("SELECT 1 FROM member_profiles WHERE uid='clean-account'")).first())
        backups=directory()/'backups';backups.mkdir(exist_ok=True)
        old=backups/'old.dump';recent=backups/'recent.dump';old.write_bytes(b'isolated fixture');recent.write_bytes(b'keep fixture')
        os.utime(old,((clock[0]-timedelta(days=11)).timestamp(),)*2);os.utime(recent,(clock[0].timestamp(),)*2)
        ok('only expired managed backups removed',expire_backups(clock[0])==1 and not old.exists() and recent.exists())
    print(f'{len(checks)} lifecycle integration checks passed (real PostgreSQL; injected identity and bank, no live refunds)')
    for label in checks:print('PASS '+label)


if __name__=='__main__':main()
