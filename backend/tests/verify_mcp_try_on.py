"""Real MCP SDK transport + PostgreSQL + FastAPI; no Google calls."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import socket
import tempfile
import threading
import time
from zoneinfo import ZoneInfo


def main():
    root = Path(__file__).resolve().parents[1]
    assert os.environ['POSTGRES_DB'].endswith('_mcp_try_on_check')
    os.environ.update(TRY_ON_ENABLED='true', MCP_ENABLED='true', GOOGLE_CLOUD_PROJECT='synthetic-no-google',
        GOOGLE_CLOUD_LOCATION='us-central1', TRY_ON_MEDIA_SECRET=secrets.token_hex(32),
        TRY_ON_PUBLIC_BASE_URL='http://testserver', TRY_ON_DIRECTORY=tempfile.mkdtemp(prefix='kinu-mcp-'),
        TRY_ON_ASSET_DIRECTORY=str(root/'data/try-on-assets'), RETENTION_DIRECTORY=tempfile.mkdtemp(prefix='kinu-mcp-retention-'))
    from alembic import command
    from alembic.config import Config
    from fastapi import HTTPException
    from fastapi.testclient import TestClient
    import httpx
    import httpx2
    from PIL import Image
    from sqlalchemy import text
    import uvicorn
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from app.database import get_engine
    from app.seed_database import import_seeds, load_seeds
    from app.main import create_app
    from app.mcp_server import build_app
    from app.try_on_worker import run_one, sweep
    from app.try_on_storage import stored_path
    from app.virtual_try_on import GeneratedImage
    engine = get_engine()
    command.upgrade(Config(str(root/'alembic.ini')), 'head')
    with engine.connect() as conn:
        assert conn.execute(text('SELECT count(*) FROM plans')).scalar_one() == 0
    clock = [datetime(2026,10,22,23,55,tzinfo=ZoneInfo('Asia/Tokyo'))]
    import_seeds(engine, load_seeds(root/'data/seeds'), clock[0].date())
    def identity(token):
        if token not in ('mcp-owner','mcp-other','mcp-unverified'):
            raise HTTPException(401,'Synthetic identity required')
        return {'sub': token,'email_verified':token!='mcp-unverified','email':token+'@example.invalid'}
    app = create_app(engine=engine, clock=lambda:clock[0], identity_verifier=identity)
    checks=[]
    def ok(name,condition=True):
        assert condition,name
        checks.append(name)
    image=BytesIO();Image.new('RGB',(512,768),'#999999').save(image,'JPEG');photo=image.getvalue()
    class Fake:
        calls=0
        def generate(self,person,garment):
            self.calls+=1
            return GeneratedImage(photo,'image/jpeg')
    provider=Fake()
    with TestClient(app) as client:
        def call(method,path,body=None,token='mcp-owner',expected=200,key=None):
            headers={'Authorization':'Bearer '+token}
            if key:headers['Idempotency-Key']=key
            r=client.request(method,path,json=body,headers=headers)
            assert r.status_code==expected,(path,r.status_code,r.text[:160])
            if '/mcp' in path:assert r.headers.get('cache-control')=='no-store'
            return r.json().get('data')
        call('POST','/api/account/mcp-token',{'confirmed':True},token='mcp-unverified',expected=403);ok('unverified cannot issue token')
        call('POST','/api/account/mcp-token',{'confirmed':False},expected=422);ok('explicit token confirmation required')
        owner=call('POST','/api/account/mcp-token',{'confirmed':True})['token']
        other=call('POST','/api/account/mcp-token',{'confirmed':True},token='mcp-other')['token']
        os.environ['TRY_ON_ENABLED']='false'
        try:
            cold_app=create_app(engine=engine,clock=lambda:clock[0],identity_verifier=identity)
            with TestClient(cold_app) as cold_client:
                status=cold_client.get('/api/mcp/ping',headers={'Authorization':'Bearer '+owner})
                ok('cold start installs business MCP routes with AI off',status.status_code==200 and status.json()['data']['tryOnAvailable'] is False)
                config=cold_client.get('/api/account/mcp-config',headers={'Authorization':'Bearer mcp-owner'})
                ok('cold start exposes member connection setup with AI off',config.status_code==200 and config.json()['data']['endpoint'].endswith('/mcp'))
        finally:
            os.environ['TRY_ON_ENABLED']='true'
        ok('raw token never readable in metadata', 'token' not in call('GET','/api/account/mcp-token'))
        call('POST','/api/account/mcp-token',{'confirmed':True},expected=409);ok('one valid token per owner')
        call('GET','/api/account',token=owner,expected=401);ok('MCP token cannot access website account')
        call('GET','/api/mcp/ping',token='mcp-owner',expected=401);ok('Firebase credentials cannot impersonate MCP source')
        with engine.connect() as conn:
            ok('only token hash stored',conn.execute(text('SELECT token_hash FROM ai_try_on.mcp_tokens WHERE owner_uid=:uid'),{'uid':'mcp-owner'}).scalar_one()!=owner)
        # Real SDK handshake and tools/call over TCP, backend via ASGI for isolation.
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(build_app('http://testserver',httpx.ASGITransport(app=app)),host='127.0.0.1',port=port,log_level='error',access_log=False))
        thread=threading.Thread(target=server.run,daemon=True);thread.start()
        deadline=time.monotonic()+10
        while not server.started and time.monotonic()<deadline:time.sleep(.05)
        assert server.started
        ok('MCP transport rejects anonymous clients',httpx.get(f'http://127.0.0.1:{port}/mcp').status_code==401)
        ok('MCP transport rejects forged tokens',httpx.get(f'http://127.0.0.1:{port}/mcp',headers={'Authorization':'Bearer ktm_'+'a'*43}).status_code==401)
        async def protocol():
            async with httpx2.AsyncClient(headers={'Authorization':'Bearer '+owner}) as http:
                async with streamable_http_client(f'http://127.0.0.1:{port}/mcp',http_client=http,max_sse_event_size=12*1024*1024) as streams:
                    async with ClientSession(*streams) as session:
                        await session.initialize();ok('standard MCP initialize')
                        names={t.name for t in (await session.list_tools()).tools}
                        ok('tool allowlist excludes finance and admin',names=={'connection_status','list_kimonos','prepare_member_photo_upload','validate_member_photo','list_member_photos','create_try_on','get_try_on_result','delete_member_photo','list_stores','list_plans','get_inventory','get_availability','create_booking_draft','get_booking_draft'})
                        async def tool(name,args):
                            r=await session.call_tool(name,args)
                            return r, r.structured_content or (json.loads(r.content[0].text) if not r.is_error else {})
                        os.environ['TRY_ON_ENABLED']='false'
                        try:
                            r,status=await tool('connection_status',{})
                            ok('MCP business auth works with AI off and reports it',not r.is_error and status['connected'] and status['tryOnAvailable'] is False and 'try-on:own' not in status['scope'])
                            r,public_plans=await tool('list_plans',{})
                            ok('MCP business tools do not need Google credentials',not r.is_error and 'plan-classic' in str(public_plans))
                            r,catalog=await tool('list_kimonos',{})
                            ok('MCP garment catalog remains queryable with AI off',not r.is_error and 'kimono-female-01' in str(catalog))
                            call('POST','/api/mcp/sessions',{'planId':'plan-classic','participantId':'guest_1','consent':{'accepted':True,'version':'fixture','role':'MALE'}},token=owner,expected=503)
                            ok('AI off still rejects photo processing')
                            os.environ['MCP_ENABLED']='false'
                            call('GET','/api/mcp/ping',token=owner,expected=503)
                            ok('MCP feature switch still fails closed')
                        finally:
                            os.environ['MCP_ENABLED']='true'
                            os.environ['TRY_ON_ENABLED']='true'
                        r,stores=await tool('list_stores',{})
                        ok('MCP reads active stores',not r.is_error and 'store-tokyo-asakusa' in str(stores))
                        r,plans=await tool('list_plans',{})
                        ok('MCP reads current TWD plans',not r.is_error and 'plan-classic' in str(plans))
                        r,stock=await tool('get_inventory',{'store_id':'store-tokyo-asakusa','date':'2026-10-25'})
                        ok('MCP reads live stock without holds',not r.is_error and stock['holdsInventory'] is False and len(stock['items'])>0)
                        r,slots=await tool('get_availability',{'store_id':'store-tokyo-asakusa','from_date':'2026-10-25','to_date':'2026-10-25','party_size':1})
                        ok('MCP reads live capacity',not r.is_error and slots['slots'][0]['remainingCapacity']==6)
                        r,_=await tool('get_availability',{'store_id':'store-tokyo-asakusa','from_date':'2026-10-25','to_date':'2026-10-25','party_size':4})
                        ok('MCP rejects fourth guest',r.is_error)
                        r,_=await tool('get_inventory',{'store_id':'../admin','date':'2026-10-25'})
                        ok('MCP rejects path injection',r.is_error)
                        draft={'planId':'plan-classic','city':'tokyo','storeId':'store-tokyo-asakusa','date':'2026-10-25',
                               'slot':'slot-tokyo-2026-10-25-0900','participants':[{'participantId':'guest_1','role':'FEMALE','kimonoId':'kimono-female-01','beltId':None}],
                               'photography':False,'name':'MCP fixture','email':'fixture@example.invalid','phone':'+886900000000','acceptedPolicy':False}
                        args={'draft':draft,'confirmed':False,'idempotency_key':'mcp-draft-same-key'}
                        r,_=await tool('create_booking_draft',args)
                        ok('draft needs separate confirmation',r.is_error)
                        r,_=await tool('create_booking_draft',{**args,'confirmed':True,'draft':{**draft,'acceptedPolicy':True}})
                        ok('MCP cannot accept website policy',r.is_error)
                        args['confirmed']=True
                        r,created=await tool('create_booking_draft',args)
                        assert not r.is_error,r.content
                        ok('MCP draft returns website handoff without confirmation or hold',created['holdsInventory'] is False and created['bookingConfirmed'] is False and 'draftId=' in created['bookingUrl'])
                        r,replay=await tool('create_booking_draft',args)
                        ok('MCP draft retry is idempotent',not r.is_error and replay['draftId']==created['draftId'])
                        r,recovered=await tool('get_booking_draft',{'draft_id':created['draftId']})
                        ok('MCP can recover own draft',not r.is_error and recovered['acceptedPolicy'] is False)
                        call('GET','/api/mcp/booking-drafts/'+created['draftId'],token=other,expected=404)
                        ok('MCP cannot read another member draft')
                        website=call('GET','/api/booking-drafts/'+created['draftId'])
                        ok('same owner can resume draft with Firebase',website['draftId']==created['draftId'] and website['acceptedPolicy'] is False)
                        call('POST','/api/pricing/quote',{'draftId':created['draftId'],'version':1},token=owner,expected=401)
                        ok('MCP token cannot obtain website quote')
                        with engine.connect() as conn:
                            ok('draft creates no reservation or payment',all(conn.execute(text('SELECT count(*) FROM '+table)).scalar_one()==0 for table in ('resource_holds','payment_orders','bookings')))
                        r,_=await tool('prepare_member_photo_upload',{'plan_id':'plan-classic','participant_id':'guest_1','role':'MALE','file_size':len(photo),'content_type':'image/jpeg','photo_processing_consent':False})
                        ok('MCP upload requires separate photo consent',r.is_error)
                        r,u=await tool('prepare_member_photo_upload',{'plan_id':'plan-classic','participant_id':'guest_1','role':'MALE','file_size':len(photo),'content_type':'image/jpeg','photo_processing_consent':True})
                        assert not r.is_error,(r.content)
                        # SDK wraps simple dicts as structuredContent directly in v2.
                        sid,pid=u['sessionId'],u['photoId']
                        assert client.put(u['uploadUrl'],content=photo).status_code==200
                        r,v=await tool('validate_member_photo',{'session_id':sid,'photo_id':pid})
                        ok('MCP validates photo without original URL',not r.is_error and v['status']=='READY' and 'photoUrl' not in v)
                        r,v=await tool('list_member_photos',{'plan_id':'plan-classic'})
                        ok('no original image returned by recovery','photoUrl' not in str(v))
                        body={'session_id':sid,'photo_id':pid,'kimono_id':'kimono-male-202610-m1','plan_id':'plan-classic','participant_id':'guest_1','confirmed':False,'idempotency_key':'mcp-test-same-key'}
                        r,_=await tool('create_try_on',body);ok('each generation independently confirmed',r.is_error)
                        body['confirmed']=True
                        r,j=await tool('create_try_on',body);assert not r.is_error,r.content
                        job=j['jobId'];ok('job source is MCP',j['source']=='MCP')
                        r,replay=await tool('create_try_on',body);ok('same key replays same MCP job',replay['jobId']==job)
                        args={**body,'idempotency_key':'mcp-second-while-active'}
                        r,_=await tool('create_try_on',args);ok('one in-flight MCP job',r.is_error)
                        call('GET','/api/mcp/jobs/'+job,token=other,expected=404);ok('cross-member job denied')
                        call('GET','/api/try-on/jobs/'+job,expected=404);ok('website cannot read MCP generation')
                        run_one(engine,provider,lambda:clock[0])
                        r,result=await tool('get_try_on_result',{'job_id':job,'include_image':True})
                        ok('MCP returns actual generated image content',not r.is_error and any(c.type=='image' for c in r.content))
                        ok('MCP expiry at Japan midnight',datetime.fromisoformat(result['expiresAt']).astimezone(ZoneInfo('Asia/Tokyo')).hour==0)
                        ok('MCP expiry not 24 hours',datetime.fromisoformat(result['expiresAt'])-clock[0]==timedelta(minutes=5))
                        usage=call('GET','/api/mcp/generation-usage',token=owner)
                        ok('website quota unchanged',usage['website']['used']==0 and usage['mcp']['used']==1)
                        ok('MCP job absent from website gallery',not call('GET','/api/try-on/generations'))
                        for i in (2,3):
                            r,j=await tool('create_try_on',{**body,'idempotency_key':'mcp-test-'+str(i)})
                            assert not r.is_error,r.content
                            run_one(engine,provider,lambda:clock[0])
                        r,_=await tool('create_try_on',{**body,'idempotency_key':'fourth-mcp'})
                        ok('MCP daily limit 3',r.is_error)
                        with engine.begin() as conn:
                            conn.execute(text("INSERT INTO kimonos SELECT (jsonb_populate_record(NULL::kimonos,to_jsonb(k)||jsonb_build_object('id','kimono-male-202610-m1'))).* FROM kimonos k WHERE id='kimono-male-01'"))
                        denied=client.post('/api/looks',headers={'Authorization':'Bearer mcp-owner','Idempotency-Key':'reject-mcp-result'},json={'planId':'plan-classic','participants':[{'id':'guest_1','role':'MALE','kimonoId':'kimono-male-202610-m1','generationId':job}]})
                        ok('MCP source explicitly rejected from collection',denied.status_code==422 and 'MCP' in denied.text)
                        clock[0]+=timedelta(minutes=6)
                        r,expired=await tool('get_try_on_result',{'job_id':job})
                        ok('midnight reads expired before worker sweep',expired['status']=='EXPIRED' and 'imageUrl' not in expired)
                        sweep(engine,clock[0]);ok('worker physically deletes MCP result',not stored_path(job,'result').exists())
                        ok('MCP source retained',stored_path(pid,'photo').is_file())
                        ok('Japan day resets MCP quota',call('GET','/api/mcp/generation-usage',token=owner)['mcp']['used']==0)
                        call('POST','/api/looks',{'planId':'plan-classic','participants':[{'id':'guest_1','role':'MALE','kimonoId':'kimono-male-202610-m1','generationId':job}]},expected=422,key='deny-mcp-look')
                        ok('MCP output not saved to collection')
            # Rotation, expiry, tombstone revoke on the FastAPI authority.
            new=call('POST','/api/account/mcp-token/rotate',{'confirmed':True})['token']
            call('GET','/api/mcp/ping',token=owner,expected=401);ok('rotation immediately revokes old token')
            call('GET','/api/mcp/ping',token=new)
            call('DELETE','/api/account/mcp-token',{'confirmed':True})
            call('GET','/api/mcp/ping',token=new,expected=401);ok('explicit revocation immediate')
            ok('transport rechecks revoked token each request',httpx.get(f'http://127.0.0.1:{port}/mcp',headers={'Authorization':'Bearer '+new}).status_code==401)
            token=call('POST','/api/account/mcp-token',{'confirmed':True})['token']
            clock[0]+=timedelta(days=91)
            call('GET','/api/mcp/ping',token=token,expected=401);ok('90-day token expiry')
        try:asyncio.run(protocol())
        finally:server.should_exit=True;thread.join(timeout=10)
    record={'checksPassed':len(checks),'checks':checks,'fakeProviderCalls':provider.calls,'googleCalls':0,'transport':'MCP SDK 2.3 Streamable HTTP initialize/list_tools/call_tool'}
    (root/'docs/mcp-isolated-acceptance-2026-10-22.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(record,ensure_ascii=False))


if __name__=='__main__':main()
