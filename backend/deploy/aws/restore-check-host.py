"""Restore the first S3 test dump into a new, unserved database; never overwrite live."""
import json
import os
from pathlib import Path
import subprocess
from datetime import datetime,timezone

os.umask(0o077)
def secret(arn):
    return json.loads(subprocess.check_output(['aws','secretsmanager','get-secret-value','--secret-id',arn,'--region','ap-east-2','--query','SecretString','--output','text'],text=True))
app=secret(os.environ['KINUTEST_APP_SECRET']);master=secret(os.environ['KINUTEST_DATABASE_SECRET'])
assert app['POSTGRES_DB']=='kinu_test'
name='kinu_restore_'+datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')
assert name!='kinu_test'
root=Path('/opt/kinu/runtime/backups');dump=root/'restore-from-s3.dump'
subprocess.run(['aws','s3','cp','s3://'+os.environ['KINUTEST_BUCKET']+'/backups/kinu-test-20261022T171240Z.dump',str(dump),'--region','ap-east-2','--only-show-errors'],check=True)
image='kinu-tabi-release:KT-20261023-core-accepted'
payload={'app':app,'master':master,'restoreDatabase':name}
create=r'''
import json,sys,psycopg
from psycopg import sql
p=json.load(sys.stdin);a=p['app'];m=p['master'];name=p['restoreDatabase'];assert name.startswith('kinu_restore_') and name!='kinu_test'
with psycopg.connect(host=a['DB_HOST'],dbname='postgres',user=m['username'],password=m['password'],sslmode='verify-full',sslrootcert='/app/certs/rds-global-bundle.pem',autocommit=True) as c:
    c.execute(sql.SQL('CREATE DATABASE {} OWNER {} TEMPLATE template0').format(sql.Identifier(name),sql.Identifier('kinuapp')))
'''
subprocess.run(['docker','run','--rm','-i','--network','host',image,'python','-c',create],input=json.dumps(payload),text=True,check=True)
env={**os.environ,'PGPASSWORD':app['POSTGRES_PASSWORD'],'PGSSLMODE':'verify-full','PGSSLROOTCERT':'/backup/rds-ca.pem'}
subprocess.run(['docker','run','--rm','--network','host','--env','PGPASSWORD','--env','PGSSLMODE','--env','PGSSLROOTCERT','--volume',str(root)+':/backup:ro','postgres:16-bookworm','pg_restore','--host',app['DB_HOST'],'--username','kinuapp','--dbname',name,'--exit-on-error','--clean','--if-exists','--no-owner','--no-acl','--no-password','/backup/restore-from-s3.dump'],env=env,check=True)
verify=r'''
import json,sys,hashlib,psycopg
from psycopg import sql
from sqlalchemy import create_engine,URL
from app.retention import apply_deletions
p=json.load(sys.stdin);a=p['app'];n=p['restoreDatabase'];assert n.startswith('kinu_restore_') and n!='kinu_test'
kw=dict(host=a['DB_HOST'],user='kinuapp',password=a['POSTGRES_PASSWORD'],sslmode='verify-full',sslrootcert='/app/certs/rds-global-bundle.pem')
e=create_engine(URL.create('postgresql+psycopg',username='kinuapp',password=a['POSTGRES_PASSWORD'],host=a['DB_HOST'],database=n),connect_args={'sslmode':'verify-full','sslrootcert':'/app/certs/rds-global-bundle.pem'})
applied=apply_deletions(e);e.dispose();out={}
with psycopg.connect(dbname='kinu_test',**kw) as source,psycopg.connect(dbname=n,**kw) as restored:
    assert restored.execute('SELECT version_num FROM alembic_version').fetchone()[0]=='0017_merge_catalog_quota'
    for table in ['stores','kimonos','belts','kimono_inventory','belt_inventory','inventory_units']:
        query=sql.SQL('SELECT to_jsonb(t)::text FROM {} t ORDER BY to_jsonb(t)::text').format(sql.Identifier(table))
        left=source.execute(query).fetchall();right=restored.execute(query).fetchall();assert left==right,table
        out[table]={'rows':len(right),'sha256':hashlib.sha256(json.dumps(right).encode()).hexdigest()}
    assert restored.execute('SELECT count(*) FROM kimonos WHERE is_active').fetchone()[0]==6
    assert restored.execute('SELECT count(*) FROM belts WHERE is_active').fetchone()[0]==3
    assert restored.execute('SELECT count(*) FROM bookings').fetchone()[0]==0
print(json.dumps({'restoredFromPrivateS3':True,'restoreDatabase':n,'sourceDatabaseOverwritten':False,'latestDeletionJournalApplied':applied,'matches':out}))
'''
r=subprocess.run(['docker','run','--rm','-i','--network','host','--volume','/opt/kinu/runtime/retention:/app/data/retention:ro',image,'python','-c',verify],input=json.dumps(payload),text=True,capture_output=True,check=True)
print(r.stdout)
(root/'restore-evidence.json').write_text(r.stdout)
