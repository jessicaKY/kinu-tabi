"""Durable queue worker: claim once, never re-send an uncertain Google call."""
from datetime import datetime, timedelta, timezone
import time
import hashlib

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from app.try_on_quota import settle

from app.booking import lock
from app.database import get_engine
from app.try_on_images import asset_path, directory, normalize, private_write, stored_path, validate_result
from app.virtual_try_on import TryOnConfig, TryOnError, VirtualTryOn
from app.try_on_storage import erase_member
from app.try_on import next_midnight


def sweep(engine, now):
    with engine.begin() as conn:
        # Expiry is enforced on reads even if this worker is unavailable.
        rows = conn.execute(text("""SELECT id,owner_uid FROM ai_try_on.jobs WHERE status='SUCCEEDED'
            AND expires_at<=:now LIMIT 100"""), {'now': now}).mappings().all()
        for row in rows:
            lock(conn, 'owner:' + row['owner_uid'], allow_deleted=True)
            conn.execute(text("UPDATE ai_try_on.jobs SET status='EXPIRED',message='生成圖已超過七天保存期限。' WHERE id=:id AND expires_at<=:now AND status='SUCCEEDED'"),
                         {'id': row['id'], 'now': now})
            stored_path(row['id'], 'result').unlink(missing_ok=True)
        rows = conn.execute(text("SELECT id,owner_uid FROM ai_try_on.photos WHERE status IN ('PENDING','UPLOADED') AND upload_expires_at<=:now LIMIT 100"), {'now': now}).mappings().all()
        for row in rows:
            lock(conn, 'owner:' + row['owner_uid'], allow_deleted=True)
            conn.execute(text("UPDATE ai_try_on.photos SET status='DELETED',updated_at=:now WHERE id=:id AND status IN ('PENDING','UPLOADED')"),
                         {'id': row['id'], 'now': now})
            stored_path(row['id'], 'upload').unlink(missing_ok=True)
        conn.execute(text("""UPDATE ai_try_on.jobs SET status='UNKNOWN',error_code='WORKER_INTERRUPTED',
            message='生成程序中斷，供應商結果待確認；不會自動重送。'
            WHERE status='PROCESSING' AND started_at<:cutoff"""), {'cutoff': now - timedelta(minutes=10)})
        deleted = conn.execute(text('SELECT uid FROM account_deletions')).scalars().all()
        for uid in deleted:
            lock(conn, 'owner:' + uid, allow_deleted=True)
            erase_member(conn, uid)


def run_one(engine, provider, clock=lambda: datetime.now(timezone.utc), editor=None):
    now = clock()
    with engine.begin() as conn:
        job = conn.execute(text("""UPDATE ai_try_on.jobs SET status='PROCESSING',started_at=:now
          WHERE id=(SELECT id FROM ai_try_on.jobs WHERE status='QUEUED'
            ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *"""), {'now': now}).mappings().first()
        if not job:
            return False
        job = dict(job)
    result_path = None
    provider_called=False
    received=False
    try:
        result_path = stored_path(job['id'], 'result')
        with engine.begin() as conn:
            lock(conn, 'owner:' + job['owner_uid'])
            current = conn.execute(text('SELECT status FROM ai_try_on.jobs WHERE id=:id'), {'id': job['id']}).scalar_one_or_none()
            if current != 'PROCESSING':
                return True
            photo = conn.execute(text('SELECT status FROM ai_try_on.photos WHERE id=:id'), {'id': job['photo_id']}).scalar_one_or_none()
            if photo != 'READY':
                raise TryOnError('SOURCE_DELETED', '原圖已刪除或替換，請重新上傳。')
            edit = job.get('edit_reference')
            if edit:
                from app.try_on_edits import reference_path, enabled
                if not enabled():
                    raise TryOnError('EDIT_DISABLED', '圖片編輯暫停，未送出生成。')
                parent = conn.execute(text("SELECT * FROM ai_try_on.jobs WHERE id=:id AND owner_uid=:uid"),
                    {'id': edit['parentJobId'], 'uid': job['owner_uid']}).mappings().first()
                if not parent or parent['status'] != 'SUCCEEDED' or parent['expires_at'] <= clock():
                    raise TryOnError('SOURCE_DELETED', '來源生成圖已刪除或到期。')
                person = stored_path(parent['id'], 'result').read_bytes()
                reference, path = reference_path(edit['id'])
                if reference['sha256'] != edit['sha256'] or hashlib.sha256(person).hexdigest() != edit['sourceSha256']:
                    raise TryOnError('REFERENCE_CHANGED', '來源或編輯素材已變更，未送出生成。')
                garment = normalize(path.read_bytes())
            else:
                person = stored_path(job['photo_id'], 'photo').read_bytes()
                reference = job.get('product_reference')
                garment_bytes = asset_path(job['kimono_id'], reference['id'] if reference else None).read_bytes()
                if reference and hashlib.sha256(garment_bytes).hexdigest() != reference['sha256']:
                    raise TryOnError('REFERENCE_CHANGED', '搭配素材已變更，未送出生成，請重新確認。')
                garment = normalize(garment_bytes)
        # Construct/authenticate before marking a potentially billable call.
        if edit and editor is None:
            from app.image_edit import ImageEditor
            editor = ImageEditor()
        provider_called=True
        image = (editor.edit(person, garment, edit['kind'], scene_instruction=reference.get('compositionPrompt'))
                 if edit and edit['kind'] == 'SCENE' else
                 editor.edit(person, garment, edit['kind']) if edit else provider.generate(person, garment))
        received=True
        validate_result(image.content, image.mime_type)
        with engine.begin() as conn:
            lock(conn, 'owner:' + job['owner_uid'])
            current = conn.execute(text('SELECT status FROM ai_try_on.jobs WHERE id=:id FOR UPDATE'), {'id': job['id']}).scalar_one_or_none()
            if current not in ('PROCESSING','UNKNOWN'):
                settle(conn,job,'RELEASED')
                return True
            if edit:
                valid_parent = conn.execute(text("SELECT 1 FROM ai_try_on.jobs WHERE id=:id AND owner_uid=:uid AND status='SUCCEEDED' AND expires_at>:now"),
                    {'id': edit['parentJobId'], 'uid': job['owner_uid'], 'now': clock()}).first()
                if not valid_parent:
                    raise TryOnError('SOURCE_DELETED', '來源生成圖已刪除或到期，未保存編輯結果。')
            private_write(result_path, image.content)
            completed = clock()
            conn.execute(text("""UPDATE ai_try_on.jobs SET status='SUCCEEDED',completed_at=:now,
                expires_at=:expires,mime_type=:mime,message=NULL WHERE id=:id"""),
                {'id': job['id'], 'now': completed, 'expires': next_midnight(completed) if job.get('source') == 'MCP' else completed + timedelta(days=7), 'mime': image.mime_type})
            settle(conn,job,'CHARGED')
    except Exception as exc:
        unknown = (isinstance(exc, TryOnError) and exc.outcome_unknown) or isinstance(exc,SQLAlchemyError) or (provider_called and not received and not isinstance(exc,TryOnError))
        # Once a result is received, a local decode/write failure must not cause
        # an automatic repeat either; this record remains a terminal failure.
        code = exc.code if isinstance(exc, TryOnError) else 'SOURCE_OR_RESULT_ERROR'
        message = str(exc) if isinstance(exc, TryOnError) else '照片或結果處理失敗，請查看任務後再操作。'
        with engine.begin() as conn:
            lock(conn,'owner:'+job['owner_uid'],allow_deleted=True)
            current=conn.execute(text('SELECT status FROM ai_try_on.jobs WHERE id=:id FOR UPDATE'),{'id':job['id']}).scalar_one_or_none()
            if current=='SUCCEEDED':
                return True
            conn.execute(text("""UPDATE ai_try_on.jobs SET status=:status,error_code=:code,message=:message,
                completed_at=:now WHERE id=:id AND status IN ('PROCESSING','UNKNOWN')"""),
                {'id': job['id'], 'status': 'UNKNOWN' if unknown else 'FAILED', 'code': code,
                 'message': message, 'now': clock()})
            if not unknown:
                settle(conn,job,'RELEASED')
        if not unknown and result_path is not None:
            result_path.unlink(missing_ok=True)
    return True


def main():
    engine = get_engine()
    provider = VirtualTryOn(TryOnConfig.from_environment())
    from app.cd_worker_fence import FileFence
    gate = FileFence.from_environment('try-on-worker')
    while True:
        with gate.cycle() as allowed:
            if not allowed:
                time.sleep(1)
                continue
            try:
                sweep(engine, datetime.now(timezone.utc))
                worked = run_one(engine, provider)
            except Exception as exc:
                print('Try-On worker deferred: ' + type(exc).__name__, flush=True)
                worked = False
        time.sleep(1 if worked else 3)


if __name__ == '__main__':
    main()
