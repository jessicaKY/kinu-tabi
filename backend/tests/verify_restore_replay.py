"""Synthetic media + real pg_dump/pg_restore replay; isolated databases only."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import text

from app.database import get_engine
from app.accounts import purge
from app.retention import apply_deletions, directory, record_deletion
from app.try_on_storage import stored_path

NOW = datetime.fromisoformat('2026-10-25T00:00:00+09:00')
DELETED = 'step7-deleted-fixture'
CONTROL = 'step7-surviving-fixture'
MEDIA = 'step7-media-fixture'
CHECKS = []


def selected_reference():
    from app.try_on_images import asset_catalog
    kimono = asset_catalog()['kimono-female-202610-f2']
    variant = next(v for v in kimono['outfitReferences'] if v['id'] == 'belt-mauve-202610-f3')
    return {'id': variant['id'], 'beltId': variant['beltId'], 'sha256': variant['sha256']}


def identifier(label):
    return uuid5(NAMESPACE_URL, 'kinu-step7-fixture:' + label).hex


def ok(label, condition):
    if not condition:
        raise AssertionError(label)
    CHECKS.append(label)


def image_bytes():
    out = BytesIO()
    Image.new('RGB', (256, 256), (120, 140, 160)).save(out, format='PNG')
    return out.getvalue()


def add_job(conn, uid, label, source='WEBSITE', expires=None):
    session = identifier(uid + '-session')
    photo = identifier(uid + '-photo')
    job = identifier(uid + '-' + label)
    conn.execute(text('''INSERT INTO ai_try_on.jobs
        (id,owner_uid,session_id,photo_id,kimono_id,request_key,request_hash,status,
         created_at,completed_at,expires_at,mime_type,source)
        VALUES (:id,:uid,:session,:photo,'synthetic-kimono',:id,:id,'SUCCEEDED',
                :now,:now,:expires,'image/png',:source)'''),
        dict(id=job, uid=uid, session=session, photo=photo, now=NOW,
             expires=expires or NOW + timedelta(days=7), source=source))
    stored_path(job, 'result').write_bytes(image_bytes())
    return job


def seed(engine):
    with engine.begin() as conn:
        ok('fixture database is empty', conn.execute(text('SELECT count(*) FROM member_profiles')).scalar_one() == 0)
        for uid in (DELETED, CONTROL, MEDIA):
            session, photo = identifier(uid + '-session'), identifier(uid + '-photo')
            conn.execute(text('INSERT INTO member_profiles VALUES (:uid,:email,true,:now,:now)'),
                         dict(uid=uid, email=uid + '@example.invalid', now=NOW))
            conn.execute(text('''INSERT INTO ai_try_on.sessions
                (id,owner_uid,plan_id,participant_id,role,consent_version,created_at)
                VALUES (:id,:uid,'synthetic-plan','guest','MALE','synthetic-consent',:now)'''),
                         dict(id=session, uid=uid, now=NOW))
            conn.execute(text('''INSERT INTO ai_try_on.photos
                (id,session_id,owner_uid,status,declared_size,created_at,upload_expires_at,mime_type,updated_at)
                VALUES (:id,:session,:uid,'READY',:size,:now,:expires,'image/png',:now)'''),
                         dict(id=photo, session=session, uid=uid, size=len(image_bytes()), now=NOW,
                              expires=NOW + timedelta(hours=1)))
            conn.execute(text('''INSERT INTO ai_try_on.mcp_tokens
                (owner_uid,token_hash,created_at,expires_at) VALUES (:uid,:hash,:now,:expires)'''),
                         dict(uid=uid, hash=hashlib.sha256(uid.encode()).hexdigest(), now=NOW,
                              expires=NOW + timedelta(days=90)))
            conn.execute(text('INSERT INTO ai_try_on.daily_usage(owner_uid,japan_date,used) VALUES (:uid,:date,1)'),
                         dict(uid=uid, date=NOW.date()))
            conn.execute(text('INSERT INTO ai_try_on.mcp_daily_usage(owner_uid,japan_date,used) VALUES (:uid,:date,1)'),
                         dict(uid=uid, date=NOW.date()))
            stored_path(photo, 'photo').write_bytes(image_bytes())
            stored_path(photo, 'upload').write_bytes(image_bytes())
            add_job(conn, uid, 'kept-result')
        conn.execute(text('''UPDATE ai_try_on.jobs SET kimono_id=:kimono,
            product_reference=CAST(:reference AS jsonb) WHERE id=:id'''),
            dict(kimono='kimono-female-202610-f2', reference=json.dumps(selected_reference()),
                 id=identifier(CONTROL + '-kept-result')))
        ok('latest schema accepts immutable selected-outfit provenance',
           conn.execute(text('SELECT version_num FROM alembic_version')).scalar_one() == '0019_image_edits')
    ok('only artificial solid-color images were created', all(p.read_bytes() == image_bytes()
       for p in stored_path(identifier(CONTROL + '-photo'), 'photo').parent.iterdir()))
    with media_client(engine) as client:
        photo=identifier(MEDIA+'-photo');job=identifier(MEDIA+'-kept-result')
        from app.try_on import signed_token
        url='/api/try-on/media/photo/'+photo+'?token='+signed_token(photo,'photo',NOW+timedelta(minutes=5))
        res=client.get(url)
        ok('signed private photo reads byte-identically',res.status_code==200 and res.content==image_bytes())
        ok('private media is never cached',res.headers.get('cache-control')=='no-store')
        ok('private media prevents referrer and MIME sniffing',res.headers.get('referrer-policy')=='no-referrer' and res.headers.get('x-content-type-options')=='nosniff')
        ok('unsigned photo access rejected',client.get('/api/try-on/media/photo/'+photo+'?token=invalid').status_code==403)
        expired='/api/try-on/media/photo/'+photo+'?token='+signed_token(photo,'photo',NOW)
        ok('short signed URL expires at the exact boundary',client.get(expired).status_code==403)
        ok('other member cannot read result metadata',client.get('/api/try-on/jobs/'+job,headers={'Authorization':'Bearer '+CONTROL}).status_code==404)
        ok('other member cannot delete photo',client.delete('/api/try-on/sessions/'+identifier(MEDIA+'-session')+'/photo',headers={'Authorization':'Bearer '+CONTROL}).status_code==404)
        ok('other member cannot delete result',client.delete('/api/try-on/generations/'+job,headers={'Authorization':'Bearer '+CONTROL}).status_code==404)


@contextmanager
def media_client(engine):
    from app.main import create_app
    from app.try_on import install
    with patch.dict(os.environ,{'TRY_ON_MEDIA_SECRET':'step7-synthetic-media-signing-secret-never-used-in-production'}),patch('app.try_on.require_enabled'),patch('app.virtual_try_on.VirtualTryOn.generate',side_effect=AssertionError('Google calls forbidden')):
        app=create_app(engine,lambda:NOW,lambda token:{'sub':token,'email':token+'@example.invalid','email_verified':True})
        if not any(getattr(route,'path',None)=='/api/try-on/media/{kind}/{identifier}' for route in app.routes):install(app)
        with TestClient(app) as client:yield client


def delete(engine):
    record_deletion(DELETED, 'KD-step7-synthetic', 'COMPLETED', NOW)
    with engine.begin() as conn:
        conn.execute(text('''INSERT INTO account_deletions
            (uid,id,status,requested_at,backup_deadline)
            VALUES (:uid,'KD-step7-synthetic','COMPLETED',:now,:deadline)'''),
            dict(uid=DELETED, now=NOW, deadline=NOW + timedelta(days=10)))
        purge(conn, DELETED, NOW)
    ok('latest deletion journal exists outside the database dump', (directory() / 'deletions.ndjson').is_file())
    ok('post-backup deletion removed the original artificial photo',
       not stored_path(identifier(DELETED + '-photo'), 'photo').exists())
    with media_client(engine) as client:
        headers={'Authorization':'Bearer '+MEDIA}
        ok('owner can delete individual photo',client.delete('/api/try-on/sessions/'+identifier(MEDIA+'-session')+'/photo',headers=headers).status_code==200)
        ok('owner can delete individual generated result',client.delete('/api/try-on/generations/'+identifier(MEDIA+'-kept-result'),headers=headers).status_code==200)
    ok('individual deletion journal is durable outside the dump',(directory()/'media-deletions.ndjson').is_file())


def verify(engine):
    with engine.connect() as conn:
        row = conn.execute(text('SELECT kimono_id,product_reference FROM ai_try_on.jobs WHERE id=:id'),
                           dict(id=identifier(CONTROL + '-kept-result'))).mappings().one()
        ok('selected kimono, belt and asset digest survive pg_dump and pg_restore',
           row['kimono_id'] == 'kimono-female-202610-f2' and row['product_reference'] == selected_reference())
        from app.try_on_images import asset_path
        reference = row['product_reference']
        ok('restored selected-outfit provenance resolves the unchanged existing PNG',
           hashlib.sha256(asset_path(row['kimono_id'], reference['id']).read_bytes()).hexdigest() == reference['sha256'])
        ok('real pg_restore initially contains the old deleted member', bool(conn.execute(
            text('SELECT 1 FROM member_profiles WHERE uid=:uid'), dict(uid=DELETED)).first()))
        ok('old dump predates the external deletion journal', conn.execute(
            text('SELECT count(*) FROM account_deletions')).scalar_one() == 0)
    ok('old media snapshot also initially contains the deleted photo',
       stored_path(identifier(DELETED + '-photo'), 'photo').exists())
    control = stored_path(identifier(CONTROL + '-photo'), 'photo')
    control_digest = hashlib.sha256(control.read_bytes()).hexdigest()
    ok('latest account and individual media deletions applied to restored database', apply_deletions(engine) == 3)
    ok('deletion replay is idempotent', apply_deletions(engine) == 3)
    with engine.connect() as conn:
        ok('surviving selected-outfit provenance remains unchanged after deletion replay',
           conn.execute(text('SELECT product_reference FROM ai_try_on.jobs WHERE id=:id'),
                        dict(id=identifier(CONTROL + '-kept-result'))).scalar_one() == selected_reference())
        for table in ('member_profiles', 'ai_try_on.sessions', 'ai_try_on.photos', 'ai_try_on.jobs',
                      'ai_try_on.mcp_tokens', 'ai_try_on.daily_usage', 'ai_try_on.mcp_daily_usage'):
            column = 'uid' if table == 'member_profiles' else 'owner_uid'
            ok('deleted identity removed from ' + table, conn.execute(text(
                f'SELECT count(*) FROM {table} WHERE {column}=:uid'), dict(uid=DELETED)).scalar_one() == 0)
        ok('surviving member remains', bool(conn.execute(text(
            'SELECT 1 FROM member_profiles WHERE uid=:uid'), dict(uid=CONTROL)).first()))
    for kind in ('photo', 'upload'):
        ok('restored deleted-member ' + kind + ' erased',
           not stored_path(identifier(DELETED + '-photo'), kind).exists())
    ok('restored generated image erased', not stored_path(identifier(DELETED + '-kept-result'), 'result').exists())
    ok('surviving photo content is unchanged', hashlib.sha256(control.read_bytes()).hexdigest() == control_digest)
    with engine.connect() as conn:
        ok('individual photo stays deleted after real restore',conn.execute(text('SELECT status FROM ai_try_on.photos WHERE id=:id'),dict(id=identifier(MEDIA+'-photo'))).scalar_one()=='DELETED')
        ok('individual result stays deleted after real restore',conn.execute(text('SELECT status FROM ai_try_on.jobs WHERE id=:id'),dict(id=identifier(MEDIA+'-kept-result'))).scalar_one()=='DELETED')
        ok('individual media deletion preserves member account',bool(conn.execute(text('SELECT 1 FROM member_profiles WHERE uid=:uid'),dict(uid=MEDIA)).first()))
    ok('individually deleted photo file does not revive',not stored_path(identifier(MEDIA+'-photo'),'photo').exists())
    ok('individually deleted result file does not revive',not stored_path(identifier(MEDIA+'-kept-result'),'result').exists())
    with media_client(engine) as client:
        from app.try_on import signed_token
        for kind,item in [('photo',identifier(MEDIA+'-photo')),('result',identifier(MEDIA+'-kept-result'))]:
            ok('restored deleted '+kind+' cannot be read even with fresh signed URL',client.get('/api/try-on/media/'+kind+'/'+item+'?token='+signed_token(item,kind,NOW+timedelta(minutes=5))).status_code==404)
    from app.main import create_app
    app = create_app(engine, lambda: NOW, lambda token: {
        'sub': token, 'email': token + '@example.invalid', 'email_verified': True})
    with TestClient(app) as client:
        ok('restored deleted identity cannot access member API', client.get('/api/account',
           headers={'Authorization': 'Bearer ' + DELETED}).status_code == 403)
        ok('surviving identity retains account access', client.get('/api/account',
           headers={'Authorization': 'Bearer ' + CONTROL}).status_code == 200)
    journal = directory() / 'deletions.ndjson'
    original = journal.read_bytes()
    try:
        with journal.open('a') as out:
            out.write('{"uid":"step7-invalid","status":"INVALID"}\n')
        try:
            apply_deletions(engine)
        except RuntimeError:
            ok('corrupt deletion journal blocks replay rather than serving restored data', True)
        else:
            raise AssertionError('corrupt deletion journal accepted')
    finally:
        journal.write_bytes(original)
    media_journal=directory()/'media-deletions.ndjson'
    media_original=media_journal.read_bytes()
    try:
        with media_journal.open('a') as out:
            out.write('{"uid":"step7-invalid","id":"../../outside","kind":"photo"}\n')
        try:apply_deletions(engine)
        except RuntimeError:ok('malformed media deletion journal fails closed',True)
        else:raise AssertionError('invalid media deletion accepted')
    finally:
        media_journal.write_bytes(media_original)
    journal.rename(journal.with_suffix('.held'))
    try:
        ok('individual media replay also works without an account deletion journal',apply_deletions(engine)==2)
    finally:
        journal.with_suffix('.held').rename(journal)
    with engine.begin() as conn:
        website = add_job(conn, CONTROL, 'expired-website', expires=NOW)
        mcp = add_job(conn, CONTROL, 'expired-mcp', source='MCP', expires=NOW)
        future = add_job(conn, CONTROL, 'future-mcp', source='MCP', expires=NOW + timedelta(days=1))
    from app.try_on_worker import sweep
    with patch('app.virtual_try_on.VirtualTryOn.generate', side_effect=AssertionError('Google calls forbidden')):
        sweep(engine, NOW)
    for job in (website, mcp):
        ok('expired result file cleaned: ' + ('website' if job == website else 'MCP'),
           not stored_path(job, 'result').exists())
        with engine.connect() as conn:
            ok('expired generation becomes unreadable: ' + job[:8], conn.execute(text(
                'SELECT status FROM ai_try_on.jobs WHERE id=:id'), dict(id=job)).scalar_one() == 'EXPIRED')
    ok('unexpired MCP result remains', stored_path(future, 'result').exists())
    ok('original photo survives result expiry', control.exists())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('phase', choices=('seed', 'delete', 'verify'))
    args = parser.parse_args()
    if not os.environ.get('RETENTION_DIRECTORY', '').startswith('/step7-private/') or not os.environ.get('TRY_ON_DIRECTORY', '').startswith('/step7-private/'):
        raise RuntimeError('Dedicated artificial media and journal directories required')
    engine = get_engine()
    with engine.connect() as conn:
        name = conn.execute(text('SELECT current_database()')).scalar_one()
        if not name.startswith('kinu_step7_') or not name.endswith('_restore_replay_check'):
            raise RuntimeError('Isolated restore database required')
    globals()[args.phase](engine)
    print(json.dumps(dict(phase=args.phase, checksPassed=len(CHECKS), checks=CHECKS,
                         externalCalls=0, realMemberData=False), ensure_ascii=False))


if __name__ == '__main__':
    main()
