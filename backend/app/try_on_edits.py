"""Member-owned secondary edits, sharing website quota and durable queue."""
import hashlib
import json
import os
from pathlib import Path
import secrets
from datetime import timedelta
from typing import Annotated
from zoneinfo import ZoneInfo
from fastapi import Depends, Header, Request
from fastapi.responses import FileResponse
from pydantic import StrictBool
from sqlalchemy import text
from app.booking import Model, Id, fail, digest, key_value, lock
from app.mcp_identity import try_on_member
from app.try_on import owned, job_data, require_enabled
from app.try_on_images import stored_path, asset_catalog


def asset_root():
    return Path(os.environ.get('IMAGE_EDIT_ASSET_DIRECTORY', '/app/data/try-on-edit-assets'))


def catalog():
    try:
        return json.loads((asset_root() / 'manifest.json').read_text())
    except (OSError, ValueError):
        return []


def reference_path(identifier):
    row = next((r for r in catalog() if r['id'] == identifier), None)
    if not row:
        fail('查無編輯素材。', 422)
    path = (asset_root() / row['file']).resolve()
    if path.parent != asset_root().resolve() or not path.is_file():
        fail('編輯素材暫時無法讀取。', 503)
    if hashlib.sha256(path.read_bytes()).hexdigest() != row['sha256']:
        fail('編輯素材校驗失敗，未送出生成。', 503)
    return row, path


def enabled():
    return os.environ.get('IMAGE_EDIT_ENABLED') == 'true'


class SceneInput(Model):
    sceneId: Id
    confirmed: StrictBool


class BeltInput(Model):
    beltId: Id | None = None
    confirmed: StrictBool


def install(app):
    from app.main import response
    UID = Annotated[str, Depends(try_on_member)]

    @app.get('/api/try-on/edit-options')
    def options():
        require_enabled()
        return response({'enabled': enabled(), 'assets': [
            {k: r[k] for k in ('id', 'kind', 'name', 'sha256')} |
            {'imageUrl': '/api/try-on/edit-assets/' + r['id']}
            for r in catalog()]})

    @app.get('/api/try-on/edit-assets/{identifier}')
    def image(identifier: str):
        require_enabled()
        _, path = reference_path(identifier)
        return FileResponse(path, headers={'X-Content-Type-Options': 'nosniff'})

    def enqueue(identifier, body, kind, request, uid, key):
        require_enabled()
        now = request.app.state.clock()
        key = key_value(key)
        fingerprint = digest({'parent': identifier, 'kind': kind, **body.model_dump()})
        with request.app.state.engine.begin() as conn:
            lock(conn, 'owner:' + uid)
            previous = conn.execute(text("SELECT * FROM ai_try_on.jobs WHERE owner_uid=:uid AND request_key=:key AND source='WEBSITE'"),
                {'uid': uid, 'key': key}).mappings().first()
            if previous:
                if previous['request_hash'] != fingerprint:
                    fail('同一操作識別不可用於不同編輯。')
                return response(job_data(previous, now))
            if not enabled():
                fail('場景與獨立腰帶編輯尚待付費實測驗收，暫未開放。', 503)
            if not body.confirmed:
                fail('請確認本次生成。', 422)
            parent = owned(conn, 'jobs', identifier, uid, 'WEBSITE')
            if parent['status'] != 'SUCCEEDED' or parent['expires_at'] <= now or not stored_path(identifier, 'result').is_file():
                fail('請選擇本人尚未到期的成功生成圖。', 422)
            photo = owned(conn, 'photos', parent['photo_id'], uid)
            if photo['status'] != 'READY':
                fail('原圖已刪除或替換，請重新上傳。', 422)
            session = owned(conn, 'sessions', parent['session_id'], uid, 'WEBSITE')
            product = parent['product_reference']
            reference_id = body.sceneId if kind == 'SCENE' else body.beltId or 'basic-' + parent['kimono_id']
            reference, path = reference_path(reference_id)
            if reference['kind'] != kind:
                fail('編輯素材種類不符。', 422)
            if kind == 'BELT':
                if session['role'] != 'FEMALE':
                    fail('只有女生可獨立更換腰帶。', 422)
                if (product or {}).get('beltId') == body.beltId:
                    fail('腰帶未變更，不必重新生成。', 422)
                if body.beltId and not conn.execute(text('''SELECT 1 FROM belts b JOIN plan_belts p ON p.belt_id=b.id
                    WHERE b.id=:belt AND b.is_active AND p.plan_id=:plan'''), {'belt': body.beltId, 'plan': session['plan_id']}).first():
                    fail('這款腰帶不適用目前方案。', 422)
                variant = next((v for v in asset_catalog().get(parent['kimono_id'], {}).get('outfitReferences', [])
                    if v['id'] == (body.beltId or 'basic')), None)
                if not variant:
                    fail('所選搭配未提供素材。', 422)
                product = {'id': variant['id'], 'beltId': body.beltId, 'sha256': variant['sha256']}
            if conn.execute(text("SELECT 1 FROM ai_try_on.jobs WHERE owner_uid=:uid AND source='WEBSITE' AND status IN ('QUEUED','PROCESSING','UNKNOWN')"), {'uid': uid}).first():
                fail('已有生成任務處理中或待確認，請先查看原任務。')
            day = now.astimezone(ZoneInfo('Asia/Tokyo')).date()
            conn.execute(text('INSERT INTO ai_try_on.daily_usage(owner_uid,japan_date,used) VALUES (:uid,:day,0) ON CONFLICT DO NOTHING'), {'uid': uid, 'day': day})
            quota = conn.execute(text('SELECT used,reserved FROM ai_try_on.daily_usage WHERE owner_uid=:uid AND japan_date=:day FOR UPDATE'), {'uid': uid, 'day': day}).mappings().one()
            if quota['used'] + quota['reserved'] >= 5:
                fail('今日網站生成額度已用完，日本時間午夜重設。', 429)
            edit = {'kind': kind, 'parentJobId': identifier, 'id': reference_id, 'sha256': reference['sha256'],
                'sourceSha256': hashlib.sha256(stored_path(identifier, 'result').read_bytes()).hexdigest(),
                'sceneId': body.sceneId if kind == 'SCENE' else (parent.get('edit_reference') or {}).get('sceneId')}
            new_id = secrets.token_hex(16)
            conn.execute(text('''INSERT INTO ai_try_on.jobs(id,owner_uid,session_id,photo_id,kimono_id,request_key,request_hash,status,
                created_at,expires_at,source,quota_state,quota_date,product_reference,edit_reference)
                VALUES (:id,:uid,:session,:photo,:kimono,:key,:hash,'QUEUED',:now,:expires,'WEBSITE','RESERVED',:day,
                CAST(:product AS jsonb),CAST(:edit AS jsonb))'''), {'id': new_id, 'uid': uid, 'session': parent['session_id'],
                    'photo': parent['photo_id'], 'kimono': parent['kimono_id'], 'key': key, 'hash': fingerprint,
                    'now': now, 'expires': now + timedelta(days=7), 'day': day,
                    'product': json.dumps(product) if product else None, 'edit': json.dumps(edit)})
            conn.execute(text('UPDATE ai_try_on.daily_usage SET reserved=reserved+1 WHERE owner_uid=:uid AND japan_date=:day'), {'uid': uid, 'day': day})
            return response(job_data(owned(conn, 'jobs', new_id, uid), now))

    @app.post('/api/try-on/jobs/{identifier}/scene-generations')
    def scene(identifier: str, body: SceneInput, request: Request, uid: UID,
              key: Annotated[str | None, Header(alias='Idempotency-Key')] = None):
        return enqueue(identifier, body, 'SCENE', request, uid, key)

    @app.post('/api/try-on/jobs/{identifier}/belt-generations')
    def belt(identifier: str, body: BeltInput, request: Request, uid: UID,
             key: Annotated[str | None, Header(alias='Idempotency-Key')] = None):
        return enqueue(identifier, body, 'BELT', request, uid, key)
