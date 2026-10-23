"""Standard MCP transport. All membership and Try-On rules remain in FastAPI."""
import base64
import json
import os
import re
from typing import Literal
from urllib.parse import urlparse

import httpx
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations
from starlette.responses import JSONResponse


def build_app(api_base=None, transport=None):
    base = (api_base or os.environ.get('MCP_API_BASE_URL', 'http://127.0.0.1:8000')).rstrip('/')
    address = urlparse(base)
    if address.scheme not in ('http', 'https') or address.username or address.password or address.query or address.fragment or address.path:
        raise ToolError('MCP_API_BASE_URL must be a fixed HTTP origin')
    mcp = MCPServer('KINU TABI', version='1.0.0', instructions=(
        'Use only this member token. Never request a token in chat. Photo upload requires explicit human processing consent; '
        'each create_try_on requires separate human approval. prepare_member_photo_upload gives a one-use raw PUT URL: '
        'the client uploads the selected local image directly, then validates. Never put photo bytes in tool arguments. '
        'Poll existing jobs, never repeat an uncertain generation. Daily MCP limit 3, Japan midnight expiry. '
        'Results are previews, not inventory holds or payment. Do not offer scene generation or independent belts.'))

    async def api(ctx, method, path, body=None, key=None):
        headers = {'Authorization': (ctx.headers or {}).get('authorization', '')}
        if key:
            headers['Idempotency-Key'] = key
        async with httpx.AsyncClient(base_url=base, transport=transport, timeout=15, follow_redirects=False, trust_env=False) as client:
            try:
                result = await client.request(method, path, json=body, headers=headers)
                payload = result.json()
            except (httpx.HTTPError, ValueError):
                raise ToolError('FastAPI connection failed; do not repeat generation automatically. Query the original job/request first.') from None
        if not result.is_success:
            raise ToolError(payload.get('error', {}).get('message', 'FastAPI rejected this operation.'))
        return payload.get('data', payload)

    def identifier(value):
        if not re.fullmatch('[0-9a-f]{32}', value):
            raise ToolError('Invalid resource ID')
        return value

    read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

    @mcp.tool(annotations=read)
    async def connection_status(ctx: Context) -> dict:
        """Verify this member token and read independent website/MCP quota. No generation."""
        return await api(ctx, 'GET', '/api/mcp/generation-usage')

    @mcp.tool(annotations=read)
    async def list_kimonos(ctx: Context) -> list[dict]:
        """List six approved garment references, roles and IDs; these are not live generated images."""
        return await api(ctx, 'GET', '/api/try-on/garments')

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False))
    async def prepare_member_photo_upload(plan_id: str, participant_id: str, role: Literal['MALE','FEMALE'],
                                         file_size: int, content_type: Literal['image/jpeg','image/png','image/heic','image/heif'],
                                         photo_processing_consent: bool, ctx: Context) -> dict:
        """Only after the human consents to storing this selected image and sending it to Google for Try-On.
        Returns one-use raw PUT uploadUrl, sessionId and photoId. Client uploads the selected file directly
        to this URL, then calls validate_member_photo. No source image is returned, no generation occurs.
        """
        if photo_processing_consent is not True:
            raise ToolError('Explicit human photo-processing consent is required before upload.')
        session = await api(ctx, 'POST', '/api/mcp/sessions', {
            'planId': plan_id, 'participantId': participant_id,
            'consent': {'accepted': True, 'version': '2026-10-22-mcp', 'role': role}})
        upload = await api(ctx, 'POST', '/api/mcp/sessions/' + session['sessionId'] + '/upload-url', {
            'fileName': 'member-photo', 'size': file_size, 'contentType': content_type})
        return {**upload, **session, 'instruction': 'PUT the selected file bytes to uploadUrl; do not send bytes in MCP arguments. Then validate_member_photo.'}

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False))
    async def validate_member_photo(session_id: str, photo_id: str, ctx: Context) -> dict:
        """Decode the uploaded photo, remove metadata and return only an owned photo ID. No source URL."""
        return await api(ctx, 'POST', '/api/mcp/sessions/' + identifier(session_id) + '/validate', {'photoId': identifier(photo_id)})

    @mcp.tool(annotations=read)
    async def list_member_photos(plan_id: str, ctx: Context) -> list[dict]:
        """Recover this member's MCP photo/session IDs and latest job, without returning original photos."""
        from urllib.parse import urlencode
        return await api(ctx, 'GET', '/api/mcp/sessions?' + urlencode({'planId': plan_id}))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True))
    async def create_try_on(session_id: str, photo_id: str, kimono_id: str, plan_id: str,
                            participant_id: str, confirmed: bool, idempotency_key: str, ctx: Context) -> dict:
        """After separate human confirmation, submit ONE Google Try-On (one MCP quota).
        Keep the same idempotency_key for the same operation; never replace it after a timeout.
        Returns a durable job ID. Poll get_try_on_result; do not resubmit to retrieve a result.
        """
        if confirmed is not True:
            raise ToolError('Separate human confirmation is required for this generation.')
        return await api(ctx, 'POST', '/api/mcp/sessions/' + identifier(session_id) + '/generations', {
            'planId': plan_id, 'participantId': participant_id, 'photoId': identifier(photo_id),
            'kimonoId': kimono_id, 'beltId': None, 'confirmed': True}, idempotency_key)

    @mcp.tool(annotations=read)
    async def get_try_on_result(job_id: str, ctx: Context, include_image: bool = False) -> CallToolResult:
        """Read only this member's MCP job; no new generation/quota. When successful, returns a private
        result URL capped at Japan midnight. include_image=true embeds the generated image for display.
        Never returns the member's original photo. Poll with include_image=false until success.
        """
        job = await api(ctx, 'GET', '/api/mcp/jobs/' + identifier(job_id))
        contents = [TextContent(type='text', text=json.dumps(job, ensure_ascii=False))]
        if include_image and job.get('imageUrl'):
            # Use only the server-produced path/query on our fixed FastAPI origin, never a supplied URL.
            parsed = urlparse(job['imageUrl'])
            if parsed.path != '/api/try-on/media/result/' + job_id:
                raise ToolError('Unexpected generated media path')
            async with httpx.AsyncClient(base_url=base, transport=transport, timeout=15, follow_redirects=False, trust_env=False) as client:
                async with client.stream('GET', parsed.path + '?' + parsed.query) as response:
                    if not response.is_success:
                        raise ToolError('Generated result expired or unavailable; query job status again.')
                    data = bytearray()
                    async for chunk in response.aiter_bytes():
                        data.extend(chunk)
                        if len(data) > 7 * 1024 * 1024:
                            raise ToolError('Generated media exceeds size limit')
                    mime = response.headers.get('content-type','').split(';')[0]
            if mime not in ('image/png','image/jpeg'):
                raise ToolError('Unexpected generated media format')
            contents.append(ImageContent(type='image', data=base64.b64encode(data).decode(), mimeType=mime))
        return CallToolResult(content=contents, structuredContent=job)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False))
    async def delete_member_photo(session_id: str, confirmed: bool, ctx: Context) -> dict:
        """Only on explicit human deletion request: delete this MCP source photo and cancel unfinished jobs.
        Completed generated results remain until their expiry. This does not delete website photos.
        """
        if confirmed is not True:
            raise ToolError('Human deletion confirmation required.')
        return await api(ctx, 'DELETE', '/api/mcp/sessions/' + identifier(session_id) + '/photo')

    sdk_app = mcp.streamable_http_app(json_response=True, stateless_http=True, max_request_body_size=65536,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True,
            allowed_hosts=os.environ.get('MCP_ALLOWED_HOSTS', '127.0.0.1:*,localhost:*,mcp-server:*').split(','),
            allowed_origins=['http://127.0.0.1:*','http://localhost:*']))

    class AuthenticatedApp:
        async def __call__(self, scope, receive, send):
            if scope['type'] == 'http':
                if scope['path'] == '/health' and scope['method'] == 'GET':
                    return await JSONResponse({'status': 'ok', 'transport': 'MCP Streamable HTTP'})(scope, receive, send)
                headers = dict(scope['headers'])
                bearer = headers.get(b'authorization', b'').decode('latin1')
                if not re.fullmatch(r'Bearer ktm_[A-Za-z0-9_-]{43}', bearer):
                    return await JSONResponse({'error': 'Valid member MCP bearer token required'}, 401)(scope, receive, send)
                try:
                    async with httpx.AsyncClient(base_url=base, transport=transport, timeout=10, follow_redirects=False, trust_env=False) as client:
                        verified = await client.get('/api/mcp/ping', headers={'Authorization': bearer})
                    if not verified.is_success:
                        return await JSONResponse({'error': 'MCP token expired, revoked or unavailable'}, verified.status_code)(scope, receive, send)
                except httpx.HTTPError:
                    return await JSONResponse({'error': 'Membership API temporarily unavailable'}, 503)(scope, receive, send)
            return await sdk_app(scope, receive, send)

    return AuthenticatedApp()


app = build_app()
