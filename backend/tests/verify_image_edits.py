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
    assert database.endswith('_image_edits_check'), 'Dedicated Try-On test DB is required'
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
    os.environ.update(IMAGE_EDIT_ENABLED='true', IMAGE_EDIT_ASSET_DIRECTORY='/app/data/try-on-edit-assets')
    import json
    from app.import_outfit_catalog import import_catalog
    from app.import_belt_previews import import_previews
    def read(name): return json.loads((Path('/catalog')/name).read_text())
    import_catalog(engine,read('outfit-preview-manifest.json'),read('outfit-inventory-2026-10-22.json'),actor='edit-fixture')
    import_previews(engine,read('female-belt-combinations-v1.json'),read('female-belt-inventory-v1.json'),actor='edit-fixture')
    app = create_app(engine=engine, identity_verifier=identity, clock=lambda: clock[0])
    checks = []
    class Editor:
        calls = 0
        error = None
        def edit(self, source, reference, kind):
            self.calls += 1
            if self.error: raise self.error
            assert kind in ('BELT','SCENE')
            assert source == result_buffer.getvalue()
            return GeneratedImage(result_buffer.getvalue(), 'image/png')
    editor = Editor()
    with TestClient(app) as client:
        def call(method,path,body=None,who='ai-owner',expected=200,key=None):
            result=client.request(method,path,json=body,headers={'Authorization':'Bearer '+who,'Idempotency-Key':key or secrets.token_hex(16)})
            assert result.status_code==expected,(path,result.status_code,result.text[:300])
            checks.append((method,path,expected))
            return result.json().get('data')
        def source(role='FEMALE', who='ai-owner'):
            sid=call('POST','/api/try-on/sessions',{'planId':'plan-classic','participantId':role,'consent':{'accepted':True,'version':'test','role':role}},who=who)['sessionId']
            photo=call('POST',f'/api/try-on/sessions/{sid}/upload-url',{'fileName':'fixture.jpg','contentType':'image/jpeg','size':len(photo_bytes)},who=who)
            assert client.put(photo['uploadUrl'],content=photo_bytes).status_code==200
            call('POST',f'/api/try-on/sessions/{sid}/validate',{'photoId':photo['photoId']},who=who)
            job=call('POST',f'/api/try-on/sessions/{sid}/generations',{'planId':'plan-classic','participantId':role,'kimonoId':'kimono-female-202610-f1' if role=='FEMALE' else 'kimono-male-202610-m1','photoId':photo['photoId'],'confirmed':True},who=who)
            run_one(engine,provider,lambda:clock[0])
            return job['jobId']
        parent=source()
        url=f'/api/try-on/jobs/{parent}/belt-generations'
        body={'beltId':'belt-olive-202610-f1','confirmed':True}
        call('POST',url,body,who='ai-other',expected=404)
        call('POST',url,{**body,'confirmed':False},expected=422)
        call('POST',url,{'beltId':None,'confirmed':True},expected=422)
        os.environ['IMAGE_EDIT_ENABLED']='false'
        call('POST',url,body,expected=503)
        os.environ['IMAGE_EDIT_ENABLED']='true'
        key=secrets.token_hex(16)
        belt=call('POST',url,body,key=key)
        assert call('POST',url,body,key=key)['jobId']==belt['jobId']
        call('POST',url,{**body,'beltId':'belt-mauve-202610-f3'},key=key,expected=409)
        call('POST',url,body,expected=409)
        run_one(engine,provider,lambda:clock[0],editor=editor)
        result=call('GET','/api/try-on/jobs/'+belt['jobId'])
        assert result['status']=='SUCCEEDED' and result['kind']=='BELT' and result['beltId']==body['beltId']
        assert result['editReference']['parentJobId']==parent and editor.calls==1
        scene=call('POST','/api/try-on/jobs/'+belt['jobId']+'/scene-generations',{'sceneId':'scene-shrine','confirmed':True})
        run_one(engine,provider,lambda:clock[0],editor=editor)
        scene_result=call('GET','/api/try-on/jobs/'+scene['jobId'])
        assert scene_result['kind']=='SCENE' and scene_result['beltId']==body['beltId']
        assert call('GET','/api/account/generation-usage')['website']['used']==3
        # Definitive provider failure releases reservation, no retry.
        editor.error=TryOnError('PROVIDER_LIMIT','fixture limit')
        failed=call('POST',url,body)
        run_one(engine,provider,lambda:clock[0],editor=editor)
        assert call('GET','/api/try-on/jobs/'+failed['jobId'])['quotaState']=='RELEASED'
        editor.error=None
        # Exercise the real protected editor through Worker/DB, with no network.
        from app.image_edit import ImageEditor
        from app.edit_regions import Region, sha, png
        from app.virtual_try_on import TryOnConfig
        import base64
        from unittest.mock import patch
        config = TryOnConfig('example-project','us-central1','gemini-2.5-flash-image')
        def forbidden(*args): raise AssertionError('No authentication/provider call allowed')
        blocked=call('POST',url,body)
        with patch.dict(os.environ, {'IMAGE_EDIT_REGION_DIRECTORY':''}):
            run_one(engine,provider,lambda:clock[0],editor=ImageEditor(config,token_provider=forbidden,transport=forbidden))
        blocked_result=call('GET','/api/try-on/jobs/'+blocked['jobId'])
        assert blocked_result['status']=='FAILED' and blocked_result['quotaState']=='RELEASED'
        assert not stored_path(blocked['jobId'],'result').exists()
        assert stored_path(parent,'result').read_bytes()==result_buffer.getvalue()
        provider_calls=[]
        def reviewed(source, reference, kind):
            editable=Image.new('L',(512,768),0);editable.paste(255,(150,300,350,410))
            protected=Image.new('L',(512,768),0);protected.paste(255,(0,0,512,250))
            return Region(sha(source),sha(reference),kind,png(editable),png(protected),True,
                          'gold obi, white flowers, red cord',(175,145,45))
        def wrong_ratio(*args):
            provider_calls.append(1)
            return {'candidates':[{'content':{'parts':[{'inlineData':{'mimeType':'image/png',
                'data':base64.b64encode(png(Image.new('RGB',(768,512),'gold'))).decode()}}]}}]}
        rejected=call('POST',url,body)
        protected_editor=ImageEditor(config,token_provider=lambda:'synthetic',transport=wrong_ratio,region_provider=reviewed)
        run_one(engine,provider,lambda:clock[0],editor=protected_editor)
        rejected_result=call('GET','/api/try-on/jobs/'+rejected['jobId'])
        assert rejected_result['status']=='FAILED' and rejected_result['quotaState']=='RELEASED'
        assert not stored_path(rejected['jobId'],'result').exists()
        assert stored_path(parent,'result').read_bytes()==result_buffer.getvalue()
        assert call('GET','/api/try-on/jobs/'+parent)['status']=='SUCCEEDED'
        quota=call('GET','/api/account/generation-usage')['website']
        assert quota['used']==3 and quota['reserved']==0
        assert run_one(engine,provider,lambda:clock[0],editor=protected_editor) is False
        assert provider_calls==[1], 'Rejected results must not retry'
        deleted=call('POST',url,body)
        call('DELETE','/api/try-on/generations/'+parent)
        calls=editor.calls
        run_one(engine,provider,lambda:clock[0],editor=editor)
        assert editor.calls==calls
        assert call('GET','/api/try-on/jobs/'+deleted['jobId'])['status']=='FAILED'
        # Male belt edits rejected; secondary scene edits remain supported.
        male=source('MALE',who='ai-other')
        call('POST','/api/try-on/jobs/'+male+'/belt-generations',body,who='ai-other',expected=422)
        with engine.begin() as conn:
            conn.execute(text("UPDATE ai_try_on.daily_usage SET used=5 WHERE owner_uid='ai-owner'"))
        call('POST','/api/try-on/jobs/'+belt['jobId']+'/scene-generations',{'sceneId':'scene-shrine','confirmed':True},expected=429)
        clock[0]+=timedelta(days=8)
        call('POST','/api/try-on/jobs/'+belt['jobId']+'/scene-generations',{'sceneId':'scene-shrine','confirmed':True},expected=422)
    print(f'{len(checks)} edit HTTP checks passed; real PostgreSQL, synthetic images/identity/provider, zero Google calls')

if __name__=='__main__':
    main()
