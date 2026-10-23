"""Member MCP tokens: one-way hashes, explicit issuance, revocation on every request."""
from datetime import timedelta
import hashlib
import os
import re
import secrets
from typing import Annotated

from fastapi import Depends, Request
from pydantic import StrictBool
from sqlalchemy import text

from app.booking import Model, fail, lock
from app.identity import member as website_member


def enabled():
    return os.environ.get('MCP_ENABLED') == 'true'


def authenticate(request: Request):
    if not enabled():
        fail('MCP 尚未啟用。', 503)
    header = request.headers.get('authorization', '')
    if not header.startswith('Bearer '):
        fail('請提供有效的本人 MCP token。', 401)
    raw = header[7:]
    if not re.fullmatch(r'ktm_[A-Za-z0-9_-]{43}', raw):
        fail('請提供有效的本人 MCP token。', 401)
    digest = hashlib.sha256(raw.encode()).hexdigest()
    with request.app.state.engine.connect() as conn:
        row = conn.execute(text('''SELECT owner_uid FROM ai_try_on.mcp_tokens
          WHERE token_hash=:hash AND revoked_at IS NULL AND expires_at>:now'''),
          {'hash': digest, 'now': request.app.state.clock()}).mappings().first()
        if not row:
            fail('MCP token 已失效或撤銷，請回會員頁重建。', 401)
        if conn.execute(text('SELECT 1 FROM account_deletions WHERE uid=:uid'), {'uid': row['owner_uid']}).first():
            fail('帳號已申請刪除。', 403)
    return row['owner_uid']


def try_on_member(request: Request):
    return authenticate(request) if request.url.path.startswith('/api/mcp/') else website_member(request)


class Confirm(Model):
    confirmed: StrictBool


def install(app):
    from app.main import response
    UID = Annotated[str, Depends(website_member)]

    def metadata(request, uid):
        with request.app.state.engine.connect() as conn:
            row = conn.execute(text('SELECT expires_at,revoked_at FROM ai_try_on.mcp_tokens WHERE owner_uid=:uid'), {'uid': uid}).mappings().first()
        return {'valid': bool(row and row['revoked_at'] is None and row['expires_at'] > request.app.state.clock()),
                'expiresAt': row['expires_at'].isoformat() if row else None}

    @app.get('/api/account/mcp-token')
    def status(request: Request, uid: UID):
        return response(metadata(request, uid))

    @app.post('/api/account/mcp-token')
    @app.post('/api/account/mcp-token/rotate')
    def issue(body: Confirm, request: Request, uid: UID):
        if not enabled():
            fail('MCP 尚未啟用。', 503)
        if not body.confirmed:
            fail('請確認建立或重建本人 MCP token。', 422)
        now = request.app.state.clock()
        raw = 'ktm_' + secrets.token_urlsafe(32)
        with request.app.state.engine.begin() as conn:
            lock(conn, 'owner:' + uid)
            old = conn.execute(text('SELECT expires_at,revoked_at FROM ai_try_on.mcp_tokens WHERE owner_uid=:uid'), {'uid': uid}).mappings().first()
            if request.url.path.endswith('/mcp-token') and old and old['revoked_at'] is None and old['expires_at'] > now:
                fail('已有有效 token，請使用重建。')
            conn.execute(text('''INSERT INTO ai_try_on.mcp_tokens VALUES(:uid,:hash,:now,:expires,NULL)
              ON CONFLICT(owner_uid) DO UPDATE SET token_hash=EXCLUDED.token_hash,created_at=EXCLUDED.created_at,
              expires_at=EXCLUDED.expires_at,revoked_at=NULL'''),
              {'uid': uid, 'hash': hashlib.sha256(raw.encode()).hexdigest(), 'now': now, 'expires': now + timedelta(days=90)})
        return response({'token': raw, 'expiresAt': (now + timedelta(days=90)).isoformat()})

    @app.delete('/api/account/mcp-token')
    def revoke(body: Confirm, request: Request, uid: UID):
        if not body.confirmed:
            fail('請確認撤銷。', 422)
        with request.app.state.engine.begin() as conn:
            lock(conn, 'owner:' + uid)
            conn.execute(text('UPDATE ai_try_on.mcp_tokens SET revoked_at=:now WHERE owner_uid=:uid'), {'uid': uid, 'now': request.app.state.clock()})
        return response({'revoked': True})

    @app.get('/api/account/mcp-config')
    def configuration(request: Request, uid: UID):
        endpoint = os.environ.get('MCP_PUBLIC_ENDPOINT', 'http://127.0.0.1:8001/mcp')
        return response({'endpoint': endpoint,
          'instructions': '支援 Streamable HTTP 的本機 agent 可填端點與 Authorization: Bearer <本人 token>。token 只在此裝置保存，不貼入對話。先透過專用上傳工具同意並上傳，生成前須另確認。',
          'downloadUrl': '/api/account/mcp-config/download'})

    @app.get('/api/account/mcp-config/download')
    def download(request: Request, uid: UID):
        from fastapi.responses import JSONResponse
        endpoint = os.environ.get('MCP_PUBLIC_ENDPOINT', 'http://127.0.0.1:8001/mcp')
        return JSONResponse({'mcpServers': {'kinu-tabi': {'url': endpoint, 'headers': {'Authorization': 'Bearer REPLACE_WITH_YOUR_PRIVATE_TOKEN'}}}},
            headers={'Content-Disposition': 'attachment; filename="kinu-tabi-mcp.json"', 'Cache-Control': 'no-store'})

    @app.get('/api/mcp/ping')
    def ping(request: Request, uid: Annotated[str, Depends(authenticate)]):
        from app.try_on import enabled as ai_enabled
        available = ai_enabled()
        return response({'connected': True,
          'scope': 'catalog:read booking-drafts:own' + (' photos:own try-on:own' if available else ''),
          'tryOnAvailable': available, 'payment': False})
