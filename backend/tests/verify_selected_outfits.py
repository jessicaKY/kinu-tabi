"""Capture all 12 preset references at the provider boundary. Google calls: zero."""
from datetime import datetime, timedelta, timezone
from io import BytesIO
import hashlib
import json
import os
from pathlib import Path
import secrets
import tempfile


def main():
    assert os.environ['POSTGRES_DB'].endswith('_selected_outfit_check')
    os.environ.update(TRY_ON_ENABLED='true', GOOGLE_CLOUD_PROJECT='example-project',
        GOOGLE_CLOUD_LOCATION='us-central1', TRY_ON_MEDIA_SECRET=secrets.token_hex(32),
        TRY_ON_PUBLIC_BASE_URL='http://testserver', TRY_ON_DIRECTORY=tempfile.mkdtemp(),
        TRY_ON_ASSET_DIRECTORY='/app/data/try-on-assets', RETENTION_DIRECTORY=tempfile.mkdtemp())
    from fastapi.testclient import TestClient
    from PIL import Image
    from sqlalchemy import text
    from app.database import get_engine
    from app.seed_database import import_seeds, load_seeds
    from app.import_outfit_catalog import import_catalog
    from app.import_belt_previews import import_previews
    from app.main import create_app
    from app.try_on_images import asset_path, normalize
    from app.try_on_worker import run_one
    from app.virtual_try_on import GeneratedImage
    engine = get_engine()
    clock = [datetime(2026, 10, 23, 0, tzinfo=timezone.utc)]
    import_seeds(engine, load_seeds(Path('/app/data/seeds')), clock[0].date())
    read = lambda name: json.loads((Path('/catalog') / name).read_text())
    import_catalog(engine, read('outfit-preview-manifest.json'), read('outfit-inventory-2026-10-22.json'), actor='isolated-outfit-reference')
    combinations = read('female-belt-combinations-v1.json')
    import_previews(engine, combinations, read('female-belt-inventory-v1.json'), actor='isolated-outfit-reference')
    source = BytesIO(); Image.new('RGB', (512, 768), '#aaaabb').save(source, 'PNG')
    output = BytesIO(); Image.new('RGB', (512, 768), '#446677').save(output, 'PNG')
    captured = []

    class CaptureProvider:
        def generate(self, person, garment):
            assert person == normalize(source.getvalue())
            captured.append(hashlib.sha256(garment).hexdigest())
            return GeneratedImage(output.getvalue(), 'image/png')

    app = create_app(engine=engine, clock=lambda: clock[0], identity_verifier=lambda token:
        {'sub':token, 'email_verified':True, 'email':token+'@example.invalid'})
    checks = []
    with TestClient(app) as client:
        def call(method, path, body=None, expected=200, key=None):
            result = client.request(method, path, json=body, headers={'Authorization':'Bearer outfit-owner',
                'Idempotency-Key':key or secrets.token_hex(16)})
            assert result.status_code == expected, (path, result.status_code, result.text[:250])
            return result.json().get('data')
        session = call('POST','/api/try-on/sessions', {'planId':'plan-classic','participantId':'female_1',
            'consent':{'accepted':True,'version':'test','role':'FEMALE'}})['sessionId']
        upload = call('POST',f'/api/try-on/sessions/{session}/upload-url',
            {'fileName':'synthetic.png','contentType':'image/png','size':len(source.getvalue())})
        assert client.put(upload['uploadUrl'],content=source.getvalue()).status_code == 200
        call('POST',f'/api/try-on/sessions/{session}/validate',{'photoId':upload['photoId']})
        provider = CaptureProvider()
        for variant in combinations['combinations']:
            clock[0] += timedelta(days=1)
            ref = variant['beltId'] or 'basic'
            raw = asset_path(variant['kimonoId'], ref).read_bytes()
            assert hashlib.sha256(raw).hexdigest() == variant['sha256']
            asset = client.get('/api/try-on/garments/'+variant['kimonoId']+'/image',params={'variant':ref})
            assert asset.status_code == 200 and asset.content == raw
            body = {'planId':'plan-classic','participantId':'female_1','kimonoId':variant['kimonoId'],
                    'beltId':variant['beltId'],'photoId':upload['photoId'],'confirmed':True}
            key = secrets.token_hex(16)
            job = call('POST',f'/api/try-on/sessions/{session}/generations',body,key=key)
            assert job['beltId'] == variant['beltId'] and job['referenceKind'] == 'PRESET_OUTFIT'
            assert call('POST',f'/api/try-on/sessions/{session}/generations',body,key=key)['jobId'] == job['jobId']
            assert run_one(engine,provider,clock=lambda:clock[0])
            assert captured[-1] == hashlib.sha256(normalize(raw)).hexdigest()
            result = call('GET','/api/try-on/jobs/'+job['jobId'])
            assert result['status'] == 'SUCCEEDED' and result['beltId'] == variant['beltId']
            saved = call('POST','/api/looks',{'planId':'plan-classic','participants':[{
                'id':'female_1','role':'FEMALE','kimonoId':variant['kimonoId'],
                'beltId':variant['beltId'],'generationId':job['jobId']}]})
            assert saved['participants'][0].get('beltId') == variant['beltId']
            wrong = next(b['id'] for b in combinations['belts'] if b['id'] != variant['beltId'])
            call('POST','/api/looks',{'planId':'plan-classic','participants':[{
                'id':'female_1','role':'FEMALE','kimonoId':variant['kimonoId'],
                'beltId':wrong,'generationId':job['jobId']}]},expected=422)
            checks.append({'kimonoId':variant['kimonoId'],'beltId':variant['beltId'],
                'referenceSHA256':variant['sha256'],'capturedNormalizedSHA256':captured[-1]})
        clock[0] += timedelta(days=1)
        bad={**body,'beltId':'unknown-belt'}
        call('POST',f'/api/try-on/sessions/{session}/generations',bad,expected=422)
        assert len(captured) == 12
    print(json.dumps({'passed':True,'database':os.environ['POSTGRES_DB'],'googleCalls':0,
        'syntheticProviderCalls':len(captured),'checks':checks},ensure_ascii=False))


if __name__ == '__main__':
    main()
