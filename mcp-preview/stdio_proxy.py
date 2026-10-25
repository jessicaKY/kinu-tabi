"""Optional stdio transport for local MCP clients without Streamable HTTP.

Uses the same loopback server and session state; never imports the business/member server.
"""
import asyncio
import httpx
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp import types
from local_service import ensure_local_service

URL = 'http://127.0.0.1:58736/mcp'


async def rpc(method, params=None):
    async with httpx.AsyncClient(timeout=65, trust_env=False) as client:
        response = await client.post(URL, headers={'Accept': 'application/json, text/event-stream'},
            json={'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params or {}})
        response.raise_for_status()
        data = response.json()
        if 'error' in data:
            raise ValueError(data['error'].get('message', '本機體驗服務尚無法連接。'))
        return data['result']


async def tools(ctx, params):
    return types.ListToolsResult.model_validate(await rpc('tools/list'))


async def call(ctx, params):
    return types.CallToolResult.model_validate(await rpc('tools/call', params.model_dump(by_alias=True, exclude_none=True)))


async def resources(ctx, params):
    return types.ListResourcesResult.model_validate(await rpc('resources/list'))


async def read(ctx, params):
    return types.ReadResourceResult.model_validate(await rpc('resources/read', params.model_dump(by_alias=True, exclude_none=True)))


server = Server('KINU TABI 58736 stdio', version='2.0.0-rc.1',
    instructions='''Isolated local preview; production 1.3.5 remains untouched.
    For every new booking introduce all stores and plans using list_stores/list_plans; preserve the original six steps.
    For image selection call start_outfit_selection, show page_url, then wait_for_outfit_selection in THIS conversation.
    On pending keep waiting; on completed continue automatically with exact returned choices. No clipboard or composer prefill.
    Pass an explicitly chosen JST time as selected_time; do not invent a time. No holds, bookings or payment writes.
    ''', on_list_tools=tools, on_call_tool=call, on_list_resources=resources, on_read_resource=read)


async def main():
    await ensure_local_service()
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == '__main__':
    asyncio.run(main())
