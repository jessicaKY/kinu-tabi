"""Verify Firebase RS256 ID tokens with Google's public certificates; no private key."""
import os
import re
import threading
import time

import httpx
import jwt
from cryptography import x509
from fastapi import HTTPException, Request

CERT_URL = 'https://www.googleapis.com/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com'
_cache = ({}, 0)
_lock = threading.Lock()


def require_verified_email(value):
    """All member operations require verified email, including private reads."""
    if value is not True:
        raise HTTPException(403, '請先完成信箱驗證，再使用會員功能。')


def certificates():
    global _cache
    with _lock:
        keys, expiry = _cache
        if time.monotonic() < expiry:
            return keys
        try:
            result = httpx.get(CERT_URL, timeout=5)
            result.raise_for_status()
            keys = {kid: x509.load_pem_x509_certificate(pem.encode()).public_key()
                    for kid, pem in result.json().items()}
            match = re.search(r'max-age=(\d+)', result.headers.get('cache-control', ''))
            _cache = keys, time.monotonic() + min(int(match[1]) if match else 300, 3600)
            return keys
        except (httpx.HTTPError, ValueError, TypeError):
            raise HTTPException(503, '身分驗證服務暫時無法使用，請稍後再試。') from None


def verify_firebase(token):
    project = os.environ.get('FIREBASE_PROJECT_ID', '')
    if not project:
        raise HTTPException(503, '後端尚未設定會員驗證。')
    try:
        header = jwt.get_unverified_header(token)
        if header.get('alg') != 'RS256' or not header.get('kid'):
            raise ValueError()
        key = certificates().get(header['kid'])
        if key is None:
            raise ValueError()
        claims = jwt.decode(token, key, algorithms=['RS256'], audience=project,
                            issuer='https://securetoken.google.com/' + project,
                            options={'require': ['exp', 'iat', 'sub', 'aud', 'iss', 'auth_time']})
        if not isinstance(claims['sub'], str) or not 1 <= len(claims['sub']) <= 128:
            raise ValueError()
        if not isinstance(claims['auth_time'], (int, float)) or claims['auth_time'] > time.time():
            raise ValueError()
        return claims
    except (jwt.PyJWTError, ValueError, TypeError):
        raise HTTPException(401, '登入憑證無效或已過期，請重新登入。') from None


def verify_current_member(token):
    claims = verify_firebase(token)
    api_key = os.environ.get('FIREBASE_WEB_API_KEY', '')
    if not api_key:
        raise HTTPException(503, '後端會員狀態查核尚未設定。')
    try:
        result = httpx.post('https://identitytoolkit.googleapis.com/v1/accounts:lookup',
                            params={'key': api_key}, json={'idToken': token}, timeout=5)
        if result.status_code in (400, 401, 403):
            raise HTTPException(401, '會員已停用、憑證已撤銷或登入已過期，請重新登入。')
        result.raise_for_status()
        users = result.json().get('users', [])
        if len(users) != 1 or users[0].get('localId') != claims['sub']:
            raise HTTPException(401, '查無有效的本人會員。')
        user = users[0]
        if user.get('disabled') or claims['auth_time'] < int(user.get('validSince', 0)):
            raise HTTPException(401, '登入憑證已撤銷，請重新登入。')
        require_verified_email(user.get('emailVerified'))
        return claims
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        raise HTTPException(503, '會員狀態服務暫時無法使用，未執行會員操作。') from None


def member(request: Request):
    header = request.headers.get('authorization', '')
    if not header.startswith('Bearer ') or not 1 <= len(header[7:]) <= 8192:
        raise HTTPException(401, '請先登入並完成信箱驗證。')
    claims = request.app.state.identity_verifier(header[7:])
    require_verified_email(claims.get('email_verified'))
    request.state.member_claims = claims
    from sqlalchemy import text
    with request.app.state.engine.connect() as conn:
        deleted=conn.execute(text('SELECT 1 FROM account_deletions WHERE uid=:uid'),{'uid':claims['sub']}).first()
    if deleted and not (request.method=='DELETE' and request.url.path=='/api/account'):
        raise HTTPException(403,'帳號已申請永久刪除，不能再存取會員資料。')
    return claims['sub']
