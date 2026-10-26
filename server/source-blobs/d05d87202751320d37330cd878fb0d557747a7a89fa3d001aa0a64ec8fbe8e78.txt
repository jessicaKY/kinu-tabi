"""Member-owned uploads and durable, idempotent Google Try-On jobs."""
import base64
from datetime import timedelta, datetime, time
import hashlib
import hmac
import json
import os
import secrets
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import Depends, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import Field, StrictBool, StrictInt
from sqlalchemy import text

from app.booking import Model, Id, digest, fail, key_value, lock
from app.mcp_identity import try_on_member as member
from app.try_on_images import asset_catalog, asset_path, normalize, private_write, stored_path

ACTIVE = ('QUEUED', 'PROCESSING', 'UNKNOWN')


def enabled():
    return (os.environ.get('TRY_ON_ENABLED') == 'true'
            and bool(os.environ.get('GOOGLE_CLOUD_PROJECT'))
            and bool(os.environ.get('GOOGLE_CLOUD_LOCATION'))
            and len(os.environ.get('TRY_ON_MEDIA_SECRET', '')) >= 32
            and bool(asset_catalog()))


def require_enabled():
    if not enabled():
        fail('AI 試穿尚未啟用。', 503)


def channel(request):
    return 'MCP' if request.url.path.startswith('/api/mcp/') else 'WEBSITE'


def next_midnight(now):
    local = now.astimezone(ZoneInfo('Asia/Tokyo'))
    return datetime.combine(local.date() + timedelta(days=1), time.min, tzinfo=local.tzinfo)


def owned(conn, table, identifier, uid, source=None):
    if table not in ('sessions', 'photos', 'jobs'):
        raise ValueError('Invalid internal table')
    row = conn.execute(text(f'SELECT * FROM ai_try_on.{table} WHERE id=:id AND owner_uid=:uid'),
                       {'id': identifier, 'uid': uid}).mappings().first()
    if not row or (source and row.get('source', 'WEBSITE') != source):
        fail('查無本人試穿資料。', 404)
    return row


def signed_token(identifier, kind, expires):
    raw = f'{identifier}:{kind}:{int(expires.timestamp())}'
    signature = hmac.new(os.environ['TRY_ON_MEDIA_SECRET'].encode(), raw.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip('=') + '.' + signature


def verify_token(token, identifier, kind, now):
    try:
        encoded, signature = token.split('.')
        raw = base64.urlsafe_b64decode(encoded + '=' * (-len(encoded) % 4)).decode()
        expected = hmac.new(os.environ['TRY_ON_MEDIA_SECRET'].encode(), raw.encode(), hashlib.sha256).hexdigest()
        target, purpose, expiry = raw.split(':')
        if not hmac.compare_digest(signature, expected) or target != identifier or purpose != kind or int(expiry) <= now.timestamp():
            raise ValueError()
    except (ValueError, UnicodeError, KeyError):
        fail('圖片連結已失效，請重新整理頁面。', 403)


def media_url(identifier, kind, now, expires=None, public_base=None):
    until = min(now + timedelta(minutes=5), expires) if expires else now + timedelta(minutes=5)
    token = signed_token(identifier, kind, until)
    base = (public_base or os.environ.get('TRY_ON_PUBLIC_BASE_URL', 'http://127.0.0.1:8000')).rstrip('/')
    return f'{base}/api/try-on/media/{kind}/{identifier}?token={token}'


def job_data(row, now):
    expired = row['status'] == 'SUCCEEDED' and row['expires_at'] <= now
    value = {'jobId': row['id'], 'generationId': row['id'],
             'source': row.get('source', 'WEBSITE'), 'status': 'EXPIRED' if expired else row['status'], 'kimonoId': row['kimono_id'],
             'sessionId': row['session_id'],
             'beltId': (row.get('product_reference') or {}).get('beltId'),
             'referenceKind': 'EDITED_OUTFIT' if row.get('edit_reference') else 'PRESET_OUTFIT' if row.get('product_reference') else 'LEGACY_GARMENT',
             'productReference': row.get('product_reference'),
             'editReference': row.get('edit_reference'),
             'kind': (row.get('edit_reference') or {}).get('kind', 'TRY_ON'),
             'expiresAt': row['expires_at'].isoformat(), 'resultExpiresAt': row['expires_at'].isoformat(), 'message': row['message'],
             'createdAt': row['created_at'].isoformat(), 'quotaState': row.get('quota_state', 'LEGACY')}
    if row.get('participant_id') is not None:
        value['participantId'] = row['participant_id']
    if row.get('plan_id') is not None:
        value['planId'] = row['plan_id']
    if row['status'] == 'SUCCEEDED' and not expired and stored_path(row['id'], 'result').is_file():
        public_base = os.environ.get('MCP_RESULT_PUBLIC_BASE_URL', 'https://www.jessicakylin.com') if row.get('source') == 'MCP' else None
        value['imageUrl'] = media_url(row['id'], 'result', now, row['expires_at'], public_base)
        value['imageUrlExpiresAt'] = min(now + timedelta(minutes=5), row['expires_at']).isoformat()
    return value


class Consent(Model):
    accepted: StrictBool
    version: Annotated[str, Field(min_length=1, max_length=32)]
    role: Literal['MALE', 'FEMALE']


class SessionInput(Model):
    planId: Id
    participantId: Id
    consent: Consent


class UploadInput(Model):
    fileName: Annotated[str, Field(min_length=1, max_length=255)]
    contentType: Literal['image/jpeg', 'image/png', 'image/heic', 'image/heif', '']
    size: Annotated[int, Field(strict=True, gt=0, le=10485760)]


class ValidateInput(Model):
    photoId: Id


class GenerationInput(Model):
    planId: Id
    participantId: Id
    kimonoId: Id
    photoId: Id
    beltId: Id | None = None
    confirmed: StrictBool


def install(app):
    from app.main import response
    from app.try_on_edits import install as install_edits
    install_edits(app)
    UID = Annotated[str, Depends(member)]

    @app.middleware('http')
    async def private_responses(request, call_next):
        result = await call_next(request)
        if ((request.url.path.startswith('/api/try-on/') and not request.url.path.startswith('/api/try-on/garments'))
                or request.url.path.startswith('/api/account/mcp-') or request.url.path.startswith('/api/mcp/')
                or request.url.path == '/api/account/generation-usage'):
            result.headers['Cache-Control'] = 'no-store'
            result.headers['Referrer-Policy'] = 'no-referrer'
        return result

    @app.get('/api/try-on/garments')
    def garments():
        require_enabled()
        return response([{'id': row['id'], 'name': row['name'], 'gender': row['gender'],
                          'imageUrl': '/api/try-on/garments/' + row['id'] + '/image',
                          'bookable': False, 'beltDescription': row.get('beltDescription', ''),
                          'outfitPreviews': [{'beltId': v['beltId'], 'beltName': v['beltName'],
                            'imageUrl': '/api/try-on/garments/' + row['id'] + '/image?variant=' + v['id'],
                            'sha256': v['sha256']} for v in row.get('outfitReferences', [])]}
                         for row in asset_catalog().values()])

    @app.get('/api/try-on/garments/{identifier}/image')
    def garment_image(identifier: str, variant: str | None = None):
        require_enabled()
        path = asset_path(identifier, variant)
        return FileResponse(path, media_type='image/png' if path.suffix == '.png' else 'image/jpeg',
                            headers={'X-Content-Type-Options': 'nosniff'})

    @app.post('/api/try-on/sessions')
    def session(body: SessionInput, request: Request, uid: UID):
        require_enabled()
        if not body.consent.accepted:
            fail('請先同意照片處理。', 422)
        identifier = secrets.token_hex(16)
        with request.app.state.engine.begin() as conn:
            lock(conn, 'owner:' + uid)
            recent = conn.execute(text('SELECT count(*) FROM ai_try_on.sessions WHERE owner_uid=:uid AND created_at>:since'),
                                  {'uid': uid, 'since': request.app.state.clock() - timedelta(days=1)}).scalar_one()
            if recent >= 100:
                fail('今日照片處理操作過多，請稍後再試。', 429)
            if not conn.execute(text('SELECT 1 FROM plans WHERE id=:id AND is_active'), {'id': body.planId}).first():
                fail('方案不存在或已停用。', 422)
            conn.execute(text('''INSERT INTO ai_try_on.sessions(id,owner_uid,plan_id,participant_id,role,consent_version,created_at,source)
                VALUES (:id,:uid,:plan,:participant,:role,:version,:now,:source)'''),
                {'id': identifier, 'uid': uid, 'plan': body.planId, 'participant': body.participantId,
                 'source': channel(request), 'role': body.consent.role, 'version': body.consent.version, 'now': request.app.state.clock()})
        return response({'sessionId': identifier})

    @app.get('/api/try-on/sessions')
    def sessions(request: Request, uid: UID, planId: str):
        require_enabled()
        now = request.app.state.clock()
        with request.app.state.engine.connect() as conn:
            rows = conn.execute(text('''SELECT DISTINCT ON(participant_id,role) * FROM ai_try_on.sessions
                WHERE owner_uid=:uid AND plan_id=:plan AND source=:source ORDER BY participant_id,role,created_at DESC'''),
                {'uid': uid, 'plan': planId, 'source': channel(request)}).mappings().all()
            values = []
            for row in rows:
                value = {'sessionId': row['id'], 'participantId': row['participant_id'], 'role': row['role']}
                photo = conn.execute(text('''SELECT * FROM ai_try_on.photos WHERE session_id=:id AND owner_uid=:uid
                    AND status='READY' ORDER BY created_at DESC LIMIT 1'''), {'id': row['id'], 'uid': uid}).mappings().first()
                if photo:
                    value.update(photoId=photo['id'])
                    if channel(request) == 'WEBSITE':
                        value['photoUrl'] = media_url(photo['id'], 'photo', now)
                job = conn.execute(text('''SELECT * FROM ai_try_on.jobs WHERE session_id=:id AND owner_uid=:uid
                    AND status NOT IN ('DELETED','EXPIRED') ORDER BY created_at DESC LIMIT 1'''),
                    {'id': row['id'], 'uid': uid}).mappings().first()
                if job:
                    value['job'] = job_data(job, now)
                values.append(value)
        return response(values)

    @app.post('/api/try-on/sessions/{session_id}/upload-url')
    def upload_url(session_id: str, body: UploadInput, request: Request, uid: UID):
        require_enabled()
        now = request.app.state.clock()
        identifier = secrets.token_hex(16)
        expiry = now + timedelta(minutes=10)
        with request.app.state.engine.begin() as conn:
            lock(conn, 'owner:' + uid)
            owned(conn, 'sessions', session_id, uid, channel(request))
            pending = conn.execute(text("SELECT count(*) FROM ai_try_on.photos WHERE owner_uid=:uid AND status IN ('PENDING','UPLOADED') AND upload_expires_at>:now"),
                                   {'uid': uid, 'now': now}).scalar_one()
            if pending >= 5:
                fail('尚有未完成上傳，請先完成或刪除照片。', 429)
            conn.execute(text('''INSERT INTO ai_try_on.photos(id,session_id,owner_uid,status,declared_size,
              created_at,upload_expires_at,updated_at) VALUES (:id,:session,:uid,'PENDING',:size,:now,:expiry,:now)'''),
              {'id': identifier, 'session': session_id, 'uid': uid, 'size': body.size, 'now': now, 'expiry': expiry})
        token = signed_token(identifier, 'upload', expiry)
        base = os.environ.get('TRY_ON_PUBLIC_BASE_URL', 'http://127.0.0.1:8000').rstrip('/')
        return response({'photoId': identifier, 'method': 'PUT',
                         'uploadUrl': f'{base}/api/try-on/uploads/{identifier}?token={token}',
                         'headers': {'Content-Type': body.contentType or 'application/octet-stream'}})

    @app.put('/api/try-on/uploads/{identifier}')
    async def upload(identifier: str, request: Request, token: Annotated[str, Query(max_length=1024)]):
        require_enabled()
        # Avoid leaving bearer links in ordinary access logs.
        request.scope['query_string'] = b''
        now = request.app.state.clock()
        verify_token(token, identifier, 'upload', now)
        data = bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data) > 10 * 1024 * 1024:
                fail('照片上限為 10 MB。', 413)
        with request.app.state.engine.begin() as conn:
            photo = conn.execute(text('SELECT * FROM ai_try_on.photos WHERE id=:id'), {'id': identifier}).mappings().first()
            if not photo:
                fail('查無照片上傳。', 404)
            lock(conn, 'owner:' + photo['owner_uid'])
            photo = owned(conn, 'photos', identifier, photo['owner_uid'])
            if photo['status'] != 'PENDING' or photo['upload_expires_at'] <= now:
                fail('上傳連結已使用或過期。')
            if len(data) != photo['declared_size']:
                fail('照片大小與上傳申請不一致。', 422)
            private_write(stored_path(identifier, 'upload'), bytes(data))
            conn.execute(text("UPDATE ai_try_on.photos SET status='UPLOADED',updated_at=:now WHERE id=:id"),
                         {'id': identifier, 'now': now})
        return response({'uploaded': True})

    @app.post('/api/try-on/sessions/{session_id}/validate')
    def validate(session_id: str, body: ValidateInput, request: Request, uid: UID):
        require_enabled()
        now = request.app.state.clock()
        rejected = None
        with request.app.state.engine.begin() as conn:
            lock(conn, 'owner:' + uid)
            owned(conn, 'sessions', session_id, uid, channel(request))
            photo = owned(conn, 'photos', body.photoId, uid)
            if channel(request)=='WEBSITE' and conn.execute(text("SELECT 1 FROM ai_try_on.jobs WHERE session_id=:id AND status IN ('PROCESSING','UNKNOWN')"),{'id':session_id}).first():
                fail('任務已開始處理或結果待確認，請先查看原任務，再替換照片。')
            if photo['session_id'] != session_id:
                fail('照片不屬於這次上傳。', 422)
            if photo['status'] == 'READY':
                return response({'photoId': body.photoId, 'status': 'READY', **({'photoUrl': media_url(body.photoId, 'photo', now)} if channel(request) == 'WEBSITE' else {})})
            if photo['status'] != 'UPLOADED':
                fail('請先完成照片上傳。', 422)
            raw = stored_path(body.photoId, 'upload')
            try:
                if not raw.is_file():
                    fail('照片上傳已失效，請重新上傳。', 422)
                clean = normalize(raw.read_bytes())
            except HTTPException as exc:
                rejected = exc
                conn.execute(text("UPDATE ai_try_on.photos SET status='DELETED',updated_at=:now WHERE id=:id"),
                             {'id': body.photoId, 'now': now})
            if rejected is None:
                private_write(stored_path(body.photoId, 'photo'), clean)
                previous = conn.execute(text("SELECT id FROM ai_try_on.photos WHERE session_id=:id AND status='READY'"),
                                        {'id': session_id}).scalars().all()
                for old in previous:
                    conn.execute(text("UPDATE ai_try_on.jobs SET status='CANCELLED',message='原圖已替換，未完成任務已取消。' WHERE photo_id=:id AND status IN ('QUEUED','PROCESSING')"), {'id': old})
                    stored_path(old, 'photo').unlink(missing_ok=True)
                from app.try_on_quota import release_cancelled
                release_cancelled(conn,session_id)
                conn.execute(text("UPDATE ai_try_on.photos SET status='DELETED',updated_at=:now WHERE session_id=:id AND status='READY'"),
                             {'id': session_id, 'now': now})
                conn.execute(text("UPDATE ai_try_on.photos SET status='READY',mime_type='image/jpeg',updated_at=:now WHERE id=:id"),
                             {'id': body.photoId, 'now': now})
            raw.unlink(missing_ok=True)
        if rejected:
            raise rejected
        return response({'photoId': body.photoId, 'status': 'READY', **({'photoUrl': media_url(body.photoId, 'photo', now)} if channel(request) == 'WEBSITE' else {})})

    @app.delete('/api/try-on/sessions/{session_id}/photo')
    def delete_photo(session_id: str, request: Request, uid: UID):
        require_enabled()
        with request.app.state.engine.begin() as conn:
            lock(conn, 'owner:' + uid)
            owned(conn, 'sessions', session_id, uid, channel(request))
            if channel(request)=='WEBSITE' and conn.execute(text("SELECT 1 FROM ai_try_on.jobs WHERE session_id=:id AND status IN ('PROCESSING','UNKNOWN')"),{'id':session_id}).first():
                fail('任務已開始處理或結果待確認，請等結果確認後再刪除原圖。')
            ids = conn.execute(text('SELECT id FROM ai_try_on.photos WHERE session_id=:id'), {'id': session_id}).scalars().all()
            from app.retention import record_media_deletion
            for identifier in ids:
                record_media_deletion(uid,identifier,'photo',request.app.state.clock())
            conn.execute(text("UPDATE ai_try_on.photos SET status='DELETED',updated_at=:now WHERE session_id=:id"),
                         {'id': session_id, 'now': request.app.state.clock()})
            conn.execute(text("""UPDATE ai_try_on.jobs SET status='CANCELLED',message='原圖已刪除，未完成任務已取消。'
                WHERE session_id=:id AND status IN ('QUEUED','PROCESSING')"""), {'id': session_id})
            from app.try_on_quota import release_cancelled
            release_cancelled(conn,session_id)
            for identifier in ids:
                for kind in ('upload', 'photo'):
                    stored_path(identifier, kind).unlink(missing_ok=True)
        return response({'ok': True})

    @app.post('/api/try-on/sessions/{session_id}/generations')
    def generate(session_id: str, body: GenerationInput, request: Request, uid: UID,
                 key: Annotated[str | None, Header(alias='Idempotency-Key')] = None):
        require_enabled()
        now = request.app.state.clock()
        key = key_value(key)
        source = channel(request)
        usage_table, limit = ('mcp_daily_usage', 3) if source == 'MCP' else ('daily_usage', 5)
        fingerprint = digest({'session': session_id, **body.model_dump()})
        with request.app.state.engine.begin() as conn:
            lock(conn, 'owner:' + uid)
            previous = conn.execute(text('SELECT * FROM ai_try_on.jobs WHERE owner_uid=:uid AND request_key=:key AND source=:source'),
                                    {'uid': uid, 'key': key, 'source': source}).mappings().first()
            if previous:
                if previous['request_hash'] != fingerprint:
                    fail('同一操作識別不可用於不同搭配。')
                return response(job_data(previous, now))
            session_row = owned(conn, 'sessions', session_id, uid, channel(request))
            photo = owned(conn, 'photos', body.photoId, uid)
            garment = asset_catalog().get(body.kimonoId)
            if not body.confirmed:
                fail('請確認本次生成。', 422)
            if session_row['plan_id'] != body.planId or session_row['participant_id'] != body.participantId:
                fail('方案或旅客與照片不一致。', 422)
            if not garment or garment['gender'] != session_row['role']:
                fail('請選擇對應角色的和服。', 422)
            product_reference = None
            if garment['gender'] == 'FEMALE':
                reference_id = body.beltId or 'basic'
                variant = next((v for v in garment.get('outfitReferences', []) if v['id'] == reference_id), None)
                if not variant:
                    fail('所選和服與腰帶尚未提供搭配素材。', 422)
                if body.beltId:
                    applicable = conn.execute(text('''SELECT 1 FROM belts b JOIN plan_belts p ON p.belt_id=b.id
                      WHERE b.id=:belt AND b.is_active AND p.plan_id=:plan'''), {'belt': body.beltId, 'plan': body.planId}).first()
                    if not applicable:
                        fail('這款腰帶不適用目前方案。', 422)
                asset_path(body.kimonoId, reference_id)
                product_reference = {'id': reference_id, 'beltId': body.beltId, 'sha256': variant['sha256']}
            else:
                if body.beltId:
                    fail('男生不提供腰帶選擇。', 422)
                asset_path(body.kimonoId)
            if photo['session_id'] != session_id or photo['status'] != 'READY' or not stored_path(body.photoId, 'photo').is_file():
                fail('請重新上傳並驗證這位旅客的照片。', 422)
            if conn.execute(text("SELECT 1 FROM ai_try_on.jobs WHERE owner_uid=:uid AND source=:source AND status IN ('QUEUED','PROCESSING','UNKNOWN')"), {'uid': uid, 'source': source}).first():
                fail('已有生成任務處理中或待確認，請先查看原任務。')
            day = now.astimezone(ZoneInfo('Asia/Tokyo')).date()
            conn.execute(text(f'INSERT INTO ai_try_on.{usage_table}(owner_uid,japan_date,used) VALUES (:uid,:day,0) ON CONFLICT DO NOTHING'), {'uid': uid, 'day': day})
            used = conn.execute(text(f'SELECT used FROM ai_try_on.{usage_table} WHERE owner_uid=:uid AND japan_date=:day'),
                                {'uid': uid, 'day': day}).scalar_one()
            reserved = conn.execute(text('SELECT reserved FROM ai_try_on.daily_usage WHERE owner_uid=:uid AND japan_date=:day'),{'uid':uid,'day':day}).scalar_one() if source=='WEBSITE' else 0
            if used + reserved >= limit:
                fail('今日' + ('MCP' if source == 'MCP' else '網站') + '生成額度已用完，日本時間午夜重設。', 429)
            identifier = secrets.token_hex(16)
            conn.execute(text('''INSERT INTO ai_try_on.jobs(id,owner_uid,session_id,photo_id,kimono_id,request_key,
              request_hash,status,created_at,expires_at,source,quota_state,quota_date,product_reference) VALUES (:id,:uid,:session,:photo,:kimono,:key,:hash,'QUEUED',:now,:expires,:source,:quota_state,:quota_date,CAST(:reference AS jsonb))'''),
              {'id': identifier, 'uid': uid, 'session': session_id, 'photo': body.photoId, 'kimono': body.kimonoId,
               'key': key, 'hash': fingerprint, 'source': source, 'reference': json.dumps(product_reference) if product_reference else None, 'quota_state':'RESERVED' if source=='WEBSITE' else 'LEGACY', 'quota_date':day if source=='WEBSITE' else None, 'now': now, 'expires': next_midnight(now) if source == 'MCP' else now + timedelta(days=7)})
            increment='reserved=reserved+1' if source=='WEBSITE' else 'used=used+1'
            conn.execute(text(f'UPDATE ai_try_on.{usage_table} SET {increment} WHERE owner_uid=:uid AND japan_date=:day'),
                         {'uid': uid, 'day': day})
            value = job_data(owned(conn, 'jobs', identifier, uid, channel(request)), now)
        return response(value)

    @app.get('/api/try-on/jobs/{identifier}')
    def job(identifier: str, request: Request, uid: UID):
        require_enabled()
        with request.app.state.engine.connect() as conn:
            return response(job_data(owned(conn, 'jobs', identifier, uid, channel(request)), request.app.state.clock()))

    @app.get('/api/try-on/generations')
    def generations(request: Request, uid: UID):
        require_enabled()
        with request.app.state.engine.connect() as conn:
            rows = conn.execute(text("""SELECT jobs.*, sessions.participant_id, sessions.plan_id
                FROM ai_try_on.jobs AS jobs JOIN ai_try_on.sessions AS sessions
                  ON sessions.id=jobs.session_id AND sessions.owner_uid=jobs.owner_uid
                WHERE jobs.owner_uid=:uid AND jobs.source=:source AND jobs.status<>'DELETED'
                ORDER BY jobs.created_at DESC LIMIT 100"""), {'uid': uid, 'source': channel(request)}).mappings()
            return response([job_data(row, request.app.state.clock()) for row in rows])

    @app.delete('/api/try-on/generations/{identifier}')
    def delete_generation(identifier: str, request: Request, uid: UID):
        require_enabled()
        with request.app.state.engine.begin() as conn:
            lock(conn, 'owner:' + uid)
            row = owned(conn, 'jobs', identifier, uid, channel(request))
            if row['status']=='PROCESSING' and channel(request)=='WEBSITE':
                fail('生成已開始，請等結果確認後再移除。')
            if row['status'] == 'UNKNOWN':
                fail('此任務仍待確認，請聯絡管理員處理；暫不移除待確認紀錄。')
            from app.retention import record_media_deletion
            record_media_deletion(uid,identifier,'result',request.app.state.clock())
            conn.execute(text("UPDATE ai_try_on.jobs SET status='DELETED',message='已刪除生成圖。' WHERE id=:id"), {'id': identifier})
            from app.try_on_quota import settle
            settle(conn,row,'RELEASED')
            stored_path(identifier, 'result').unlink(missing_ok=True)
        return response({'ok': True})

    @app.get('/api/account/generation-usage')
    def usage(request: Request, uid: UID):
        require_enabled()
        now = request.app.state.clock()
        day = now.astimezone(ZoneInfo('Asia/Tokyo')).date()
        with request.app.state.engine.connect() as conn:
            website=conn.execute(text('SELECT used,reserved FROM ai_try_on.daily_usage WHERE owner_uid=:uid AND japan_date=:day'),{'uid':uid,'day':day}).mappings().first()
            used=website['used'] if website else 0
            reserved=website['reserved'] if website else 0
            has_mcp = conn.execute(text("SELECT to_regclass('ai_try_on.mcp_daily_usage')")).scalar()
            mcp_used = (conn.execute(text('SELECT used FROM ai_try_on.mcp_daily_usage WHERE owner_uid=:uid AND japan_date=:day'), {'uid': uid, 'day': day}).scalar_one_or_none() or 0) if has_mcp else 0
        return response({'website': {'used': used, 'reserved': reserved, 'remaining': max(0, 5 - used - reserved), 'limit': 5}, 'mcp': {'used': mcp_used, 'remaining': max(0, 3 - mcp_used), 'limit': 3}, 'timezone': 'Asia/Tokyo', 'date': day.isoformat()})

    @app.get('/api/try-on/media/{kind}/{identifier}')
    def media(kind: Literal['photo', 'result'], identifier: str, request: Request,
              token: Annotated[str, Query(max_length=1024)]):
        require_enabled()
        request.scope['query_string'] = b''
        now = request.app.state.clock()
        verify_token(token, identifier, kind, now)
        table = 'photos' if kind == 'photo' else 'jobs'
        with request.app.state.engine.connect() as conn:
            row = conn.execute(text(f'SELECT * FROM ai_try_on.{table} WHERE id=:id'), {'id': identifier}).mappings().first()
            if not row or row['status'] != ('READY' if kind == 'photo' else 'SUCCEEDED'):
                fail('圖片已刪除或不可使用。', 404)
            if kind == 'result' and row['expires_at'] <= now:
                fail('生成圖已到期。', 410)
            if conn.execute(text('SELECT 1 FROM account_deletions WHERE uid=:uid'), {'uid': row['owner_uid']}).first():
                fail('圖片不可使用。', 404)
            path = stored_path(identifier, kind)
            if not path.is_file():
                fail('圖片已刪除或到期。', 404)
            return FileResponse(path, media_type=row['mime_type'], headers={
                'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff'})

    for path, methods, handler in [
        ('sessions', ['POST'], session), ('sessions', ['GET'], sessions),
        ('sessions/{session_id}/upload-url', ['POST'], upload_url),
        ('sessions/{session_id}/validate', ['POST'], validate),
        ('sessions/{session_id}/photo', ['DELETE'], delete_photo),
        ('sessions/{session_id}/generations', ['POST'], generate),
        ('jobs/{identifier}', ['GET'], job),
        ('generations/{identifier}', ['DELETE'], delete_generation),
        ('generation-usage', ['GET'], usage),
    ]:
        app.add_api_route('/api/mcp/' + path, handler, methods=methods)
