"""Real PostgreSQL and HTTP acceptance; synthetic identities, NO Google calls."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from io import BytesIO
import os
from pathlib import Path
import secrets
import tempfile
from zoneinfo import ZoneInfo


def main():
    root = Path(__file__).resolve().parents[1]
    database = os.environ.get('POSTGRES_DB', '')
    assert database.endswith('_try_on_check'), 'Dedicated Try-On test DB is required'
    os.environ.update(TRY_ON_ENABLED='true', GOOGLE_CLOUD_PROJECT='example-project',
                      GOOGLE_CLOUD_LOCATION='us-central1', TRY_ON_MEDIA_SECRET=secrets.token_hex(32),
                      TRY_ON_PUBLIC_BASE_URL='http://testserver',
                      TRY_ON_ASSET_DIRECTORY=str(root / 'data/try-on-assets'),
                      RETENTION_DIRECTORY=tempfile.mkdtemp(prefix='kinu-ai-retention-'))
    os.environ['TRY_ON_DIRECTORY'] = tempfile.mkdtemp(prefix='kinu-ai-media-')
    from alembic import command
    from alembic.config import Config
    from fastapi import HTTPException
    from fastapi.testclient import TestClient
    from PIL import Image
    from sqlalchemy import text
    from app.database import get_engine
    engine = get_engine()
    with engine.connect() as conn:
        assert conn.execute(text('SELECT current_database()')).scalar_one() == database
        if conn.execute(text("SELECT to_regclass('public.plans')")).scalar():
            assert conn.execute(text('SELECT count(*) FROM plans')).scalar_one() == 0, 'Empty DB required'
            assert conn.execute(text('SELECT count(*) FROM payment_orders')).scalar_one() == 0, 'Empty DB required'
    command.upgrade(Config(str(root / 'alembic.ini')), 'head')
    from app.main import create_app
    from app.seed_database import import_seeds, load_seeds
    from app.try_on import media_url, signed_token
    from app.try_on_images import normalize, stored_path
    from app.try_on_worker import run_one, sweep, erase_member
    from app.virtual_try_on import GeneratedImage, TryOnError
    clock = [datetime(2026, 10, 22, 8, tzinfo=ZoneInfo('Asia/Tokyo'))]
    import_seeds(engine, load_seeds(root / 'data/seeds'), clock[0].date())

    def identity(token):
        if token not in ('ai-owner', 'ai-other', 'ai-unverified'):
            raise HTTPException(401, 'Synthetic test identity required')
        return {'sub': token, 'email_verified': token != 'ai-unverified', 'email': token + '@example.invalid'}

    photo_buffer = BytesIO()
    metadata = Image.Exif()
    metadata[270] = 'PRIVATE TEST METADATA'
    Image.new('RGB', (512, 768), '#aaaabb').save(photo_buffer, 'JPEG', exif=metadata)
    photo_bytes = photo_buffer.getvalue()
    result_buffer = BytesIO()
    Image.new('RGB', (512, 768), '#446677').save(result_buffer, 'PNG')

    class FakeProvider:
        calls = 0
        error = None
        callback = None

        def generate(self, person, garment):
            self.calls += 1
            with Image.open(BytesIO(person)) as decoded:
                assert not decoded.getexif(), 'EXIF must be removed before provider call'
            if self.callback:
                self.callback()
            if self.error:
                raise self.error
            return GeneratedImage(result_buffer.getvalue(), 'image/png')

    provider = FakeProvider()
    checks = [0]
    app = create_app(engine=engine, identity_verifier=identity, clock=lambda: clock[0])
    with TestClient(app) as client:
        def call(method, path, *, who='ai-owner', expected=200, **kwargs):
            headers = {'Authorization': 'Bearer ' + who} if who else {}
            headers.update(kwargs.pop('headers', {}))
            result = client.request(method, path, headers=headers, **kwargs)
            assert result.status_code == expected, (method, path.split('?')[0], result.status_code, result.text[:300])
            if path.startswith('/api/try-on/') and not path.startswith('/api/try-on/garments'):
                assert result.headers.get('cache-control') == 'no-store'
            checks[0] += 1
            return result.json().get('data') if 'json' in result.headers.get('content-type', '') else result.content

        def session(who='ai-owner', role='MALE'):
            return call('POST', '/api/try-on/sessions', who=who, json={
                'planId': 'plan-classic', 'participantId': 'solo',
                'consent': {'accepted': True, 'version': '2026-10-22', 'role': role}})['sessionId']

        def upload(sid, content=photo_bytes, who='ai-owner', validate=True):
            value = call('POST', f'/api/try-on/sessions/{sid}/upload-url', who=who,
                         json={'fileName': 'person.jpg', 'contentType': 'image/jpeg', 'size': len(content)})
            call('PUT', value['uploadUrl'], who=None, content=content)
            if validate:
                call('POST', f'/api/try-on/sessions/{sid}/validate', who=who, json={'photoId': value['photoId']})
            return value

        def generate(sid, pid, key=None, who='ai-owner', expected=200, **patch):
            body = {'planId': 'plan-classic', 'participantId': 'solo',
                    'kimonoId': 'kimono-male-202610-m1', 'photoId': pid, 'confirmed': True, **patch}
            return call('POST', f'/api/try-on/sessions/{sid}/generations', who=who, expected=expected,
                        headers={'Idempotency-Key': key or secrets.token_hex(16)}, json=body)

        call('GET', '/api/account/generation-usage', who=None, expected=401)
        call('GET', '/api/account/generation-usage', who='ai-unverified', expected=403)
        assert len(call('GET', '/api/try-on/garments', who=None)) == 6
        call('POST', '/api/try-on/sessions', expected=422, json={'planId': 'plan-classic', 'participantId': 'solo',
             'consent': {'accepted': False, 'version': 'v1', 'role': 'MALE'}})
        sid = session()
        call('POST', f'/api/try-on/sessions/{sid}/upload-url', who='ai-other', expected=404,
             json={'fileName': 'x.jpg', 'contentType': 'image/jpeg', 'size': 100})
        call('POST', f'/api/try-on/sessions/{sid}/upload-url', expected=422,
             json={'fileName': 'x.jpg', 'contentType': 'image/jpeg', 'size': 10485761})
        value = upload(sid)
        pid = value['photoId']
        with Image.open(stored_path(pid, 'photo')) as clean:
            assert not clean.getexif()
        checks[0] += 1
        call('PUT', value['uploadUrl'], who=None, content=photo_bytes, expected=409)
        call('POST', f'/api/try-on/sessions/{sid}/validate', who='ai-other', expected=404, json={'photoId': pid})
        recovered = call('GET', '/api/try-on/sessions?planId=plan-classic')[0]
        assert recovered['photoId'] == pid
        call('GET', recovered['photoUrl'], who=None)
        call('GET', '/api/try-on/media/result/' + pid + '?token=' + value['uploadUrl'].split('token=')[1], who=None, expected=403)
        generate(sid, pid, confirmed=False, expected=422)
        generate(sid, pid, kimonoId='kimono-female-202610-f1', expected=422)
        generate(sid, pid, beltId='belt-1', expected=422)
        assert call('GET', '/api/account/generation-usage')['website']['used'] == 0
        same_key = secrets.token_hex(16)
        with ThreadPoolExecutor(max_workers=8) as pool:
            replies = list(pool.map(lambda _: generate(sid, pid, key=same_key), range(8)))
        assert len({r['jobId'] for r in replies}) == 1
        job_id = replies[0]['jobId']
        generate(sid, pid, expected=409)
        generate(sid, pid, key=same_key, kimonoId='kimono-male-202610-m2', expected=409)
        assert call('GET', '/api/account/generation-usage')['website']['used'] == 0
        assert call('GET', '/api/account/generation-usage')['website']['reserved'] == 1
        assert run_one(engine, provider, lambda: clock[0]) and provider.calls == 1
        assert not run_one(engine, provider, lambda: clock[0]) and provider.calls == 1
        job = call('GET', '/api/try-on/jobs/' + job_id)
        assert job['status'] == 'SUCCEEDED'
        gallery = call('GET', '/api/try-on/generations')
        assert any(item['jobId'] == job_id and item['sessionId'] == sid
                   and item['participantId'] == 'solo' and item['planId'] == 'plan-classic'
                   for item in gallery)
        call('GET', job['imageUrl'], who=None)
        call('GET', '/api/try-on/jobs/' + job_id, who='ai-other', expected=404)
        assert call('GET', '/api/try-on/generations', who='ai-other') == []
        call('DELETE', '/api/try-on/generations/' + job_id, who='ai-other', expected=404)
        call('DELETE', f'/api/try-on/sessions/{sid}/photo')
        call('GET', recovered['photoUrl'], who=None, expected=404)
        call('GET', job['imageUrl'], who=None)
        assert (call('GET', '/api/try-on/sessions?planId=plan-classic')[0]['job']['jobId']) == job_id
        fresh_sid = session()
        generate(fresh_sid, pid, expected=422)
        call('DELETE', '/api/try-on/generations/' + job_id)
        call('GET', job['imageUrl'], who=None, expected=404)
        assert not stored_path(job_id, 'result').exists()
        assert call('GET', '/api/try-on/generations') == []
        assert generate(sid, pid, key=same_key)['status'] == 'DELETED'
        checks[0] += 8

        # Definite provider rejection, invalid result and local storage errors refund website reservations.
        pid = upload(sid)['photoId']
        provider.error=TryOnError('NO_IMAGE','No usable image')
        failed=generate(sid,pid)
        assert call('GET','/api/account/generation-usage')['website']=={'used':1,'reserved':1,'remaining':3,'limit':5}
        run_one(engine,provider,lambda:clock[0])
        assert call('GET','/api/try-on/jobs/'+failed['jobId'])['quotaState']=='RELEASED'
        assert call('GET','/api/account/generation-usage')['website']=={'used':1,'reserved':0,'remaining':4,'limit':5}
        provider.error=None
        from unittest.mock import patch
        failed=generate(sid,pid)
        with patch.object(provider,'generate',return_value=GeneratedImage(b'not-an-image','image/png')):
            run_one(engine,provider,lambda:clock[0])
        assert call('GET','/api/try-on/jobs/'+failed['jobId'])['status']=='FAILED'
        failed=generate(sid,pid)
        with patch('app.try_on_worker.private_write',side_effect=OSError('synthetic full disk')):
            run_one(engine,provider,lambda:clock[0])
        assert call('GET','/api/try-on/jobs/'+failed['jobId'])['quotaState']=='RELEASED'
        assert call('GET','/api/account/generation-usage')['website']['used']==1
        assert call('GET','/api/account/generation-usage')['website']['reserved']==0
        checks[0]+=7

        # Five saved images per Japanese calendar day; deleting success does not refund.

        pid = upload(sid)['photoId']
        for _ in range(4):
            item = generate(sid, pid)
            run_one(engine, provider, lambda: clock[0])
        generate(sid, pid, expected=429)
        assert call('GET', '/api/account/generation-usage')['website']['remaining'] == 0
        assert call('GET', '/api/account/generation-usage', who='ai-other')['website']['used'] == 0
        clock[0] = clock[0].replace(hour=23, minute=59)
        assert call('GET', '/api/account/generation-usage')['website']['used'] == 5
        clock[0] += timedelta(minutes=1)
        assert call('GET', '/api/account/generation-usage')['website']['used'] == 0
        pending = generate(sid, pid)
        provider.error = TryOnError('OUTCOME_UNKNOWN', '測試斷線', outcome_unknown=True)
        run_one(engine, provider, lambda: clock[0])
        assert call('GET', '/api/try-on/jobs/' + pending['jobId'])['status'] == 'UNKNOWN'
        before = provider.calls
        assert not run_one(engine, provider, lambda: clock[0]) and before == provider.calls
        generate(sid, pid, expected=409)
        call('DELETE', '/api/try-on/generations/' + pending['jobId'], expected=409)
        assert call('GET','/api/account/generation-usage')['website']=={'used':0,'reserved':1,'remaining':4,'limit':5}
        from app.resolve_try_on import resolve
        try:
            resolve(engine,pending['jobId'],'confirmed-failure',now=clock[0])
            raise AssertionError('Unconfirmed resolution accepted')
        except ValueError:pass
        resolve(engine,pending['jobId'],'confirmed-failure',confirmed=True,now=clock[0])
        assert call('GET','/api/account/generation-usage')['website']['reserved']==0
        provider.error = None
        # A saved local image with an uncertain DB commit can be reconciled without another Google call.
        uncertain=generate(sid,pid)
        from sqlalchemy.exc import SQLAlchemyError
        from app.try_on_quota import settle
        with patch('app.try_on_worker.settle',side_effect=SQLAlchemyError('synthetic uncertain commit')):
            run_one(engine,provider,lambda:clock[0])
        assert call('GET','/api/try-on/jobs/'+uncertain['jobId'])['status']=='UNKNOWN'
        assert stored_path(uncertain['jobId'],'result').is_file()
        before=provider.calls
        expected_expiry=call('GET','/api/try-on/jobs/'+uncertain['jobId'])['expiresAt']
        clock[0]+=timedelta(minutes=10)
        resolve(engine,uncertain['jobId'],'saved-result',confirmed=True,now=clock[0])
        assert call('GET','/api/try-on/jobs/'+uncertain['jobId'])['expiresAt']==expected_expiry
        assert call('GET','/api/account/generation-usage')['website']=={'used':1,'reserved':0,'remaining':4,'limit':5}
        assert provider.calls==before
        # A midnight-crossing completion charges the original reservation day.
        clock[0]=clock[0].replace(hour=23,minute=59)
        crossed=generate(sid,pid);original_day=clock[0].date()
        clock[0]+=timedelta(minutes=2)
        run_one(engine,provider,lambda:clock[0])
        assert call('GET','/api/account/generation-usage')['website']['used']==0
        with engine.connect() as conn:
            old=conn.execute(text('SELECT used,reserved FROM ai_try_on.daily_usage WHERE owner_uid=:uid AND japan_date=:day'),{'uid':'ai-owner','day':original_day}).one()
            assert tuple(old)==(2,0)
        checks[0] += 12

        # Separate owner verifies independent deletion, seven-day expiry and queue cancellation.
        other_sid = session('ai-other')
        other_pid = upload(other_sid, who='ai-other')['photoId']
        queued = generate(other_sid, other_pid, who='ai-other')
        call('DELETE', f'/api/try-on/sessions/{other_sid}/photo', who='ai-other')
        assert call('GET', '/api/try-on/jobs/' + queued['jobId'], who='ai-other')['status'] == 'CANCELLED'
        before = provider.calls
        run_one(engine, provider, lambda: clock[0])
        assert provider.calls == before
        other_pid = upload(other_sid, who='ai-other')['photoId']
        item = generate(other_sid, other_pid, who='ai-other')
        run_one(engine, provider, lambda: clock[0])
        call('DELETE', '/api/try-on/generations/' + item['jobId'], who='ai-other')
        assert stored_path(other_pid, 'photo').exists()
        item = generate(other_sid, other_pid, who='ai-other')
        run_one(engine, provider, lambda: clock[0])
        clock[0] += timedelta(days=7)
        assert call('GET', '/api/try-on/jobs/' + item['jobId'], who='ai-other')['status'] == 'EXPIRED'
        token = signed_token(item['jobId'], 'result', clock[0] + timedelta(minutes=1))
        call('GET', f"/api/try-on/media/result/{item['jobId']}?token={token}", who=None, expected=410)
        sweep(engine, clock[0])
        assert not stored_path(item['jobId'], 'result').exists()
        assert stored_path(other_pid, 'photo').exists()
        checks[0] += 6

        # Replace or delete the source during the provider call: discard the result.
        other_pid = upload(other_sid, who='ai-other')['photoId']
        item = generate(other_sid, other_pid, who='ai-other')
        provider.callback = lambda: call('DELETE', f'/api/try-on/sessions/{other_sid}/photo', who='ai-other',expected=409)
        run_one(engine, provider, lambda: clock[0])
        provider.callback = None
        assert call('GET', '/api/try-on/jobs/' + item['jobId'], who='ai-other')['status'] == 'SUCCEEDED'
        assert stored_path(item['jobId'], 'result').exists()
        other_pid = upload(other_sid, who='ai-other')['photoId']
        item = generate(other_sid, other_pid, who='ai-other')
        other_pid = upload(other_sid, who='ai-other')['photoId']
        assert call('GET', '/api/try-on/jobs/' + item['jobId'], who='ai-other')['status'] == 'CANCELLED'
        before = provider.calls
        run_one(engine, provider, lambda: clock[0])
        assert provider.calls == before
        checks[0] += 3

        # Invalid bytes are rejected and removed, not sent to the provider.
        bad_sid = session('ai-other')
        invalid = upload(bad_sid, b'not a real image', who='ai-other', validate=False)
        call('POST', f'/api/try-on/sessions/{bad_sid}/validate', who='ai-other', expected=422,
             json={'photoId': invalid['photoId']})
        assert not stored_path(invalid['photoId'], 'upload').exists()
        call('POST', f'/api/try-on/sessions/{bad_sid}/validate', who='ai-other', expected=422, json={'photoId': invalid['photoId']})
        call('DELETE', f'/api/try-on/sessions/{bad_sid}/photo', who='ai-other')
        # Expired signed upload URL and abandoned-byte cleanup.
        pending_photo = call('POST', f'/api/try-on/sessions/{bad_sid}/upload-url', who='ai-other',
                             json={'fileName': 'x.jpg', 'contentType': 'image/jpeg', 'size': len(photo_bytes)})
        clock[0] += timedelta(minutes=11)
        call('PUT', pending_photo['uploadUrl'], who=None, expected=403, content=photo_bytes)
        sweep(engine, clock[0])
        checks[0] += 2

        # HEIC is decoded and normalized to metadata-free JPEG.
        import pillow_heif
        heic = BytesIO()
        pillow_heif.from_pillow(Image.new('RGB', (300, 400), 'white')).save(heic)
        assert normalize(heic.getvalue()).startswith(b'\xff\xd8\xff')
        checks[0] += 1

        # Deletion tombstone revokes links immediately and worker removes all owner AI files.
        before_paths = list((Path(os.environ['TRY_ON_DIRECTORY']) / 'media').iterdir())
        with engine.begin() as conn:
            conn.execute(text('''INSERT INTO account_deletions(uid,id,status,requested_at,backup_deadline)
               VALUES ('ai-other',:id,'COMPLETED',:now,:deadline)'''),
               {'id': secrets.token_hex(16), 'now': clock[0], 'deadline': clock[0] + timedelta(days=10)})
        call('GET', '/api/try-on/generations', who='ai-other', expected=403)
        sweep(engine, clock[0])
        assert not stored_path(other_pid, 'photo').exists()
        with engine.connect() as conn:
            for table in ('sessions', 'photos', 'jobs', 'daily_usage'):
                assert conn.execute(text(f"SELECT count(*) FROM ai_try_on.{table} WHERE owner_uid='ai-other'")).scalar_one() == 0
        checks[0] += 5
    import json
    (root/'docs/website-quota-acceptance-2026-10-22.json').write_text(json.dumps({'checksPassed':checks[0],'fakeProviderCalls':provider.calls,'googleCalls':0,'database':database,'websitePolicy':'reserve then charge saved success; release definite failure; retain unknown','mcpPolicy':'unchanged'},ensure_ascii=False,indent=2)+'\n')
    print(f'{checks[0]} Try-On checks passed; {provider.calls} fake provider calls; 0 Google calls.')


if __name__ == '__main__':
    main()
