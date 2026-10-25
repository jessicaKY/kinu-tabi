"""Read-only acceptance against the member's own HTTPS MCP. Never print credentials."""
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

ROOT=Path(__file__).resolve().parents[2]
URL='https://kinu-tabi-mcp-test-231806797310.asia-east1.run.app/mcp'
async def main():
    token=(ROOT/'backups/runtime-private/kinu-cloud-mcp-token').read_text().strip()
    proof={'checkedAtUTC':datetime.now(timezone.utc).isoformat(),'endpoint':URL,'readOnly':True,'googleCalls':0,'queries':{}}
    async with httpx2.AsyncClient(headers={'Authorization':'Bearer '+token},timeout=45) as http:
        async with streamable_http_client(URL,http_client=http) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                proof['toolCount']=len((await session.list_tools()).tools)
                async def query(name,args):
                    result=await session.call_tool(name,args)
                    if result.is_error:raise RuntimeError('Cloud MCP query failed: '+name)
                    data=result.structured_content or json.loads(result.content[0].text)
                    proof['queries'][name]=data
                    return data
                status=await query('connection_status',{})
                assert status['connected'] and status['tryOnAvailable'] is False
                await query('list_stores',{})
                await query('list_plans',{})
                catalog=await query('list_kimonos',{})
                assert 'kimono-female-202610-f2' in json.dumps(catalog)
                await query('get_inventory',{'store_id':'store-tokyo-asakusa','date':'2026-10-25'})
                await query('get_availability',{'store_id':'store-tokyo-asakusa','from_date':'2026-10-25','to_date':'2026-10-25','party_size':1})
    path=ROOT/'kinu-tabi-backend/docs/cloud-mcp-query-acceptance-2026-10-23.json'
    path.write_text(json.dumps(proof,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'passed':True,'toolCount':proof['toolCount'],'queries':list(proof['queries']),'tryOnAvailable':False,'readOnly':True,'googleCalls':0},ensure_ascii=False))

if __name__=='__main__':
    asyncio.run(main())
