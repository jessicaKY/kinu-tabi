"""Check the composed MCP surface using the FastAPI fixture response as upstream."""
import json
from pathlib import Path

import httpx
from starlette.testclient import TestClient
from app.mcp_server import build_app
import production_server as prod

out = Path('/results')
stores = json.loads((out / 'stores.json').read_text())
bearer = 'Bearer ktm_' + 'x' * 43


def transport(req):
    assert req.headers.get('authorization') == bearer
    if req.method == 'GET' and req.url.path == '/api/mcp/ping':
        return httpx.Response(200, json={'data': {'tryOnAvailable': False}})
    if req.method == 'GET' and req.url.path == '/api/stores':
        return httpx.Response(200, json=stores)
    raise AssertionError('Unexpected upstream call: ' + req.url.path)


prod.member_app = build_app(transport=httpx.MockTransport(transport))
prod.app.routes[-1].app = prod.member_app
headers = {'Accept': 'application/json, text/event-stream'}
with TestClient(prod.app) as client:
    def rpc(path, method, params=None, auth=False):
        return client.post(path, headers={**headers, **({'Authorization': bearer} if auth else {})},
                           json={'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params or {}})

    assert rpc('/mcp', 'tools/list').status_code == 401
    contract = {}
    for path, auth in [('/catalog/mcp', False), ('/mcp', True)]:
        res = rpc(path, 'tools/list', auth=auth)
        res.raise_for_status()
        tools = res.json()['result']['tools']
        contract[path] = {tool['name']: {k:tool[k] for k in ('inputSchema','outputSchema','annotations') if k in tool}
                          for tool in tools}
    assert 'create_booking_draft' not in contract['/catalog/mcp']
    assert 'create_booking_draft' in contract['/mcp']
    invalid = rpc('/mcp', 'tools/call', {'name':'get_inventory', 'arguments':{'storeId':'store-test','date':'2026-10-21'}}, auth=True)
    invalid.raise_for_status()
    assert invalid.json()['result']['isError'], invalid.json()
    assert any('store_id' in item.get('text','') for item in invalid.json()['result']['content'])
    response = rpc('/mcp', 'tools/call', {'name':'list_stores', 'arguments':{}}, auth=True)
    response.raise_for_status()
    result = response.json()['result']
    assert not result.get('isError')
    # list[dict] tools expose the typed output as a structured result array.
    assert result['structuredContent']['result'] == stores['data'], result.keys()
    (out / 'mcp-tools.json').write_text(json.dumps(contract, sort_keys=True, indent=2)+'\n')
    print('MCP public/member schemas, auth rejection and list_stores consumer passed',
          {path:len(tools) for path,tools in contract.items()})
