"""SSM host helper: read AWS secrets without logging; initialize only kinu_test."""
import json
import os
from pathlib import Path
import subprocess

IMAGE='kinu-tabi-release:KT-20261023-core-accepted'

def get_secret(arn):
    value=subprocess.check_output(['aws','secretsmanager','get-secret-value','--secret-id',arn,'--region','ap-east-2','--query','SecretString','--output','text'],text=True)
    return json.loads(value)

master=get_secret(os.environ['KINUTEST_DATABASE_SECRET'])
app=get_secret(os.environ['KINUTEST_APP_SECRET'])
assert app['POSTGRES_DB']=='kinu_test' and app['POSTGRES_USER']=='kinuapp'
assert app['TAPPAY_ENABLED']=='false' and app['TRY_ON_ENABLED']=='false'
script=r'''
import json,sys,psycopg
from psycopg import sql
p=json.load(sys.stdin);m=p['master'];a=p['app']
kwargs=dict(host=a['DB_HOST'],port=5432,dbname='kinu_test',user=m['username'],password=m['password'],sslmode='verify-full',sslrootcert='/app/certs/rds-global-bundle.pem',connect_timeout=10)
with psycopg.connect(**kwargs) as c:
    assert c.execute('SELECT current_database()').fetchone()[0]=='kinu_test'
    if not c.execute('SELECT 1 FROM pg_roles WHERE rolname=%s',('kinuapp',)).fetchone():
        c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {}').format(sql.Identifier('kinuapp'),sql.Literal(a['POSTGRES_PASSWORD'])))
    c.execute(sql.SQL('GRANT {} TO {}').format(sql.Identifier('kinuapp'),sql.Identifier(m['username'])))
    c.execute(sql.SQL('ALTER DATABASE {} OWNER TO {}').format(sql.Identifier('kinu_test'),sql.Identifier('kinuapp')))
    c.execute('REVOKE CREATE ON SCHEMA public FROM PUBLIC')
kwargs.update(user='kinuapp',password=a['POSTGRES_PASSWORD'])
with psycopg.connect(**kwargs) as c:
    assert c.execute('SELECT current_user').fetchone()[0]=='kinuapp'
    assert c.execute('SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()').fetchone()[0]
print('Dedicated application role and verified TLS connection passed')
'''
subprocess.run(['docker','run','--rm','-i','--network','host',IMAGE,'python','-c',script],input=json.dumps({'master':master,'app':app}),text=True,check=True)
allowed={'DB_HOST','DB_PORT','POSTGRES_DB','POSTGRES_USER','POSTGRES_PASSWORD','PGSSLMODE','PGSSLROOTCERT','FIREBASE_PROJECT_ID','FIREBASE_WEB_API_KEY','VOUCHER_SIGNING_SECRET','WEB_BASE_URL','TAPPAY_ENABLED','TAPPAY_ENVIRONMENT','TRY_ON_ENABLED','MCP_ENABLED','SMTP_HOST','SMTP_PORT','SMTP_FROM','SMTP_USER','SMTP_PASSWORD','BOOTSTRAP_ADMIN_EMAIL'}
assert set(app)-allowed <= {'environment'}
p=Path('/opt/kinu/runtime/app.env')
fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
with os.fdopen(fd,'w') as f:
    for key in sorted(allowed & set(app)):
        value=str(app[key])
        if any(c in value for c in ('\n','\r','\x00')):raise RuntimeError('Invalid environment value')
        f.write(key+'='+json.dumps(value)+'\n')
os.chmod(p,0o600)
subprocess.run(['docker','compose','run','--rm','migrate'],cwd='/opt/kinu/current',check=True)
# Import approved seeds only; importer preserves existing rows and operator changes.
subprocess.run(['docker','compose','run','--rm','migrate','python','-m','app.seed_database'],cwd='/opt/kinu/current',check=True)
for module,options in [('app.import_outfit_catalog',['--manifest','/app/data/catalog/outfit-preview-manifest.json','--inventory','/app/data/catalog/outfit-inventory-2026-10-22.json']),('app.import_belt_previews',['--manifest','/app/data/catalog/female-belt-combinations-v1.json','--inventory','/app/data/catalog/female-belt-inventory-v1.json','--public-root','/app/public'])]:
    cmd=['docker','compose','run','--rm','--volume','/opt/kinu/current/web:/app/public:ro','migrate','python','-m',module,*options,'--actor','aws-test-release-20261023']
    subprocess.run(cmd,cwd='/opt/kinu/current',check=True)
print('Test database migrated and approved catalog imported; API not started until HTTPS')
