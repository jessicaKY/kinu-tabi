"""Managed backup retention and deletion journal kept outside PostgreSQL restores."""
from datetime import datetime,timedelta,timezone
import fcntl
import json
import os
from pathlib import Path
from sqlalchemy import text


def directory():return Path(os.environ.get('RETENTION_DIRECTORY','/app/data/retention'))


def record_deletion(uid,identifier,status,now):
    root=directory();root.mkdir(parents=True,exist_ok=True);root.chmod(0o700)
    record={'uid':uid,'id':identifier,'status':status,'requestedAt':now.isoformat()}
    descriptor=os.open(root/'deletions.ndjson',os.O_WRONLY|os.O_CREAT|os.O_APPEND,0o600)
    with os.fdopen(descriptor,'a') as output:
        fcntl.flock(output,fcntl.LOCK_EX)
        output.write(json.dumps(record,separators=(',',':'))+'\n');output.flush();os.fsync(output.fileno())


def apply_deletions(engine):
    path=directory()/'deletions.ndjson'
    records={}
    if path.exists():
        with path.open() as source:
            fcntl.flock(source,fcntl.LOCK_SH)
            for line in source:
                if not line.strip():continue
                row=json.loads(line)
                if row.get('status') not in ('REQUESTED','FIREBASE_PENDING','COMPLETED') or not isinstance(row.get('uid'),str):
                    raise RuntimeError('Deletion journal is invalid; do not serve restored member data.')
                records[row['uid']]=row
    from app.accounts import purge
    from app.booking import lock
    with engine.begin() as conn:
        for uid,row in records.items():
            lock(conn,'owner:'+uid,allow_deleted=True)
            requested=datetime.fromisoformat(row['requestedAt'])
            conn.execute(text('''INSERT INTO account_deletions(uid,id,status,requested_at,backup_deadline)
              VALUES (:uid,:id,:status,:now,:deadline) ON CONFLICT(uid) DO NOTHING'''),
              {'uid':uid,'id':row['id'],'status':row['status'],'now':requested,'deadline':requested+timedelta(days=10)})
            if row['status']=='COMPLETED':purge(conn,uid,datetime.now(timezone.utc))
    return len(records)+apply_media_deletions(engine)


def record_media_deletion(uid,identifier,kind,now):
    if kind not in ('photo','result') or len(identifier)!=32 or any(c not in '0123456789abcdef' for c in identifier) or not uid:
        raise ValueError('Invalid media deletion')
    root=directory();root.mkdir(parents=True,exist_ok=True);root.chmod(0o700)
    descriptor=os.open(root/'media-deletions.ndjson',os.O_WRONLY|os.O_CREAT|os.O_APPEND,0o600)
    with os.fdopen(descriptor,'a') as output:
        fcntl.flock(output,fcntl.LOCK_EX)
        output.write(json.dumps({'uid':uid,'id':identifier,'kind':kind,'deletedAt':now.isoformat()},separators=(',',':'))+'\n')
        output.flush();os.fsync(output.fileno())


def apply_media_deletions(engine):
    path=directory()/'media-deletions.ndjson'
    if not path.exists():return 0
    records={}
    with path.open() as source:
        fcntl.flock(source,fcntl.LOCK_SH)
        for line in source:
            if not line.strip():continue
            row=json.loads(line);identifier=row.get('id','')
            if (row.get('kind') not in ('photo','result') or not isinstance(row.get('uid'),str) or not row['uid']
                    or not isinstance(identifier,str) or len(identifier)!=32 or any(c not in '0123456789abcdef' for c in identifier)):
                raise RuntimeError('Media deletion journal is invalid; do not serve restored media.')
            datetime.fromisoformat(row['deletedAt'])
            records[(row['kind'],identifier)]=row
    from app.booking import lock
    from app.try_on_storage import stored_path
    from app.try_on_quota import release_cancelled,settle
    with engine.begin() as conn:
        for (kind,identifier),row in records.items():
            lock(conn,'owner:'+row['uid'],allow_deleted=True)
            table='photos' if kind=='photo' else 'jobs'
            current=conn.execute(text(f'SELECT * FROM ai_try_on.{table} WHERE id=:id'),{'id':identifier}).mappings().first()
            if current and current['owner_uid']!=row['uid']:
                raise RuntimeError('Media deletion ownership mismatch; do not serve restored media.')
            if current and kind=='photo':
                conn.execute(text("UPDATE ai_try_on.photos SET status='DELETED',updated_at=:now WHERE id=:id"),{'id':identifier,'now':datetime.fromisoformat(row['deletedAt'])})
                conn.execute(text("UPDATE ai_try_on.jobs SET status='CANCELLED',message='原圖已刪除，未完成任務已取消。' WHERE photo_id=:id AND status IN ('QUEUED','PROCESSING')"),{'id':identifier})
                release_cancelled(conn,current['session_id'])
            elif current:
                conn.execute(text("UPDATE ai_try_on.jobs SET status='DELETED',message='已刪除生成圖。' WHERE id=:id"),{'id':identifier})
                settle(conn,current,'RELEASED')
            for suffix in (('photo','upload') if kind=='photo' else ('result',)):
                stored_path(identifier,suffix).unlink(missing_ok=True)
    return len(records)


def expire_backups(now):
    root=directory()/'backups'
    if not root.exists():return 0
    deleted=0
    for path in root.iterdir():
        if path.is_symlink() or not path.is_file() or path.suffix!='.dump':continue
        if datetime.fromtimestamp(path.stat().st_mtime,timezone.utc)<=now-timedelta(days=10):
            path.unlink();deleted+=1
    return deleted


def main():
    from app.database import get_engine
    count=apply_deletions(get_engine())
    removed=expire_backups(datetime.now(timezone.utc))
    print(f'已重套 {count} 筆刪除紀錄；清理 {removed} 份過期的本站受管備份。')


if __name__=='__main__':main()
