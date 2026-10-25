"""Step 5 integration and concurrent contention tests in an isolated *_step5_check DB."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import os
import time
import uuid
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.database import get_engine
from app.expire_holds import expire
from app.identity import verify_firebase
from app.main import JAPAN, create_app
from app.seed_database import import_seeds, load_seeds


def main():
    engine = get_engine()
    with engine.connect() as conn:
        assert conn.execute(text('SELECT current_database()')).scalar_one().endswith('_step5_check')
        assert conn.execute(text('SELECT count(*) FROM stores')).scalar_one() == 0, 'Use a new isolated test database'
    seeds = load_seeds(Path(__file__).resolve().parents[1] / 'data/seeds')
    day = min(date.fromisoformat(s['date']) for s in seeds['slots'])
    import_seeds(engine, seeds, day)
    clock = [datetime.combine(day, datetime.min.time(), JAPAN).replace(hour=8)]
    slot_ids = [s['id'] for s in seeds['slots'] if s['storeId'] == 'store-tokyo-asakusa' and s['date'] == str(day)]
    def identity(token):
        if token == 'bad':
            raise HTTPException(401, '無效憑證')
        return {'sub': token, 'email_verified': token != 'unverified'}
    app = create_app(engine=engine, clock=lambda: clock[0], identity_verifier=identity)
    checks = []
    def ok(name, condition):
        assert condition, name
        checks.append(name)
    def clear_holds():
        with engine.begin() as conn:
            conn.execute(text('DELETE FROM hold_items'))
            conn.execute(text('DELETE FROM resource_holds'))
    def body(plan='plan-classic', people=None):
        return {'planId': plan, 'city': 'tokyo', 'storeId': 'store-tokyo-asakusa', 'date': str(day), 'slot': slot_ids[0],
                'participants': people or [{'participantId': 'f1', 'role': 'FEMALE', 'kimonoId': 'kimono-female-01', 'beltId': None}],
                'photography': False, 'name': '測試旅客', 'email': 'fixture@example.invalid', 'phone': '+81000000000', 'acceptedPolicy': True}
    with TestClient(app) as client:
        def call(method, path, data=None, uid='user-a', key=None, expected=200):
            headers = {'Authorization': 'Bearer ' + uid, 'Idempotency-Key': key or str(uuid.uuid4())} if uid else {}
            res = client.request(method, path, json=data, headers=headers)
            assert res.status_code == expected, (method, path, res.status_code, res.text)
            return res.json().get('data')
        def save(data=None, uid='user-a'):
            return call('POST', '/api/booking-drafts', data or body(), uid)
        def quote(draft, uid='user-a'):
            return call('POST', '/api/pricing/quote', draft, uid)
        def hold(draft, quoted, uid='user-a', key=None, expected=200):
            return call('POST', '/api/availability/holds', {'draftId': draft['draftId'], 'quoteToken': quoted['quoteToken']}, uid, key, expected)
        def inventory(resource='kimono-female-01'):
            return next(i for i in call('GET', f'/api/stores/store-tokyo-asakusa/inventory?date={day}') if i['resourceId'] == resource)['remainingQuantity']
        def remaining():
            return call('GET', f'/api/stores/store-tokyo-asakusa/availability?from={day}&to={day}')[0]['remainingCapacity']
        # Authentication, strict data validation and ownership.
        for uid, status in [(None,401),('bad',401),('unverified',403)]:
            call('POST', '/api/booking-drafts', body(), uid, expected=status)
            ok('authentication ' + str(uid), True)
        for patch_body in ({'total': 1}, {'participants': []}, {'photography': 'true'}, {'date':'2026-99-99'}, {'city':'kyoto'}):
            call('POST', '/api/booking-drafts', {**body(), **patch_body}, expected=422)
            ok('reject invalid payload ' + str(list(patch_body)), True)
        male = [{'participantId':'m1','role':'MALE','kimonoId':'kimono-male-01','beltId':'belt-red'}]
        call('POST','/api/booking-drafts',body(people=male),expected=422)
        ok('male cannot select belt',True)
        wrong = body();wrong['participants'][0]['kimonoId']='kimono-male-01'
        call('POST','/api/booking-drafts',wrong,expected=422);ok('role must match SKU',True)
        key=str(uuid.uuid4());d=call('POST','/api/booking-drafts',body(),key=key)
        ok('draft POST idempotent',call('POST','/api/booking-drafts',body(),key=key)==d)
        call('POST','/api/booking-drafts',{**body(),'name':'不同'},key=key,expected=409);ok('draft idempotency conflict',True)
        call('GET','/api/booking-drafts/'+d['draftId'],uid='other',expected=404)
        call('POST','/api/pricing/quote',d,uid='other',expected=404);ok('draft ownership',True)
        q=quote(d);ok('server TWD base',q['total']==12000 and q['currency']=='TWD')
        ok('quote does not reserve',inventory()==3 and remaining()==6)
        # Package, extras, photography and included services.
        couple=[{'participantId':'f','role':'FEMALE','kimonoId':'kimono-female-02','beltId':'belt-red'},
                {'participantId':'m','role':'MALE','kimonoId':'kimono-male-03'}]
        ok('couple base counted once plus belt',quote(save(body('plan-couple',couple)))['total']==22300)
        trio=couple+[{'participantId':'g','role':'FEMALE','kimonoId':'kimono-female-03'}]
        ok('third guest fee',quote(save(body('plan-couple',trio)))['total']==29300)
        outdoor=body('plan-outdoor');outdoor['photography']=True
        oq=quote(save(outdoor));ok('included photography not double charged',oq['total']==15000)
        option=body();option['photography']=True
        ok('optional photography once per booking',quote(save(option))['total']==15000)
        call('POST','/api/booking-drafts',body('plan-couple'),expected=422);ok('couple minimum two',True)
        # Price / version changes invalidate quote before reservation.
        pd=save();pq=quote(pd)
        with engine.begin() as conn:conn.execute(text("UPDATE plans SET price_twd=5100 WHERE id='plan-classic'"))
        hold(pd,pq,expected=409);ok('price change rejects old quote',inventory()==3)
        with engine.begin() as conn:conn.execute(text("UPDATE plans SET price_twd=12000 WHERE id='plan-classic'"))
        changed={**body(),'name':'測試二','version':pd['version']}
        pd2=call('PATCH','/api/booking-drafts/'+pd['draftId'],changed)
        hold(pd,pq,expected=409);ok('draft change invalidates quote',True)
        call('PATCH','/api/booking-drafts/'+pd['draftId'],{**changed,'name':'測試三'},expected=409);ok('optimistic draft version',True)
        # Hold idempotency, immutable deadline, remaining counts and owned cancellation.
        hk=str(uuid.uuid4());h=hold(d,q,key=hk)
        ok('hold is 10 minutes',datetime.fromisoformat(h['expiresAt'])-clock[0]==timedelta(minutes=10))
        ok('hold decrements daily SKU and slot',inventory()==2 and remaining()==5)
        clock[0]+=timedelta(minutes=1)
        repeat=hold(d,q,key=hk);ok('retry no double hold or renewal',repeat['holdId']==h['holdId'] and repeat['expiresAt']==h['expiresAt'] and inventory()==2)
        otherq=quote(save());hold(d,otherq,key=hk,expected=409);ok('hold key conflict',True)
        call('GET','/api/availability/holds/'+h['holdId'],uid='other',expected=404)
        call('DELETE','/api/availability/holds/'+h['holdId'],uid='other',expected=404);ok('hold ownership',True)
        refreshed=call('GET','/api/availability/holds/'+h['holdId']);ok('GET cannot extend expiry',refreshed['expiresAt']==h['expiresAt'])
        call('PATCH','/api/booking-drafts/'+d['draftId'],{**body(),'name':'更改','version':d['version']},expected=409);ok('active hold prevents draft mutation',True)
        call('DELETE','/api/availability/holds/'+h['holdId']);call('DELETE','/api/availability/holds/'+h['holdId'])
        ok('release idempotent restores resources',inventory()==3 and remaining()==6)
        hold(d,q,expected=409);ok('released quote cannot reserve again',True)
        # Expiry exact boundary; pending and confirmed must not be released by the sweeper.
        ed=save();eq=quote(ed);eh=hold(ed,eq);clock[0]=datetime.fromisoformat(eh['expiresAt'])
        ok('expired hold excluded immediately without worker',inventory()==3 and remaining()==6)
        ok('GET reports expired',call('GET','/api/availability/holds/'+eh['holdId'])['status']=='EXPIRED')
        hold(ed,eq,expected=409);ok('expired quote rejected',True)
        # Simulate the future payment transition ONLY in isolated DB; no payment endpoint exists.
        with engine.begin() as conn:
            conn.execute(text("UPDATE resource_holds SET status='PAYMENT_PENDING',expires_at=CURRENT_TIMESTAMP-interval '1 minute' WHERE id=:id"),{'id':eh['holdId']})
        expire(engine)
        ok('pending survives expiry worker',inventory()==2)
        call('DELETE','/api/availability/holds/'+eh['holdId'],expected=409);ok('pending cannot be directly released',True)
        with engine.begin() as conn:conn.execute(text("UPDATE resource_holds SET status='CONFIRMED' WHERE id=:id"),{'id':eh['holdId']})
        expire(engine);ok('confirmed remains allocated',inventory()==2)
        clear_holds()
        call('POST','/api/pricing/quote',d,uid='unverified',expected=403)
        call('POST','/api/availability/holds',{'draftId':d['draftId'],'quoteToken':q['quoteToken']},uid='unverified',expected=403)
        ok('unverified member cannot quote or hold',True)
        # All-or-nothing failure: second participant missing inventory.
        badcouple=body('plan-couple',couple)
        bd=save(badcouple);bq=quote(bd)
        with engine.begin() as conn:conn.execute(text("UPDATE kimono_inventory SET quantity=0 WHERE kimono_id='kimono-male-03'"))
        hold(bd,bq,expected=409)
        ok('no partial allocation on full-party failure',inventory('kimono-female-02')==3 and inventory('belt-red')==3 and remaining()==6)
        with engine.begin() as conn:conn.execute(text("UPDATE kimono_inventory SET quantity=3 WHERE kimono_id='kimono-male-03'"))
        repeated=body(people=[{'participantId':'a','role':'FEMALE','kimonoId':'kimono-female-03','beltId':'belt-red'},
                             {'participantId':'b','role':'FEMALE','kimonoId':'kimono-female-03','beltId':'belt-red'}])
        rd=save(repeated);rq=quote(rd)
        with engine.begin() as conn:conn.execute(text("UPDATE belt_inventory SET quantity=1 WHERE belt_id='belt-red' AND store_id='store-tokyo-asakusa'"))
        hold(rd,rq,expected=409);ok('duplicate SKU quantities aggregated and belt shortage atomic',inventory('kimono-female-03')==3 and remaining()==6)
        with engine.begin() as conn:conn.execute(text("UPDATE belt_inventory SET quantity=3 WHERE belt_id='belt-red' AND store_id='store-tokyo-asakusa'"))
        rh=hold(rd,rq);ok('two same SKUs allocate two units',inventory('kimono-female-03')==1 and inventory('belt-red')==1)
        clear_holds()
        # Concurrent requests at different slots share the same DAILY stock (3 copies).
        fixtures=[]
        for i in range(8):
            b=body();b['slot']=slot_ids[i];u='race'+str(i);dd=save(b,u);fixtures.append((dd,quote(dd,u),u,str(uuid.uuid4())))
        with ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(lambda f: client.post('/api/availability/holds',json={'draftId':f[0]['draftId'],'quoteToken':f[1]['quoteToken']},headers={'Authorization':'Bearer '+f[2],'Idempotency-Key':f[3]}),fixtures))
        ok('concurrent stock: exactly 3 of 8 succeed across different slots',[r.status_code for r in results].count(200)==3 and all(r.status_code in (200,409) for r in results))
        ok('daily stock cannot go negative',inventory()==0)
        clear_holds()
        # Same slot: differing garment stock sufficient, capacity limited to 2 people.
        with engine.begin() as conn:conn.execute(text('UPDATE slots SET capacity=2 WHERE id=:id'),{'id':slot_ids[0]})
        fixtures=[]
        for i in range(6):
            b=body();b['participants'][0]['kimonoId']='kimono-female-0'+str(i%3+1);u='slotrace'+str(i);dd=save(b,u);fixtures.append((dd,quote(dd,u),u,str(uuid.uuid4())))
        with ThreadPoolExecutor(max_workers=6) as pool:
            results=list(pool.map(lambda f: client.post('/api/availability/holds',json={'draftId':f[0]['draftId'],'quoteToken':f[1]['quoteToken']},headers={'Authorization':'Bearer '+f[2],'Idempotency-Key':f[3]}),fixtures))
        ok('concurrent slot capacity: exactly 2 of 6 succeed',[r.status_code for r in results].count(200)==2 and all(r.status_code in (200,409) for r in results))
        ok('sold-out slot hidden',all(s['id']!=slot_ids[0] for s in call('GET',f'/api/stores/store-tokyo-asakusa/availability?from={day}&to={day}')))
        clear_holds()
        with engine.begin() as conn:conn.execute(text('UPDATE slots SET capacity=6 WHERE id=:id'),{'id':slot_ids[0]})
        # 6 identical simultaneous retries allocate just once.
        dd=save();qq=quote(dd);key=str(uuid.uuid4())
        with ThreadPoolExecutor(max_workers=6) as pool:
            results=list(pool.map(lambda _: client.post('/api/availability/holds',json={'draftId':dd['draftId'],'quoteToken':qq['quoteToken']},headers={'Authorization':'Bearer user-a','Idempotency-Key':key}),range(6)))
        ok('concurrent idempotent replay',all(r.status_code==200 for r in results) and len({r.json()['data']['holdId'] for r in results})==1 and inventory()==2)
        hh=results[0].json()['data']
        with engine.begin() as conn:conn.execute(text("UPDATE resource_holds SET expires_at=CURRENT_TIMESTAMP-interval '1 minute',created_at=CURRENT_TIMESTAMP-interval '11 minutes' WHERE id=:id"),{'id':hh['holdId']})
        ok('expiry sweep marks unpaid only',expire(engine)==1 and inventory()==3)
        # Cross-store isolation and closed/day checks.
        ky=body();ky['city']='kyoto';ky['storeId']='store-kyoto-gion';ky['slot']=next(s['id'] for s in seeds['slots'] if s['storeId']==ky['storeId'] and s['date']==str(day))
        kd=save(ky);kq=quote(kd);hold(kd,kq);ok('other store stock independent',inventory()==3)
        closed=save();closedq=quote(closed)
        with engine.begin() as conn:conn.execute(text('UPDATE stores SET special_closures=ARRAY[:day]::date[] WHERE id=:id'),{'day':day,'id':'store-tokyo-asakusa'})
        hold(closed,closedq,expected=409);ok('closure rechecked at hold',True)
        caps=call('GET','/api/health')
        ok('payment route remains protected by authentication',client.post('/api/bookings',json={}).status_code==401)
        cors=client.options('/api/availability/holds',headers={'Origin':'http://127.0.0.1:5173','Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'authorization,idempotency-key,content-type'})
        ok('CORS permits authorized browser hold requests',cors.status_code==200)
    # Real RS256 verification code with local test keys, never an application bypass.
    os.environ['FIREBASE_PROJECT_ID']='kinu-tabi-aa353'
    private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    now=int(time.time());claims={'sub':'test-user','aud':'kinu-tabi-aa353','iss':'https://securetoken.google.com/kinu-tabi-aa353','iat':now,'exp':now+300,'auth_time':now,'email_verified':True}
    with patch('app.identity.certificates',return_value={'test-key':private.public_key()}):
        def token(c):return jwt.encode(c,private,algorithm='RS256',headers={'kid':'test-key'})
        ok('RS256 signature and Firebase claims verified',verify_firebase(token(claims))['sub']=='test-user')
        for bad in ({'aud':'wrong'}, {'iss':'wrong'}, {'exp':now-1}, {'sub':''}, {'auth_time':now+100}, {'iat':now+100}):
            try:verify_firebase(token({**claims,**bad}))
            except HTTPException as exc:ok('reject JWT '+str(list(bad)),exc.status_code==401)
            else:raise AssertionError('Accepted invalid JWT')
        attacker=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        try:verify_firebase(jwt.encode(claims,attacker,algorithm='RS256',headers={'kid':'test-key'}))
        except HTTPException as exc:ok('reject forged RSA signature',exc.status_code==401)
        else:raise AssertionError('Accepted forged signature')
        try:verify_firebase(jwt.encode(claims,'attacker',algorithm='HS256',headers={'kid':'test-key'}))
        except HTTPException as exc:ok('reject algorithm substitution',exc.status_code==401)
        else:raise AssertionError('Accepted HS256')
    print(f'{len(checks)} step-5 checks passed, including 8/6-way genuine concurrent DB transactions')
    for name in checks:print('PASS '+name)


if __name__=='__main__':main()
