"""One explicitly approved real MCP -> FastAPI -> Google demo; never auto-resubmit."""
import argparse
import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
from urllib.parse import urlparse

import httpx
import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def execute(args):
    output = Path(args.output)
    receipt = output.with_suffix('.json')
    if output.exists() or receipt.exists():
        raise ValueError('Output/receipt exists; inspect original job, do not create a second submission.')
    person = Path(args.person).read_bytes()
    if not 0 < len(person) <= 10*1024*1024:
        raise ValueError('Input image size invalid')
    state = {'provider': 'Google virtual-try-on-001', 'transport': 'Official MCP SDK 2.3 Streamable HTTP',
             'person': args.person, 'kimonoId': 'kimono-male-202610-m1', 'source': 'MCP',
             'idempotencyKey': secrets.token_hex(16), 'phase': 'PREPARING', 'googleSubmissionAttempts': 0}
    if not args.execute:
        print(json.dumps({'dryRun': True, 'person': args.person, 'kimonoId': state['kimonoId'], 'endpoint': args.endpoint}))
        return
    raw = Path(args.token_file).read_text().strip()
    def save():
        receipt.parent.mkdir(parents=True,exist_ok=True)
        receipt.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n')
        receipt.chmod(0o600)
    save()
    async with httpx2.AsyncClient(headers={'Authorization':'Bearer '+raw}) as http:
        async with streamable_http_client(args.endpoint,http_client=http,max_sse_event_size=12*1024*1024) as streams:
            async with ClientSession(*streams,read_timeout_seconds=45) as session:
                await session.initialize()
                names=[t.name for t in (await session.list_tools()).tools]
                state['tools']=names;save()
                async def tool(name, arguments):
                    result=await session.call_tool(name,arguments)
                    if result.is_error:
                        raise ValueError('MCP operation rejected; inspect private receipt before retrying.')
                    return result,result.structured_content or json.loads(result.content[0].text)
                _,before=await tool('connection_status',{})
                state['quotaBefore']=before;save()
                _,upload=await tool('prepare_member_photo_upload',{
                    'plan_id':'plan-classic','participant_id':'mcp_demo_male','role':'MALE',
                    'file_size':len(person),'content_type':'image/png','photo_processing_consent':True})
                state.update(sessionId=upload['sessionId'],photoId=upload['photoId']);save()
                url=urlparse(upload['uploadUrl'])
                if (url.scheme,url.netloc)!=('http','127.0.0.1:8000') or not url.path.startswith('/api/try-on/uploads/'):
                    raise ValueError('Unexpected upload destination')
                async with httpx.AsyncClient(timeout=30,trust_env=False) as client:
                    uploaded=await client.put(upload['uploadUrl'],content=person,headers=upload.get('headers',{}))
                    if not uploaded.is_success:raise ValueError('Raw upload rejected')
                await tool('validate_member_photo',{'session_id':state['sessionId'],'photo_id':state['photoId']})
                state.update(phase='SUBMITTING',googleSubmissionAttempts=1);save()
                # Exactly one create_try_on tool call. No automatic network retry.
                _,job=await tool('create_try_on',{
                    'session_id':state['sessionId'],'photo_id':state['photoId'],'kimono_id':state['kimonoId'],
                    'plan_id':'plan-classic','participant_id':'mcp_demo_male','confirmed':True,
                    'idempotency_key':state['idempotencyKey']})
                state.update(jobId=job['jobId'],phase='WAITING');save()
                print(json.dumps({'jobId':job['jobId'],'status':job['status'],'source':job['source']}),flush=True)
                for _ in range(90):
                    await asyncio.sleep(2)
                    _,job=await tool('get_try_on_result',{'job_id':state['jobId'],'include_image':False})
                    if job['status']=='SUCCEEDED':
                        result,job=await tool('get_try_on_result',{'job_id':state['jobId'],'include_image':True})
                        image=next(c for c in result.content if c.type=='image')
                        content=base64.b64decode(image.data,validate=True)
                        descriptor=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                        with os.fdopen(descriptor,'wb') as target:target.write(content)
                        _,after=await tool('connection_status',{})
                        state.update(phase='SUCCEEDED',expiresAt=job['expiresAt'],quotaAfter=after,
                                     bytes=len(content),sha256=hashlib.sha256(content).hexdigest(),mimeType=image.mime_type)
                        save()
                        print(json.dumps({'status':'SUCCEEDED','jobId':state['jobId'],'expiresAt':state['expiresAt'],'output':str(output),'bytes':len(content),'quotaAfter':after}),flush=True)
                        return
                    if job['status'] not in ('QUEUED','PROCESSING'):
                        state.update(phase=job['status']);save()
                        raise ValueError('Generation not successful; no automatic resubmission.')
                raise ValueError('Polling timeout; inspect original job, never submit a new generation automatically.')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--person',required=True)
    parser.add_argument('--token-file',required=True)
    parser.add_argument('--output',required=True)
    parser.add_argument('--endpoint',default='http://127.0.0.1:8001/mcp')
    parser.add_argument('--execute',action='store_true')
    args=parser.parse_args()
    try:asyncio.run(execute(args))
    except Exception as exc:
        print('MCP demo stopped: '+type(exc).__name__+'. Inspect the private receipt; no automatic resubmission.',flush=True)
        raise SystemExit(1)


if __name__=='__main__':main()
