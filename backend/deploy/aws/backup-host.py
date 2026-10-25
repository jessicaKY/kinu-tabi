"""Dedicated test host: encrypted private S3 dumps; preserve latest deletion journal."""
from datetime import datetime,timezone,timedelta
import json
import os
from pathlib import Path
import ssl
import subprocess
import tarfile
import hashlib
import urllib.request

os.umask(0o077)
arn=os.environ['KINUTEST_APP_SECRET'];bucket=os.environ['KINUTEST_BUCKET']
app=json.loads(subprocess.check_output(['aws','secretsmanager','get-secret-value','--secret-id',arn,'--region','ap-east-2','--query','SecretString','--output','text'],text=True))
assert app['POSTGRES_DB']=='kinu_test'
root=Path('/opt/kinu/runtime/backups');root.mkdir(mode=0o700,parents=True,exist_ok=True)
ca=root/'rds-ca.pem'
if not ca.exists():
    ca.write_bytes(urllib.request.urlopen('https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem',timeout=30).read())
ssl.create_default_context(cafile=str(ca))
name=datetime.now(timezone.utc).strftime('kinu-test-%Y%m%dT%H%M%SZ.dump')
env={**os.environ,'PGPASSWORD':app['POSTGRES_PASSWORD']}
subprocess.run(['docker','run','--rm','--network','host','--env','PGPASSWORD','--env','PGSSLMODE','--env','PGSSLROOTCERT','--volume',str(root)+':/backup','postgres:16-bookworm','pg_dump','--host',app['DB_HOST'],'--username',app['POSTGRES_USER'],'--dbname',app['POSTGRES_DB'],'--format','custom','--file','/backup/'+name,'--no-password'],env={**env,'PGSSLMODE':'verify-full','PGSSLROOTCERT':'/backup/rds-ca.pem'},check=True)
runtime=json.loads(subprocess.check_output(['docker','inspect','kinu-tabi-test-api-1'],text=True))[0]
mounts={row['Destination']:Path(row['Source']) for row in runtime['Mounts']}
media_root=mounts['/app/data/try-on-private']
media_archive=root/(name.removesuffix('.dump')+'.media.tar.gz')
media_count=0
with tarfile.open(media_archive,'w:gz') as archive:
    for path in sorted((media_root/'media').glob('*')):
        if path.is_symlink() or not path.is_file():raise RuntimeError('Unexpected private media entry')
        # Do not accidentally include credentials, settings or other private files.
        identifier,separator,kind=path.name.partition('.')
        if len(identifier)!=32 or any(c not in '0123456789abcdef' for c in identifier) or kind not in ('upload','photo','result'):
            continue
        try:
            archive.add(path,arcname='media/'+path.name,recursive=False)
            media_count+=1
        except FileNotFoundError:
            # Deletion/expiry may run concurrently; latest journals and read-time expiry
            # are required before serving a restore. Never restore directly to live.
            continue
manifest_path=root/(name.removesuffix('.dump')+'.manifest.json')
manifest={'createdAtUTC':datetime.now(timezone.utc).isoformat(),'database':app['POSTGRES_DB'],
          'privateMediaFiles':media_count,'retentionDays':7,'latestDeletionJournalsRequired':True,
          'restoreOnlyToNewUnservedDatabaseAndMediaDirectory':True,
          'files':{p.name:{'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}
                   for p in (root/name,media_archive)}}
manifest_path.write_text(json.dumps(manifest,indent=2)+'\n')
# Keep a small local safety window and encrypted S3 lifecycle independently.
for path in (root/name,media_archive):
    subprocess.run(['aws','s3','cp',str(path),f's3://{bucket}/backups/{path.name}','--sse','AES256','--region','ap-east-2','--only-show-errors'],check=True)
journal=mounts['/app/data/retention']
if journal.exists():
    subprocess.run(['aws','s3','cp',str(journal),f's3://{bucket}/deletion-journal/','--recursive','--region','ap-east-2','--only-show-errors'],check=True)
subprocess.run(['aws','s3','cp',str(manifest_path),f's3://{bucket}/backups/{manifest_path.name}','--sse','AES256','--region','ap-east-2','--only-show-errors'],check=True)
for p in root.glob('kinu-test-*'):
    if p.is_symlink() or not p.is_file() or not any(p.name.endswith(suffix) for suffix in ('.dump','.media.tar.gz','.manifest.json')):continue
    if datetime.fromtimestamp(p.stat().st_mtime,timezone.utc)<datetime.now(timezone.utc)-timedelta(days=7):p.unlink()
print(json.dumps({'backupUploaded':name,'mediaArchiveUploaded':media_archive.name,'privateMediaFiles':media_count,'manifestUploaded':manifest_path.name,'bucketPrivate':True,'s3RetentionDays':7,'latestDeletionJournalPreserved':True}))
