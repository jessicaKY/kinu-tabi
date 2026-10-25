"""Publish only reviewed retention changes; preserve live AI/MCP/env/frontend."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import urllib.request

BUNDLE=Path(__file__).resolve().parent
CURRENT=Path('/opt/kinu/current')
RUNTIME=Path('/opt/kinu/runtime')
STAMP=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
ROOT=RUNTIME/'media-retention-release'/STAMP
TAG='kinu-tabi-release:KT-20261023-media-retention-v1'


def run(args, *, input=None, cwd=None):
    result=subprocess.run(args,input=input,cwd=cwd,capture_output=True,text=True)
    if result.returncode:
        (ROOT/'private-error.log').write_text(result.stdout+result.stderr)
        raise RuntimeError('Media publication failed; private host error retained')
    return result.stdout


def atomic(path,content):
    temporary=path.with_name(path.name+'.media-retention-tmp')
    with temporary.open('x') as output:
        output.write(content);output.flush();os.fsync(output.fileno())
    temporary.replace(path)


def health():
    with urllib.request.urlopen('http://127.0.0.1:8000/api/health',timeout=5) as response:return json.load(response)


def main():
    os.umask(0o077);ROOT.mkdir(parents=True,exist_ok=False)
    acceptance=json.loads(Path(os.environ['KINU_MEDIA_ACCEPTANCE_REPORT']).read_text())
    assert acceptance['passed'] and acceptance['syntheticMediaOnly']
    before=json.loads(run(['docker','inspect','kinu-tabi-test-api-1']))[0]
    assert before['Image']==acceptance['testedBaseImage'], 'Running image changed since acceptance'
    runtime_env=RUNTIME/'app.env';runtime_digest=hashlib.sha256(runtime_env.read_bytes()).hexdigest()
    compose_env=CURRENT/'.env';original=compose_env.read_text()
    old_backup=Path('/opt/kinu/ops/backup-host.py')
    shutil.copy2(old_backup,ROOT/'backup-host.before.py')
    (ROOT/'compose-env.before.private').write_text(original)
    before_health=health()
    safety='''import json
from app.database import get_engine
from sqlalchemy import text
with get_engine().connect() as c:
 assert c.execute(text('SELECT current_database()')).scalar_one()=='kinu_test'
 busy=c.execute(text("SELECT count(*) FROM ai_try_on.jobs WHERE status IN ('QUEUED','PROCESSING','UNKNOWN')")).scalar_one()
 assert busy==0,'AI task is pending; leave running services unchanged'
print(json.dumps({'noPendingAiJobs':True}))
'''
    run(['docker','exec','kinu-tabi-test-api-1','python','-c',safety])
    baseline=json.loads((BUNDLE/'baseline-hashes.json').read_text())
    for name,digest in baseline.items():
        target=ROOT/('before-'+name)
        run(['docker','cp','kinu-tabi-test-api-1:/app/app/'+name,str(target)])
        assert hashlib.sha256(target.read_bytes()).hexdigest()==digest
    (ROOT/'Dockerfile').write_text('FROM '+before['Config']['Image']+'\nCOPY app/retention.py /app/app/retention.py\nCOPY app/try_on.py /app/app/try_on.py\n')
    shutil.copytree(BUNDLE/'app',ROOT/'app')
    assert json.loads(run(['docker','image','inspect',before['Config']['Image']]))[0]['Id']==before['Image']
    run(['docker','build','--network=none','--pull=false','-t',TAG,str(ROOT)])
    assert compose_env.read_text()==original and hashlib.sha256(runtime_env.read_bytes()).hexdigest()==runtime_digest
    lines=original.splitlines()
    assert sum(line.startswith('RELEASE_VERSION=') for line in lines)==1
    updated='\n'.join('RELEASE_VERSION=KT-20261023-media-retention-v1' if line.startswith('RELEASE_VERSION=') else line for line in lines)+'\n'
    run(['docker','exec','kinu-tabi-test-api-1','python','-c',safety])
    atomic(compose_env,updated)
    try:
        run(['docker','compose','config','--quiet'],cwd=CURRENT)
        # Other workers keep running. This does not interrupt provider generation.
        run(['docker','compose','up','-d','--no-deps','api'],cwd=CURRENT)
        verified=None
        for attempt in range(30):
            try:
                check=health()
                if check['data']['database']=='connected' and check['meta']['capabilities']==before_health['meta']['capabilities']:
                    verified=check;break
            except Exception:pass
            time.sleep(1)
        assert verified, 'New API did not become healthy with unchanged capabilities'
        assert hashlib.sha256(runtime_env.read_bytes()).hexdigest()==runtime_digest
        atomic(old_backup,(BUNDLE/'backup-host.py').read_text())
        # Reuse the existing approved backup service and its environment/permissions.
        run(['systemctl','start','kinu-test-backup.service'])
        assert run(['systemctl','show','kinu-test-backup.service','--property=Result','--value']).strip()=='success'
        evidence={'publishedAtUTC':datetime.now(timezone.utc).isoformat(),'passed':True,
                  'image':TAG,'previousImage':before['Config']['Image'],'runtimeEnvUnchanged':True,
                  'frontendChanged':False,'capabilitiesUnchanged':True,'newDatabaseMigration':False,
                  'backupNowIncludesPrivateMedia':True,'backupServiceResult':'success',
                  'existingDailyTimerUnchanged':True,'acceptanceReport':os.environ['KINU_MEDIA_ACCEPTANCE_REPORT'],
                  'rollbackDirectory':str(ROOT)}
        (ROOT/'publication.json').write_text(json.dumps(evidence,indent=2)+'\n')
        print(json.dumps(evidence))
    except Exception:
        # Never restore the app.env baseline: other approved live settings are retained.
        atomic(compose_env,original)
        atomic(old_backup,(ROOT/'backup-host.before.py').read_text())
        run(['docker','compose','up','-d','--no-deps','api'],cwd=CURRENT)
        raise


if __name__=='__main__':
    try:main()
    except Exception as error:
        print(json.dumps({'passed':False,'failureType':type(error).__name__,'privateEvidence':str(ROOT)}))
        raise SystemExit(1)
