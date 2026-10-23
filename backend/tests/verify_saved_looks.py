"""Real PostgreSQL / HTTP acceptance in a new isolated DB; no external services."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def local_environment():
    # Parse only local DB settings; never execute shell or expose secret values.
    for line in (ROOT / '.env').read_text().splitlines():
        if '=' not in line or line.lstrip().startswith('#'):
            continue
        key, value = line.split('=', 1)
        if key in ('POSTGRES_DB', 'POSTGRES_USER', 'POSTGRES_PASSWORD', 'POSTGRES_PORT'):
            os.environ[key] = value.strip().strip('"').strip("'")
    os.environ.update(DB_HOST='127.0.0.1', DB_PORT=os.environ.get('POSTGRES_PORT', '55432'),
                      RETENTION_DIRECTORY=tempfile.mkdtemp(prefix='kinu-looks-retention-'), TRY_ON_ENABLED='false')
    from sqlalchemy import create_engine, text
    from app.database import database_url
    url = database_url()
    name = 'kinu_' + datetime.now().strftime('%Y%m%d_%H%M%S') + '_looks_check'
    with create_engine(url.set(database='postgres'), isolation_level='AUTOCOMMIT').connect() as conn:
        conn.execute(text('CREATE DATABASE ' + name))
    os.environ['POSTGRES_DB'] = name
    return name


def main():
    database = local_environment() if '--local' in sys.argv else os.environ['POSTGRES_DB']
    assert database.endswith('_looks_check')
    os.environ.setdefault('RETENTION_DIRECTORY', tempfile.mkdtemp(prefix='kinu-looks-retention-'))
    from alembic import command
    from alembic.config import Config
    from fastapi import HTTPException
    from fastapi.testclient import TestClient
    from sqlalchemy import text
    from app.database import get_engine
    from app.main import JAPAN, create_app
    from app.seed_database import import_seeds, load_seeds
    engine = get_engine()
    with engine.connect() as conn:
        assert conn.execute(text('SELECT current_database()')).scalar_one() == database
        assert not conn.execute(text("SELECT to_regclass('saved_looks')")).scalar(), 'Fresh database required'
    command.upgrade(Config(str(ROOT / 'alembic.ini')), 'head')
    seeds = load_seeds(ROOT / 'data/seeds')
    import_seeds(engine, seeds, datetime.now(JAPAN).date())
    clock = [datetime.now(JAPAN)]
    def identity(token):
        if token not in ('look-owner', 'look-other', 'look-unverified'):
            raise HTTPException(401, 'Synthetic test identity only')
        return {'sub': token, 'email_verified': token != 'look-unverified'}
    app = create_app(engine=engine, identity_verifier=identity, clock=lambda: clock[0])
    checks = []
    def ok(label, condition=True):
        assert condition, label
        checks.append(label)
    with TestClient(app) as client:
        def call(method, path, body=None, uid='look-owner', expected=200, key=None, device=client):
            headers = {'Authorization': 'Bearer '+uid} if uid else {}
            if key is not False:
                headers['Idempotency-Key'] = key or secrets.token_hex(12)
            res = device.request(method, path, json=body, headers=headers)
            assert res.status_code == expected, (method, path, res.status_code, res.text[:500])
            return res.json().get('data')
        def body(kimono='kimono-female-01', belt=None, plan='plan-classic'):
            return {'planId': plan, 'participants': [{'id': 'guest_1', 'role': 'FEMALE', 'kimonoId': kimono, 'beltId': belt}]}
        for method, path, payload in [('GET','/api/looks',None),('GET','/api/looks/other',None),
              ('POST','/api/looks',body()),('DELETE','/api/looks/other',None),
              ('POST','/api/plans/compare',{'lookIds':['a','b']})]:
            for uid, code in [(None,401),('look-unverified',403),('invalid',401)]:
                call(method,path,payload,uid,code)
                ok('permission '+method+' '+path+' '+str(uid))
        call('POST','/api/looks',body(),expected=422,key=False);ok('idempotency key required')
        for payload in [{**body(),'price':1}, {**body(),'imageUrl':'https://invalid/private'},
                        {**body(),'participants':[]}, body(''), body('missing'),body('kimono-male-01'),
                        body(belt='missing'),body(plan='missing'),body(plan='plan-couple')]:
            code = 404 if payload.get('planId') == 'never' else 422
            call('POST','/api/looks',payload,expected=code);ok('strict invalid selection rejected')
        male = {'planId':'plan-classic','participants':[{'id':'m','role':'MALE','kimonoId':'kimono-male-01','beltId':'belt-red'}]}
        call('POST','/api/looks',male,expected=422);ok('male belt rejected')
        key=secrets.token_hex(12)
        a=call('POST','/api/looks',body(),key=key)
        ok('server-calculated TWD price',a['price']==12000 and a['currency']=='TWD')
        ok('idempotent retry',call('POST','/api/looks',body(),key=key)['id']==a['id'])
        call('POST','/api/looks',body(belt='belt-red'),key=key,expected=409);ok('changed request conflict')
        duplicate=deepcopy(body());duplicate['participants'][0]['id']='different-id'
        ok('dedup ignores browser person ids',call('POST','/api/looks',duplicate)['id']==a['id'])
        b=call('POST','/api/looks',body('kimono-female-02','belt-red'))
        ok('belt calculated',b['price']==12300)
        c=call('POST','/api/looks',body('kimono-female-03',plan='plan-outdoor'))
        ok('included photography not charged twice',c['price']==15000 and any('內含攝影' in x for x in c['details']))
        couple={'planId':'plan-couple','participants':[body()['participants'][0],{'id':'m','role':'MALE','kimonoId':'kimono-male-01'}]}
        d=call('POST','/api/looks',couple);ok('couple two people once',d['price']==22000)
        trio=deepcopy(couple);trio['participants'].append({'id':'extra','role':'FEMALE','kimonoId':'kimono-female-03'})
        ok('extra guest charged',call('POST','/api/looks',trio)['price']==29000)
        # A fresh HTTP client has no cookies, browser storage or in-memory collection.
        with TestClient(app) as device_b:
            restored=call('GET','/api/looks',device=device_b)
            ok('second device restores from PostgreSQL',{x['id'] for x in restored}>={a['id'],b['id'],c['id']})
            ok('other member isolated',call('GET','/api/looks',uid='look-other',device=device_b)==[])
            call('GET','/api/looks/'+a['id'],uid='look-other',expected=404,device=device_b)
            call('DELETE','/api/looks/'+a['id'],uid='look-other',expected=404,device=device_b);ok('no cross-member read/delete')
            compared=call('POST','/api/plans/compare',{'lookIds':[a['id'],b['id']]},device=device_b)
            ok('real ordered comparison',[(i['id'],i['price']) for i in compared['items']]==[(a['id'],12000),(b['id'],12300)])
            ok('three looks supported',len(call('POST','/api/plans/compare',{'lookIds':[a['id'],b['id'],c['id']]})['items'])==3)
            for ids in [[],[a['id']],[a['id']]*2,[a['id'],b['id'],c['id'],d['id']]]:
                call('POST','/api/plans/compare',{'lookIds':ids},expected=422);ok('compare count/duplicates validated')
            other=call('POST','/api/looks',body(),uid='look-other')
            call('POST','/api/plans/compare',{'lookIds':[a['id'],other['id']]},expected=404);ok('compare rejects other-owner item')
            with engine.begin() as conn:conn.execute(text("UPDATE plans SET price_twd=12500 WHERE id='plan-classic'"))
            changed=call('GET','/api/looks/'+a['id'])
            ok('live price and saved price distinguished',changed['price']==12500 and changed['savedPrice']==12000 and changed['priceChanged'])
            with engine.begin() as conn:conn.execute(text("UPDATE plans SET price_twd=12000 WHERE id='plan-classic'"))
            with engine.begin() as conn:conn.execute(text("UPDATE kimonos SET is_active=false WHERE id='kimono-female-01'"))
            unavailable=call('GET','/api/looks/'+a['id'])
            ok('inactive item preserved but unbookable',not unavailable['available'] and unavailable['price'] is None and unavailable['participants'][0]['kimonoId']=='kimono-female-01')
            with engine.begin() as conn:conn.execute(text("UPDATE kimonos SET is_active=true WHERE id='kimono-female-01'"))
            call('DELETE','/api/looks/'+a['id'])
            ok('delete synchronized to second device',a['id'] not in [x['id'] for x in call('GET','/api/looks',device=device_b)])
            call('DELETE','/api/looks/'+a['id']);ok('delete idempotent')
            call('POST','/api/looks',body(),key=key,expected=404);ok('stale save retry cannot resurrect deleted look')
            call('POST','/api/plans/compare',{'lookIds':[a['id'],b['id']]},expected=404);ok('deleted item not compared')
            ok('intentional re-add allowed',call('POST','/api/looks',body())['id']!=a['id'])
        concurrent_body=body('kimono-female-01','belt-red')
        def concurrent(_):
            return call('POST','/api/looks',concurrent_body)['id']
        with ThreadPoolExecutor(max_workers=6) as pool:ids=list(pool.map(concurrent,range(6)))
        ok('six concurrent saves create one look',len(set(ids))==1)
        # Synthetic generated image references; no provider calls or private photos.
        sid,pid,jid=[secrets.token_hex(16) for _ in range(3)]
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO ai_try_on.sessions VALUES(:sid,'look-owner','plan-classic','guest_1','FEMALE','test',:now)"),{'sid':sid,'now':clock[0]})
            conn.execute(text("INSERT INTO ai_try_on.photos(id,session_id,owner_uid,status,declared_size,created_at,upload_expires_at,updated_at) VALUES(:pid,:sid,'look-owner','READY',100,:now,:now,:now)"),{'pid':pid,'sid':sid,'now':clock[0]})
            conn.execute(text("""INSERT INTO ai_try_on.jobs(id,owner_uid,session_id,photo_id,kimono_id,request_key,request_hash,status,created_at,expires_at)
              VALUES(:jid,'look-owner',:sid,:pid,'kimono-female-02','fake-job','fake','SUCCEEDED',:now,:expiry)"""),{'jid':jid,'sid':sid,'pid':pid,'now':clock[0],'expiry':clock[0]+timedelta(days=7)})
        image_body=body('kimono-female-02');image_body['participants'][0].update(generationId=jid,photoId=pid)
        call('POST','/api/looks',image_body,uid='look-other',expected=404);ok('other member generation rejected')
        wrong=deepcopy(image_body);wrong['participants'][0]['kimonoId']='kimono-female-01'
        call('POST','/api/looks',wrong,expected=422);ok('mismatched generated outfit rejected')
        # Fresh per-request signed URLs work from another device; no copied image is saved.
        os.environ.update(TRY_ON_ENABLED='true',GOOGLE_CLOUD_PROJECT='synthetic-no-provider',
            GOOGLE_CLOUD_LOCATION='us-central1',TRY_ON_MEDIA_SECRET=secrets.token_hex(32),
            TRY_ON_PUBLIC_BASE_URL='http://testserver',TRY_ON_ASSET_DIRECTORY=str(ROOT/'data/try-on-assets'),
            TRY_ON_DIRECTORY=tempfile.mkdtemp(prefix='kinu-looks-media-'))
        from app.try_on_storage import stored_path
        import base64
        image_bytes=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aT1kAAAAASUVORK5CYII=')
        stored_path(jid,'result').write_bytes(image_bytes)
        media_app=create_app(engine=engine,identity_verifier=identity,clock=lambda:clock[0])
        with TestClient(media_app) as media_device:
            image_look=call('POST','/api/looks',image_body,device=media_device)
            generated=next(i for i in image_look['images'] if i['kind']=='GENERATED')
            from urllib.parse import urlsplit
            link=urlsplit(generated['url']);path=link.path+'?'+link.query
            ok('another device reads live signed generated image',media_device.get(path).content==image_bytes)
            clock[0]+=timedelta(minutes=6)
            ok('old image URL expires',media_device.get(path).status_code==403)
            refreshed=call('GET','/api/looks/'+image_look['id'],device=media_device)
            ok('collection read refreshes expiring image URL',next(i['url'] for i in refreshed['images'] if i['kind']=='GENERATED')!=generated['url'])
        os.environ['TRY_ON_ENABLED']='false'
        ok('original photo not persisted',all('photoId' not in p for p in image_look['participants']))
        clock[0]+=timedelta(days=8)
        expired=call('GET','/api/looks/'+image_look['id'])
        ok('expired generation does not delete collection',expired['available'] and expired['generations'][0]['status']=='EXPIRED')
        with engine.begin() as conn:conn.execute(text("UPDATE ai_try_on.jobs SET status='DELETED' WHERE id=:id"),{'id':jid})
        ok('deleted image preserves selection',call('GET','/api/looks/'+image_look['id'])['participants'][0]['kimonoId']=='kimono-female-02')
        call('DELETE','/api/looks/'+image_look['id'])
        with engine.connect() as conn:
            ok('deleting collection leaves photo/job intact',conn.execute(text('SELECT count(*) FROM ai_try_on.photos WHERE id=:id'),{'id':pid}).scalar()==1 and conn.execute(text('SELECT count(*) FROM ai_try_on.jobs WHERE id=:id'),{'id':jid}).scalar()==1)
            ok('collections never reserve inventory or transact',all(conn.execute(text('SELECT count(*) FROM '+name)).scalar()==0 for name in ('resource_holds','hold_items','payment_orders','bookings')))
        # Erasure path includes collections, including tombstones and idempotency records.
        from app.accounts import purge
        with patch('app.try_on_storage.erase_member'):
            with engine.begin() as conn:purge(conn,'look-other',clock[0])
        with engine.connect() as conn:
            ok('account purge erases collection and replay records',conn.execute(text("SELECT count(*) FROM saved_looks WHERE owner_uid='look-other'")).scalar()==0 and conn.execute(text("SELECT count(*) FROM saved_look_requests WHERE owner_uid='look-other'")).scalar()==0)
    record={'database':database,'checksPassed':len(checks),'checks':checks,'externalServicesCalled':False}
    output=ROOT/'docs/saved-looks-acceptance-2026-10-22.json'
    output.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'database':database,'checksPassed':len(checks),'evidence':str(output)},ensure_ascii=False))

if __name__=='__main__':main()
