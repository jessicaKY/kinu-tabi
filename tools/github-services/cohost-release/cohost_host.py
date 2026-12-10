"""LOCAL CANDIDATE. Fixed RDS -> this host's Unix-socket PostgreSQL adapter.

Invoked only by the reviewed services-CD loader/context, never a standalone CLI.
No RDS stop/delete, arbitrary scripts, image pull/build, schema upgrade, or
automatic rollback. Private input bytes come from a hash-bound protected package.
"""
import copy, fcntl, hashlib, io, json, os, select, stat, subprocess, tarfile, time
from pathlib import Path
from common import need, digest, sha
from bootstrap_host import protected_file, normalized_configuration
from database_binding import DatabaseBinding, ROLES, PATH as BINDING_PATH
from worker_fence import FileFence
from host_github import read_authority
import cohost_plan, cohost_request

ROOT = '/opt/kinu/cd'
PGROOT = '/opt/kinu/postgres'
SOCKET = '/run/kinu-postgres'
SECRET = 'arn:aws:secretsmanager:ap-east-2:478815938270:secret:AppSecret-kMHWD3UwdE6x-Xb7oQi'
BUCKET = 'kinu-tabi-test-artifacts-gbimmvhmq9yy'
REGION = 'ap-east-2'
WORKERS = ROLES[1:]
INSTALL = {
    'postgres-compose.yaml': PGROOT+'/compose.yaml',
    'postgres-image.env': PGROOT+'/.env',
    'postgres-hba.conf': PGROOT+'/config/pg_hba.conf',
    'postgres-init-role.sh': PGROOT+'/config/10-app-role.sh',
    'admin-password': PGROOT+'/secrets/admin-password',
    'app-password': PGROOT+'/secrets/app-password',
    'connections.yaml': '/opt/kinu/runtime/database-mode/connections.yaml',
    'binding.json': BINDING_PATH,
    'backup-local-postgres.py': '/opt/kinu/ops/backup-local-postgres.py',
    'postgres.service': '/etc/systemd/system/kinu-local-postgres.service',
    'backup.service': '/etc/systemd/system/kinu-local-db-backup.service',
    'backup.timer': '/etc/systemd/system/kinu-local-db-backup.timer',
    'daily-backup.service': '/etc/systemd/system/kinu-test-backup.service',
    'age': '/opt/kinu/bin/age',
}
PACKAGE_FILES = frozenset((*INSTALL, 'app-secret.json',
                         *(role+'.compatibility.json' for role in ROLES)))
SOURCE_SCRIPT = r'''
import json,os,select,sys
import psycopg
from psycopg import sql
options='-c default_transaction_read_only=on -c statement_timeout=8000 -c lock_timeout=1000 -c idle_in_transaction_session_timeout=180000 -c timezone=UTC -c extra_float_digits=3 -c application_name=kinu_cohost_final_snapshot'
try:
 with psycopg.connect(host=os.environ['DB_HOST'],port=5432,dbname='kinu_test',user='kinuapp',password=os.environ['POSTGRES_PASSWORD'],connect_timeout=5,options=options) as c:
  c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
  assert c.execute("SELECT current_setting('transaction_read_only')").fetchone()[0]=='on'
  assert c.execute("SELECT count(*) FROM pg_stat_activity WHERE usename=current_user AND datname=current_database() AND pid<>pg_backend_pid()").fetchone()[0]==0
  snapshot=c.execute('SELECT pg_export_snapshot()').fetchone()[0]
  tables=c.execute("SELECT n.nspname,c.relname FROM pg_class c JOIN pg_namespace n ON c.relnamespace=n.oid WHERE c.relkind IN ('r','p','m') AND n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_toast%' ORDER BY 1,2").fetchall()
  result=[]
  for schema,table in tables:
   q=sql.SQL('SELECT count(*),md5(coalesce(string_agg(h,\'\' ORDER BY h COLLATE "C"),\'\')) FROM (SELECT md5(row_to_json(t)::text) h FROM {}.{} t) hashes').format(sql.Identifier(schema),sql.Identifier(table))
   count,h=c.execute(q).fetchone();result.append({'schema':schema,'table':table,'count':count,'hash':h})
  metadata=c.execute("SELECT (SELECT count(*) FROM pg_indexes WHERE schemaname NOT IN ('pg_catalog','information_schema')),(SELECT count(*) FROM pg_constraint c JOIN pg_namespace n ON c.connamespace=n.oid WHERE n.nspname NOT IN ('pg_catalog','information_schema'))").fetchone()
  print(json.dumps({'snapshot':snapshot,'tables':result,'indexes':metadata[0],'constraints':metadata[1]}),flush=True)
  select.select([sys.stdin],[],[],120);c.rollback()
except Exception as e:
 print(json.dumps({'errorType':type(e).__name__}),flush=True);raise SystemExit(2)
'''
COUNTS_SCRIPT = r'''
import json
from sqlalchemy import text
from app.database import get_engine
queries={'schema':'SELECT version_num FROM alembic_version',
'payments':"SELECT COUNT(*) FROM payment_orders WHERE payment_status IN ('PAYMENT_PENDING','REVIEW_REQUIRED','REFUND_REQUIRED')",
'refunds':"SELECT COUNT(*) FROM refunds WHERE status IN ('PROCESSING','REVIEW_REQUIRED')",
'mail':"SELECT COUNT(*) FROM notification_jobs WHERE status IN ('SENDING','REVIEW_REQUIRED')",
'try_on':"SELECT COUNT(*) FROM ai_try_on.jobs WHERE status IN ('PROCESSING','UNKNOWN')"}
with get_engine().connect() as c:
 with c.begin():
  c.execute(text('SET TRANSACTION READ ONLY'));c.execute(text("SET LOCAL statement_timeout='5s'"))
  r={k:c.execute(text(q)).scalar_one() for k,q in queries.items()}
print(json.dumps(r))
'''


def atomic(path, raw, mode=0o600, uid=0):
    path = Path(path)
    for parent in [path.parent, *path.parent.parents]:
        s = parent.lstat()
        need(stat.S_ISDIR(s.st_mode) and not stat.S_ISLNK(s.st_mode) and s.st_uid == 0 and s.st_mode & 0o022 == 0,
             'Unprotected fixed installation parent')
    temp = path.parent / ('.cohost-'+path.name)
    fd = os.open(temp, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW, mode)
    with os.fdopen(fd, 'wb') as f:
        os.fchown(f.fileno(), uid, uid);f.write(raw);f.flush();os.fsync(f.fileno())
    os.replace(temp, path)
    fd = os.open(path.parent, os.O_RDONLY|os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)


class CohostHost:
    def __init__(self, plan, context, reader, directory, journal, *, run=subprocess.run, clock=time.time):
        self.plan,self.context,self.reader,self.directory,self.journal=plan,context,reader,Path(directory),journal
        self.run,self.clock=run,clock
        self.ticket=digest(context);self.input=Path(ROOT+'/cohost-input')/plan['package']['sha256']
        self.original={};self.helpers=set();self.snapshot=None;self.writes_started=False;self.deadline=clock()+840

    def command(self, args, timeout=30, *, data=None, env=None):
        child={'PATH':'/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin','HOME':'/nonexistent','LANG':'C.UTF-8'}
        child.update(env or {})
        remaining=int(self.deadline-self.clock())-15
        need(remaining>0,'Cohost execution deadline reached; retain transaction')
        r=self.run(args,input=data,capture_output=True,timeout=min(timeout,remaining),env=child)
        need(r.returncode==0 and len(r.stdout)<=4000000,'Fixed cohost command failed; retain transaction')
        return r.stdout

    def authority(self):
        state,_=read_authority(self.reader,self.clock)
        cohost_request.verify(state,self.context,self.ticket,int(self.clock()))

    def inspect(self, role):
        need(role in ROLES,'Unknown cohost role')
        return json.loads(self.command(['docker','inspect','kinu-tabi-test-'+role+'-1']))[0]

    def material(self, name):
        need(name in PACKAGE_FILES,'Unapproved cohost material')
        raw=protected_file(self.input/name,8000000 if name=='age' else 2000000)
        need(hashlib.sha256(raw).hexdigest()==self.manifest['files'][name],'Cohost material changed')
        return raw

    def fence(self, role, new=False):
        image=self.plan['target']['services'][role]['imageId'] if new else self.plan['baseline'][role]['imageId']
        return FileFence(ROOT+'/worker-fences/'+role,role,image)

    def compose(self, role):
        b=self.plan['baseline'][role];args=['docker','compose','--project-name','kinu-tabi-test']
        for path in b['composeOrder']:
            need(hashlib.sha256(protected_file(path)).hexdigest()==b['composeFiles'][path],'Original compose changed')
            args+=['--file',path]
        return args+['--file',INSTALL['connections.yaml']]

    def preflight(self, p):
        cohost_plan.validate(p,int(self.clock()));self.authority()
        raw=protected_file(self.input/'manifest.json')
        need(hashlib.sha256(raw).hexdigest()==p['package']['sha256'],'Cohost package hash changed')
        self.manifest=json.loads(raw)
        need(set(self.manifest)=={'version','postgresImageId','appSecretVersionId','files'} and
             self.manifest['version']==1 and set(self.manifest['files'])==PACKAGE_FILES and
             all(sha(x) for x in self.manifest['files'].values()),'Cohost package shape invalid')
        for name in PACKAGE_FILES:self.material(name)
        pg=self.manifest['postgresImageId'];need(pg.startswith('sha256:') and sha(pg[7:]),'Postgres image not pinned')
        im=json.loads(self.command(['docker','image','inspect',pg]))[0]
        env=dict(x.split('=',1) for x in im['Config'].get('Env',[]))
        need(im['Id']==pg and im['Architecture']=='arm64' and im['Os']=='linux' and env.get('PG_MAJOR')=='16',
             'Reviewed local PostgreSQL 16 image unavailable')
        need(not Path(PGROOT).exists() and not Path(BINDING_PATH).exists(),'Existing local database needs reviewed recovery')
        need(hashlib.sha256(self.material('binding.json')).hexdigest()==p['target']['bindingSha256'] and
             hashlib.sha256(self.material('connections.yaml')).hexdigest()==p['target']['overlaySha256'],
             'Target binding/overlay differs')
        mem={x.split(':',1)[0]:int(x.split()[1])*1024 for x in Path('/proc/meminfo').read_text().splitlines()}
        fs=os.statvfs('/opt/kinu')
        need(mem['MemAvailable']>=768*1024**2 and fs.f_bavail*fs.f_frsize>=5*1024**3,'Insufficient cohost headroom')
        need(json.loads(self.command(['docker','version','--format','{{json .Server.Version}}']))=='25.0.16',
             'Unreviewed Docker shutdown semantics')
        for role,b in p['baseline'].items():
            v=self.inspect(role);self.original[role]=v
            need(v['Id']==b['containerId'] and v['Image']==b['imageId'] and v['State']['Running'] is True and
                 v['State']['Paused'] is False and v['State']['StartedAt']==b['startedAt'] and
                 v['RestartCount']==b['restarts'] and digest(normalized_configuration(v,role))==b['configurationSha256'] and
                 v['Config']['Labels']['com.docker.compose.project.config_files'].split(',')==b['composeOrder'],
                 'Original service baseline changed')
            for path,h in b['composeFiles'].items():need(hashlib.sha256(protected_file(path)).hexdigest()==h,'Original compose changed')
            before=json.loads(self.command(['docker','image','inspect',b['imageId']]))[0]
            after=json.loads(self.command(['docker','image','inspect',p['target']['services'][role]['imageId']]))[0]
            need(before['Config']==after['Config'] and after['Architecture']=='arm64' and after['Os']=='linux',
                 'Migration image changes executable configuration')
            if role in WORKERS:
                with self.fence(role).locked():f=self.fence(role).read()
                need(f['paused'] is False and not f['uncertain'],'Worker already needs recovery')
        self.old_env=dict(x.split('=',1) for x in self.original['api']['Config']['Env'])
        need(self.old_env['DB_HOST'].startswith('kinu-tabi-test-r2-database-g6xb0l07oytx.') and
             self.old_env.get('POSTGRES_DB')=='kinu_test' and self.old_env.get('POSTGRES_USER')=='kinuapp' and
             self.old_env.get('PGSSLMODE')=='verify-full' and not self.old_env.get('DATABASE_URL'),
             'Unexpected source database binding')
        raw=self.command(['aws','secretsmanager','get-secret-value','--secret-id',SECRET,'--region',REGION])
        previous=json.loads(raw)
        need(previous['VersionId']==self.manifest['appSecretVersionId'],'AppSecret changed since preparation')
        atomic(self.directory/'previous-app-secret.json',raw)
        self.old_secret=json.loads(previous['SecretString'])
        self.new_secret=json.loads(self.material('app-secret.json'))
        pending=json.loads(self.command(['aws','secretsmanager','get-secret-value','--secret-id',SECRET,'--region',REGION,
              '--version-id',p['target']['appSecretVersionId']]))
        need(pending['VersionId']==p['target']['appSecretVersionId'] and 'AWSPENDING' in pending['VersionStages'] and
             json.loads(pending['SecretString'])==self.new_secret,'Pinned pending AppSecret differs')
        changed={k for k in self.old_secret.keys()|self.new_secret.keys() if self.old_secret.get(k)!=self.new_secret.get(k)}
        need(changed<=set(('DB_HOST','DB_PORT','POSTGRES_DB','POSTGRES_USER','POSTGRES_PASSWORD','DATABASE_URL',
                          'PGSSLMODE','PGSSLROOTCERT','KINUTABI_DATABASE_MODE','DB_POOL_SIZE','DB_MAX_OVERFLOW','DB_POOL_TIMEOUT')),
             'AppSecret contains unrelated changes')
        # Preserve the exact live RDS CA before the API container is stopped.
        ca_path=self.old_env['PGSSLROOTCERT'];need(ca_path.startswith('/app/') and '..' not in ca_path.split('/'),'Unexpected CA location')
        raw=self.command(['docker','cp',self.original['api']['Id']+':'+ca_path,'-'])
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            members=tar.getmembers();need(len(members)==1 and members[0].isfile() and members[0].size<300000,'Invalid CA file')
            atomic(self.directory/'rds-ca.pem',tar.extractfile(members[0]).read())

    def install_one(self, name):
        target=Path(INSTALL[name]);target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        mode=0o400 if name.endswith('-password') else 0o755 if name in ('age','postgres-init-role.sh') else 0o644 if name=='postgres-hba.conf' else 0o600
        if target.exists():
            recovery=self.directory/'previous-files';recovery.mkdir(mode=0o700,exist_ok=True)
            atomic(recovery/name,protected_file(target,8000000 if name=='age' else 2000000))
        atomic(target,self.material(name),mode,999 if name.endswith('-password') else 0)

    def prepare_database(self, p=None):
        Path(PGROOT).mkdir(mode=0o700)
        for child in ('data','run','config','secrets'):Path(PGROOT,child).mkdir(mode=0o700)
        os.chmod(Path(PGROOT,'run'),0o755);os.chown(Path(PGROOT,'run'),999,999)
        for name in ('postgres-compose.yaml','postgres-image.env','postgres-hba.conf','postgres-init-role.sh',
                     'admin-password','app-password','postgres.service'):self.install_one(name)
        self.oplock=open(PGROOT+'/operation.lock','a');fcntl.flock(self.oplock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        self.command(['systemctl','stop','kinu-test-backup.timer'])
        self.journal('old-backup-scheduling-paused',{'newFixedVersion':self.plan['target']['appSecretVersionId']})
        end=self.clock()+60
        while self.clock()<end:
            active=self.command(['systemctl','show','kinu-test-backup.service','--property=ActiveState','--value']).decode().strip()
            if active=='inactive':break
            time.sleep(2)
        else:raise ValueError('Existing backup is still active; no service was killed')
        self.command(['systemctl','daemon-reload'])
        self.command(['systemctl','enable','--now','kinu-local-postgres.service'],150)
        db=json.loads(self.command(['docker','inspect','kinu-postgres']))[0]
        need(db['Image']==self.manifest['postgresImageId'] and db['HostConfig']['NetworkMode']=='none' and
             not db['HostConfig'].get('PortBindings') and db['State'].get('Health',{}).get('Status')=='healthy',
             'New PostgreSQL not isolated or healthy')
        self.pg_id=db['Id']

    def drain_writers(self, p=None):
        # Stop API ingress first. In-flight requests drain normally; workers can
        # finish their already-claimed work. Never SIGKILL a production service.
        self.stop_at=int(self.clock())
        self.command(['docker','stop','--time','-1',self.plan['baseline']['api']['containerId']],180)
        logs=self.run(['docker','logs','--since',str(self.stop_at),self.plan['baseline']['api']['containerId']],
                      capture_output=True,timeout=15)
        text=(logs.stdout+logs.stderr).decode(errors='replace')
        need(logs.returncode==0 and 'Application shutdown complete.' in text and 'Finished server process [1]' in text and
             'timeout graceful shutdown exceeded' not in text and 'Application shutdown failed' not in text,
             'API did not drain; retain originals')
        for role in WORKERS:self.authority();self.fence(role).freeze(self.ticket)
        end=min(self.clock()+120,self.plan['expiresAt'])
        while self.clock()<end:
            snaps=[self.fence(r).snapshot(self.ticket) for r in WORKERS]
            need(all(s['uncertainWork']==0 for s in snaps),'Uncertain external work blocks migration')
            if all(s['activeWork']==0 for s in snaps):break
            time.sleep(2)
        else:raise ValueError('Worker claims did not drain')
        counts=json.loads(self.command(['docker','exec',self.original['hold-expiry']['Id'],'python','-c',COUNTS_SCRIPT]))
        need(counts.get('schema')=='0019_image_edits','Unexpected source schema')
        # Persisted pending/review business rows are moved unchanged. Only active
        # or uncertain fenced work blocks cutover; do not clear records to pass.
        self.journal('persisted-workflows-preserved',counts)
        for role in WORKERS:
            self.authority()
            self.command(['docker','stop','--signal','SIGINT','--time','-1',self.plan['baseline'][role]['containerId']],45)

    def verify_writers_drained(self, p=None):
        for role,b in self.plan['baseline'].items():
            v=self.inspect(role);s=v['State']
            need(v['Id']==b['containerId'] and v['Image']==b['imageId'] and s['Running'] is False and
                 s['Status']=='exited' and s['OOMKilled'] is False and s['ExitCode'] in ((0,143) if role=='api' else (0,130)) and
                 v['RestartCount']==b['restarts'] and digest(normalized_configuration(v,role))==b['configurationSha256'],
                 'Original writer did not stop cleanly')

    def helper_args(self, name, image, env, mounts=(), network='none'):
        self.helpers.add(name)
        args=['docker','run','--rm','-i','--pull=never','--name',name,'--label','kinu.cohost.ticket='+self.ticket,
              '--network',network,'--restart=no','--memory=160m','--memory-swap=160m','--cpus=0.25','--pids-limit=64',
              '--security-opt=no-new-privileges','--cap-drop=ALL']
        for key in env:args+=['--env',key]
        for mount in mounts:args+=['--mount',mount]
        return args+['--entrypoint','python',image]

    def source_environment(self):
        return {'DB_HOST':self.old_env['DB_HOST'],'POSTGRES_PASSWORD':self.old_env['POSTGRES_PASSWORD'],
                'PGSSLMODE':'verify-full','PGSSLROOTCERT':'/rds-ca.pem','PYTHONUNBUFFERED':'1'}

    def pg(self, sql, *, user='kinuapp', timeout=60):
        password=self.material('admin-password' if user=='kinu_local_admin' else 'app-password').decode().strip()
        return self.command(['docker','exec','-i','--env','PGPASSWORD','--env','PGSSLMODE=disable',self.pg_id,
                             'psql','-X','-qAt','-v','ON_ERROR_STOP=1','-h',SOCKET,'-U',user,'-d','kinu_test'],
                            timeout,data=sql.encode(),env={'PGPASSWORD':password}).decode().strip()

    def restore_database(self, p=None):
        self.verify_writers_drained()
        env=self.source_environment();name='kinu-cohost-source-'+self.ticket[:16]
        args=self.helper_args(name,self.plan['baseline']['api']['imageId'],env,
             ('type=bind,src='+str(self.directory/'rds-ca.pem')+',dst=/rds-ca.pem,readonly',),'host')+['-c',SOURCE_SCRIPT]
        child={'PATH':'/usr/local/bin:/usr/bin:/bin','LANG':'C.UTF-8',**env}
        self.snapshot=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=child)
        need(select.select([self.snapshot.stdout],[],[],45)[0],'Source snapshot timed out')
        self.source=json.loads(self.snapshot.stdout.readline())
        need('errorType' not in self.source and isinstance(self.source.get('tables'),list),'Source snapshot failed')
        dumpenv={'PGPASSWORD':self.old_env['POSTGRES_PASSWORD'],'PGSSLMODE':'verify-full','PGSSLROOTCERT':'/capture/rds-ca.pem',
                 'PGCONNECT_TIMEOUT':'5','PGOPTIONS':'-c default_transaction_read_only=on -c statement_timeout=60000 -c lock_timeout=1000'}
        dumpname='kinu-cohost-dump-'+self.ticket[:16];self.helpers.add(dumpname)
        args=['docker','run','--rm','--pull=never','--name',dumpname,'--label','kinu.cohost.ticket='+self.ticket,
              '--network=host','--memory=128m','--memory-swap=128m','--cpus=0.25','--pids-limit=32',
              '--security-opt=no-new-privileges','--cap-drop=ALL']
        for key in dumpenv:args+=['--env',key]
        args+=['--mount','type=bind,src='+str(self.directory)+',dst=/capture',self.manifest['postgresImageId'],
               'pg_dump','-h',self.old_env['DB_HOST'],'-p','5432','-U','kinuapp','-d','kinu_test',
               '--snapshot',self.source['snapshot'],'--format=custom','--no-owner','--no-acl','--no-password',
               '--lock-wait-timeout=1s','--file=/capture/final.dump']
        self.command(args,120,env=dumpenv)
        self.snapshot.stdin.write(b'done\n');self.snapshot.stdin.close();self.snapshot.wait(timeout=10);self.snapshot=None
        need((self.directory/'final.dump').stat().st_size>5,'Empty source dump')
        self.command(['docker','cp',str(self.directory/'final.dump'),self.pg_id+':/tmp/kinu-final.dump'])
        self.command(['docker','exec','--env','PGPASSWORD','--env','PGSSLMODE=disable',self.pg_id,'pg_restore',
                      '--exit-on-error','--single-transaction','--no-owner','--no-acl','-h',SOCKET,'-U','kinuapp',
                      '-d','kinu_test','/tmp/kinu-final.dump'],150,env={'PGPASSWORD':self.material('app-password').decode().strip()})

    def verify_restored(self, p=None):
        def ident(x):return '"'+x.replace('"','""')+'"'
        queries=["SET timezone='UTC'; SET extra_float_digits=3; BEGIN READ ONLY;"]
        for t in self.source['tables']:
            table=ident(t['schema'])+'.'+ident(t['table'])
            queries.append("SELECT json_build_array(count(*),md5(coalesce(string_agg(h,'' ORDER BY h COLLATE \"C\"),''))) FROM (SELECT md5(row_to_json(t)::text) h FROM "+table+" t) hashes;")
        queries.append('ROLLBACK;')
        result=[json.loads(line) for line in self.pg('\n'.join(queries)).splitlines()]
        need(result==[[t['count'],t['hash']] for t in self.source['tables']],'Restored rows differ from final snapshot')
        meta=json.loads(self.pg("SELECT json_build_array((SELECT count(*) FROM pg_indexes WHERE schemaname NOT IN ('pg_catalog','information_schema')),(SELECT count(*) FROM pg_constraint c JOIN pg_namespace n ON c.connamespace=n.oid WHERE n.nspname NOT IN ('pg_catalog','information_schema')));"))
        need(meta==[self.source['indexes'],self.source['constraints']],'Restored index/constraint counts differ')
        settings=json.loads(self.pg("SELECT json_build_object('fsync',current_setting('fsync'),'synchronous_commit',current_setting('synchronous_commit'),'full_page_writes',current_setting('full_page_writes'),'max_connections',current_setting('max_connections'),'superuser',(SELECT rolsuper FROM pg_roles WHERE rolname=current_user));"))
        need(settings=={'fsync':'on','synchronous_commit':'on','full_page_writes':'on','max_connections':'24','superuser':False},
             'New database durability/role limits differ')
        self.journal('final-copy-matched',{'tables':len(result),'rows':sum(t['count'] for t in self.source['tables']),
                                         'indexes':meta[0],'constraints':meta[1]})

    def switch_bindings(self, p=None):
        self.verify_writers_drained()
        for name in ('connections.yaml','binding.json','backup-local-postgres.py','backup.service','backup.timer',
                     'daily-backup.service','age'):self.install_one(name)
        receipts=Path(ROOT+'/database-compatibility');receipts.mkdir(mode=0o700,exist_ok=True)
        for role,c in self.plan['target']['services'].items():
            raw=self.material(role+'.compatibility.json')
            atomic(receipts/(c['imageId'][7:]+'.json'),raw)
        self.binding=DatabaseBinding({'databaseBindingSha256':self.plan['target']['bindingSha256']},protected_file)
        for role,c in self.plan['target']['services'].items():
            rendered=json.loads(self.command(self.compose(role)+['config','--format','json']))['services'][role]
            self.binding.rendered(role,rendered,c['sourceMapSha256'])
        # No secret write permission is granted to the host. The same-ticket
        # management coordinator promotes this version only after host success.
        pending=json.loads(self.command(['aws','secretsmanager','get-secret-value','--secret-id',SECRET,'--region',REGION,
              '--version-id',self.plan['target']['appSecretVersionId']]))
        need(pending['VersionId']==self.plan['target']['appSecretVersionId'] and
             json.loads(pending['SecretString'])==self.new_secret,'Pending secret changed during cutover')
        for role in WORKERS:
            image=self.plan['target']['services'][role]['imageId']
            self.fence(role).switch_image(self.ticket,image,digest(self.plan),
                lambda t,r,i,h:t==self.ticket and r==role and i==image and h==digest(self.plan))
        self.command(['systemctl','daemon-reload'])

    def activate_services(self, p=None):
        # Protocol already writes this barrier; local durable marker also survives
        # a killed client. API startup itself can write. Never auto-select old RDS.
        atomic(self.directory/'writes-may-have-started.json',json.dumps({'writesMayHaveStarted':True}).encode())
        self.writes_started=True
        for role in ROLES:
            self.authority()
            self.command(self.compose(role)+['up','--detach','--no-deps','--no-build','--pull','never',role],120)

    def verify_candidate(self, p=None):
        self.new_ids={}
        for role,c in self.plan['target']['services'].items():
            v=self.inspect(role);self.binding.inspect(role,v,c['sourceMapSha256'])
            need(v['Image']==c['imageId'] and v['Id']!=self.original[role]['Id'] and v['State']['Running'] is True and
                 v['State']['Paused'] is False and v['RestartCount']==0 and
                 digest(normalized_configuration(v,role))==c['configurationSha256'] and
                 v['Config']['Labels']['com.docker.compose.project.config_files'].split(',')==
                 self.plan['baseline'][role]['composeOrder']+[INSTALL['connections.yaml']],
                 'Activated application configuration differs')
            self.new_ids[role]=v['Id']
            marker_path='/usr/local/share/kinu/'+('api-release.json' if role=='api' else 'worker-release.json')
            archive=self.command(['docker','cp',v['Id']+':'+marker_path,'-'])
            with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
                members=tar.getmembers()
                need(len(members)==1 and members[0].isfile() and members[0].size<16000,'Invalid cohost image marker')
                raw=tar.extractfile(members[0]).read()
            marker=json.loads(raw)
            need(hashlib.sha256(raw).hexdigest()==c['markerSha256'] and marker['service']==role and
                 marker['sourceMapSha256']==c['sourceMapSha256'],'Cohost image source marker differs')
            if role in WORKERS:
                snap=self.fence(role,True).snapshot(self.ticket)
                need(snap['paused'] is True and snap['activeWork']==0 and snap['uncertainWork']==0,'Worker ran before acceptance')
        end=min(self.clock()+60,self.plan['expiresAt'])
        while self.clock()<end:
            v=self.inspect('api')
            if v['State'].get('Health',{}).get('Status')=='healthy':break
            time.sleep(2)
        else:raise ValueError('Local-database API did not become healthy')
        self.resume_proof=digest({'ticket':self.ticket,'target':self.plan['target'],'newIds':self.new_ids})

    def resume_writers(self, p=None):
        for role in WORKERS:
            self.authority()
            image=self.plan['target']['services'][role]['imageId']
            self.fence(role,True).resume(self.ticket,self.resume_proof,
                lambda t,r,i,h:t==self.ticket and r==role and i==image and h==self.resume_proof)

    def verify_resumed(self, p=None):
        for role,c in self.plan['target']['services'].items():
            v=self.inspect(role);self.binding.inspect(role,v,c['sourceMapSha256'])
            need(v['Id']==self.new_ids[role] and v['State']['Running'] is True and v['RestartCount']==0,
                 'Service changed after resume')
            if role in WORKERS:
                with self.fence(role,True).locked():f=self.fence(role,True).read()
                need(f['paused'] is False and not f['uncertain'],'Worker intake did not resume')
        # Verify effective code+pool and socket target through each role's actual
        # SQLAlchemy engine. Only a readonly metadata query; no business action.
        probe="""import json
from sqlalchemy import text
from app.database import get_engine
e=get_engine()
with e.connect() as c:
 with c.begin():
  c.execute(text('SET TRANSACTION READ ONLY'))
  r=c.execute(text("SELECT current_database(),inet_server_addr(),current_setting('application_name')")).one()
print(json.dumps({'db':r[0],'socket':r[1] is None,'applicationName':r[2],'poolSize':e.pool.size(),'overflowLimit':e.pool._max_overflow}))
"""
        for role in ROLES:
            actual=json.loads(self.command(['docker','exec',self.new_ids[role],'python','-c',probe]))
            need(actual=={'db':'kinu_test','socket':True,'applicationName':'kinu-'+role,
                          'poolSize':6 if role=='api' else 2,'overflowLimit':2 if role=='api' else 0},
                 'Application engine did not use target socket/pool')
        return cohost_plan.expected(self.plan)

    def create_backup(self, p=None):
        # Release only the data-operation lock before the new backup acquires its
        # shared lock; the services-CD host mutex/shared GitHub lock stay held.
        fcntl.flock(self.oplock,fcntl.LOCK_UN);self.oplock.close();self.oplock=None
        report=json.loads(self.command(['python3','/opt/kinu/ops/backup-local-postgres.py'],300,
                         env={'KINUTEST_APP_SECRET':SECRET,'KINUTEST_BUCKET':BUCKET,
                              'KINUTEST_APP_SECRET_VERSION_ID':self.plan['target']['appSecretVersionId']}))
        need(report.get('backupCompleted') is True and report.get('encryptedBeforeUpload') is True and
             report.get('offHostSizeVerified') is True and report.get('latestDeletionJournalPublished') is True,
             'New off-host backup failed; retain RDS')
        self.command(['systemctl','enable','--now','kinu-local-db-backup.timer'])
        self.command(['systemctl','start','kinu-test-backup.timer'])
        return {'backupCipherSha256':report['ciphertextSha256'],'backupKey':report['objectKey']}

    def close(self):
        if self.snapshot is not None:
            try:self.snapshot.stdin.close();self.snapshot.wait(timeout=10)
            except Exception:pass
        for name in self.helpers:
            r=self.run(['docker','inspect',name],capture_output=True,timeout=10)
            if r.returncode:continue
            own=json.loads(r.stdout)[0]
            need(own['Name']=='/'+name and own['Config'].get('Labels',{}).get('kinu.cohost.ticket')==self.ticket,
                 'Refusing to clean unrelated helper')
            r=self.run(['docker','rm','--force',own['Id']],capture_output=True,timeout=15)
            need(r.returncode==0,'Owned cohost helper cleanup incomplete')
        if getattr(self,'oplock',None) is not None:self.oplock.close()
        # Original stopped containers, final dump, RDS, new PGDATA and private
        # transaction evidence are deliberately retained for reviewed recovery.
