"""Candidate replacement for /opt/kinu/ops/backup-host.py. NOT INSTALLED.

Uses the new socket database only; no credentials/rows printed. Writes only its
own protected staging directory and unique encrypted backup object. Keeps the
existing private S3 bucket and seven-day backups/ lifecycle. Source data is read.
"""
import base64,datetime,fcntl,hashlib,json,os,secrets,shutil,signal,subprocess,sys,tarfile,tempfile
from pathlib import Path
REGION='ap-east-2'
DB_CONTAINER='kinu-postgres'
DB_SOCKET='/run/kinu-postgres'
RECIPIENT='age1e4ygshpjrghnyjxs4e5gsy8sux5ah9yam56pxt6hw78vcsnr5qdshn35ua'
AGE=Path('/opt/kinu/bin/age') # reviewed vendor binary supplied by approved release
ROLES=('api','hold-expiry','payment-reconcile','lifecycle-worker','try-on-worker')
def run(args,timeout=60,env=None):
 p=subprocess.run(args,capture_output=True,timeout=timeout,env=env)
 if p.returncode:raise RuntimeError('backup-command-failed')
 return p.stdout
def digest(p):
 h=hashlib.sha256()
 with open(p,'rb') as f:
  for b in iter(lambda:f.read(1048576),b''):h.update(b)
 return h.hexdigest()
def write_json(p,value):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(value,sort_keys=True))
def terminate_backup(signum,frame):
 # Let owned helper/process finally blocks run when systemd stops this job.
 raise RuntimeError('backup-interrupted')
def stop_owned_process(process):
 if process is not None and process.poll() is None:
  process.terminate()
  try:process.wait(timeout=5)
  except subprocess.TimeoutExpired:
   process.kill();process.wait(timeout=5)
def main():
 os.umask(0o077)
 signal.signal(signal.SIGTERM,terminate_backup)
 if sys.argv[1:] not in ([],['--database-only']):raise RuntimeError('unexpected-backup-mode')
 database_only=sys.argv[1:]==['--database-only']
 bucket=os.environ['KINUTEST_BUCKET'];secret_arn=os.environ['KINUTEST_APP_SECRET']
 version=os.environ['KINUTEST_APP_SECRET_VERSION_ID']
 if not version or len(version)>64:raise RuntimeError('fixed-secret-version-required')
 if not AGE.is_file():raise RuntimeError('reviewed-age-binary-missing')
 # Shared lock prevents backup from overlapping the explicitly exclusive cutover.
 lock_path=Path('/opt/kinu/postgres/operation.lock')
 with lock_path.open('a') as lock,Path('/opt/kinu/postgres/backup.lock').open('a') as backup_lock:
  fcntl.flock(lock.fileno(),fcntl.LOCK_SH)
  try:fcntl.flock(backup_lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:
   print(json.dumps({'backupCompleted':False,'skippedBecauseAnotherBackupRunning':True}));return
  # Read credentials and DB identity after the cutover/rotation lock is held,
  # so an exclusive operation cannot replace them between read and dump.
  app=json.loads(run(['aws','secretsmanager','get-secret-value','--secret-id',secret_arn,'--version-id',version,'--region',REGION,'--query','SecretString','--output','text']))
  if app.get('KINUTABI_DATABASE_MODE')!='local-unix' or app.get('DB_HOST')!=DB_SOCKET or app.get('POSTGRES_DB')!='kinu_test' or app.get('DATABASE_URL'):
   raise RuntimeError('refusing-wrong-database-mode')
  db=json.loads(run(['docker','inspect',DB_CONTAINER]))[0]
  if db['Config'].get('Labels',{}).get('kinu.database.owner')!='KINU-TABI' or db['HostConfig']['NetworkMode']!='none' or db['HostConfig'].get('PortBindings'):
   raise RuntimeError('refusing-unexpected-database-container')
  with tempfile.TemporaryDirectory(prefix='kinu-local-backup-',dir='/var/tmp') as temp:
   root=Path(temp);payload=root/'payload';payload.mkdir(mode=0o700)
   stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
   name=('kinu-local-db-' if database_only else 'kinu-local-full-')+stamp+'-'+secrets.token_hex(4)
   dump=payload/'database.dump'
   child_env=os.environ.copy();child_env['PGPASSWORD']=app['POSTGRES_PASSWORD']
   helper='kinu-backup-'+stamp.lower()+'-'+secrets.token_hex(4)
   try:
    with dump.open('xb') as output:
     result=subprocess.run(['docker','run','--rm','--pull=never','--name',helper,'--label','kinu.backup.owner=KINU-TABI','--network','none','--memory','128m','--memory-swap','128m','--cpus','0.25','--pids-limit','32','--read-only','--security-opt','no-new-privileges','--cap-drop','ALL','--env','PGPASSWORD','--env','PGSSLMODE=disable','--env','PGCONNECT_TIMEOUT=5','--env','PGOPTIONS=-c default_transaction_read_only=on -c lock_timeout=1000 -c statement_timeout=60000','--mount','type=bind,src=/opt/kinu/postgres/run,dst=/run/kinu-postgres,readonly',db['Image'],'pg_dump','--host',DB_SOCKET,'--username',app['POSTGRES_USER'],'--dbname',app['POSTGRES_DB'],'--format','custom','--no-owner','--no-acl','--no-password','--lock-wait-timeout=1s'],stdout=output,stderr=subprocess.PIPE,env=child_env,timeout=180)
   finally:
    candidate=subprocess.run(['docker','inspect',helper],capture_output=True,timeout=10)
    if candidate.returncode==0:
     own=json.loads(candidate.stdout)[0]
     if own['Name']!='/'+helper or own['Config'].get('Labels',{}).get('kinu.backup.owner')!='KINU-TABI':raise RuntimeError('backup-helper-owner-mismatch')
     run(['docker','rm','--force',own['Id']],timeout=15)
   del child_env
   if result.returncode or dump.stat().st_size<5:raise RuntimeError('local-dump-failed')
   services=json.loads(run(['docker','inspect',*['kinu-tabi-test-'+r+'-1' for r in ROLES]]))
   mounts={m['Destination']:Path(m['Source']).resolve() for m in services[0]['Mounts']}
   media_count=0
   if not database_only:
    # Entire effective environment belongs only inside the age-encrypted envelope.
    write_json(payload/'private'/'runtime.json',{'services':services,'appSecret':app,'postgresImage':db['Image']})
    paths=set()
    for c in services:
     paths.update(c['Config']['Labels']['com.docker.compose.project.config_files'].split(','))
    for path in [*sorted(paths),'/opt/kinu/runtime/app.env','/opt/kinu/postgres/compose.yaml','/opt/kinu/postgres/config/pg_hba.conf','/opt/kinu/postgres/config/10-app-role.sh','/opt/kinu/postgres/.env','/opt/kinu/postgres/secrets/admin-password','/opt/kinu/postgres/secrets/app-password']:
     p=Path(path).resolve(strict=True)
     if not p.is_relative_to('/opt/kinu') or not p.is_file():raise RuntimeError('unexpected-config-file')
     target=payload/'private'/'host-files'/str(p).lstrip('/');target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,target)
    # Installed units and binding preserve the pinned secret version on recovery.
    unit_paths=('/etc/systemd/system/kinu-local-postgres.service',
     '/etc/systemd/system/kinu-local-db-backup.service','/etc/systemd/system/kinu-local-db-backup.timer',
     '/etc/systemd/system/kinu-test-backup.service','/etc/systemd/system/kinu-test-backup.timer')
    for path in unit_paths:
     p=Path(path)
     if p.is_symlink() or not p.is_file():raise RuntimeError('unexpected-backup-unit')
     target=payload/'private'/'host-files'/path.lstrip('/');target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,target)
    for path in ('/opt/kinu/runtime/database-mode/binding.json','/opt/kinu/ops/backup-local-postgres.py'):
     p=Path(path);target=payload/'private'/'host-files'/path.lstrip('/')
     target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,target)
    write_json(payload/'private'/'backup-version.json',{'appSecretVersionId':version,'fallbackToCurrentAllowed':False})
    with tarfile.open(payload/'media-and-assets.tar.gz','w:gz') as archive:
     for destination,section in [('/app/data/try-on-private','private-media'),('/app/data/try-on-assets','try-on-assets')]:
      source=mounts.get(destination)
      if source is None:continue
      if not source.is_relative_to('/opt/kinu'):raise RuntimeError('unexpected-media-root')
      for p in sorted(source.rglob('*')):
       if p.is_symlink():raise RuntimeError('media-symlink-not-supported')
       if p.is_file():
        try:archive.add(p,arcname=section+'/'+str(p.relative_to(source)),recursive=False);media_count+=1
        except FileNotFoundError:pass # final deletion journal must be replayed before restoration is served
   journal_root=mounts['/app/data/retention']
   captured={}
   for filename in ('deletions.ndjson','media-deletions.ndjson'):
    p=journal_root/filename
    with p.open('rb') as f:
     fcntl.flock(f.fileno(),fcntl.LOCK_SH)
     data=f.read()
     if data and not data.endswith(b'\n'):raise RuntimeError('partial-deletion-journal')
    target=payload/'deletion-journals'/filename;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
    captured[filename]={'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
   manifest={'version':1,'capturedAtUTC':datetime.datetime.now(datetime.timezone.utc).isoformat(),'databaseMode':'local-unix','databaseOnly':database_only,'databaseDumpConsistent':True,'dbAndFilesystemAtomic':False,'latestDeletionJournalRequiredBeforeServingRestore':True,'mediaAndAssetFiles':media_count,'journals':captured,'files':{str(p.relative_to(payload)):{'bytes':p.stat().st_size,'sha256':digest(p)} for p in payload.rglob('*') if p.is_file()}}
   write_json(payload/'MANIFEST.json',manifest)
   cipher=root/(name+'.tar.age')
   tar_process=None;age_process=None
   try:
    tar_process=subprocess.Popen(['tar','-cf','-','-C',str(payload),'.'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    age_process=subprocess.Popen([str(AGE),'-r',RECIPIENT,'-o',str(cipher)],stdin=tar_process.stdout,stderr=subprocess.DEVNULL)
    tar_process.stdout.close()
    if age_process.wait(timeout=180) or tar_process.wait(timeout=15):raise RuntimeError('backup-encryption-failed')
   finally:
    if tar_process is not None and tar_process.stdout is not None:
     tar_process.stdout.close()
    stop_owned_process(age_process)
    stop_owned_process(tar_process)
   key='backups/'+cipher.name
   run(['aws','s3api','put-object','--bucket',bucket,'--key',key,'--body',str(cipher),'--server-side-encryption','AES256','--if-none-match','*','--region',REGION],timeout=180)
   # Preserve the existing restore contract: always refresh private S3 latest
   # deletion-journal/ objects, with SSE and append-only/conditional-write guards.
   # Archives alone are not enough to prevent deleted data reappearing on restore.
   for filename in ('deletions.ndjson','media-deletions.ndjson'):
    current=payload/'deletion-journals'/filename
    prior=root/('prior-'+filename)
    journal_key='deletion-journal/'+filename
    previous=subprocess.run(['aws','s3api','get-object','--bucket',bucket,'--key',journal_key,str(prior),'--region',REGION],capture_output=True,timeout=60)
    condition=['--if-none-match','*']
    if previous.returncode==0:
     if not current.read_bytes().startswith(prior.read_bytes()):raise RuntimeError('latest-deletion-history-would-regress')
     condition=['--if-match',json.loads(previous.stdout)['ETag']]
    elif b'NoSuchKey' not in previous.stderr and b'404' not in previous.stderr:
     raise RuntimeError('latest-deletion-history-unavailable')
    run(['aws','s3api','put-object','--bucket',bucket,'--key',journal_key,'--body',str(current),'--server-side-encryption','AES256','--region',REGION,*condition],timeout=60)
   head=json.loads(run(['aws','s3api','head-object','--bucket',bucket,'--key',key,'--region',REGION]))
   if head['ContentLength']!=cipher.stat().st_size:raise RuntimeError('offhost-size-mismatch')
   # No secret, private filename, image, or customer row is emitted.
   print(json.dumps({'backupCompleted':True,'databaseMode':'local-unix','databaseOnly':database_only,'objectKey':key,'ciphertextBytes':cipher.stat().st_size,'ciphertextSha256':digest(cipher),'encryptedBeforeUpload':True,'offHostSizeVerified':True,'latestDeletionJournalPublished':True,'mediaAndAssetFiles':media_count,'restoreRequiresOwnerAgeKey':True}))
if __name__=='__main__':
 try:main()
 except Exception as exc:
  print(json.dumps({'backupCompleted':False,'errorType':type(exc).__name__}));raise SystemExit(2)
