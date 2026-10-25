"""Guarded additive reference release; no provider calls, env edits or frontend copy."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import urllib.request

BUNDLE = Path(__file__).resolve().parent
CURRENT = Path('/opt/kinu/current')
ROOT = Path('/opt/kinu/runtime/selected-outfit-release') / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
VERSION = 'KT-20261023-selected-outfits-v1'


def run(args, cwd=None):
    result = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if result.returncode:
        (ROOT/'private-error.log').write_text(result.stdout+result.stderr)
        raise RuntimeError('Release failed; private host error retained')
    return result.stdout.strip()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic(path, content):
    temporary=path.with_name(path.name+'.selected-outfit-tmp')
    shutil.copy2(path,temporary)
    temporary.write_text(content)
    os.replace(temporary,path)


def main():
    os.umask(0o077);ROOT.mkdir(parents=True)
    baseline=json.loads((BUNDLE/'baseline.json').read_text())
    assert json.loads((BUNDLE/'acceptance.json').read_text())['passed']
    before=json.loads(run(['docker','inspect','kinu-tabi-test-api-1']))[0]
    assert before['Config']['Image']=='kinu-tabi-release:KT-20261023-media-retention-v1'
    before_env=digest(Path('/opt/kinu/runtime/app.env'))
    web=Path('/opt/kinu/current/web')
    before_web={str(p.relative_to(web)):digest(p) for p in web.rglob('*') if p.is_file()}
    for name, expected in baseline.items():
        target=ROOT/('before-'+name)
        run(['docker','cp','kinu-tabi-test-api-1:/app/app/'+name,str(target)])
        assert digest(target)==expected,'Source changed: '+name
    safety="""from app.database import get_engine
from sqlalchemy import text
with get_engine().connect() as c:
 assert c.execute(text('SELECT current_database()')).scalar_one()=='kinu_test'
 assert c.execute(text("SELECT count(*) FROM ai_try_on.jobs WHERE status IN ('QUEUED','PROCESSING','UNKNOWN')")).scalar_one()==0,'Pending AI jobs; do not restart'
"""
    run(['docker','exec','kinu-tabi-test-api-1','python','-c',safety])
    run(['systemctl','start','kinu-test-backup.service'])
    mounts={m['Destination']:Path(m['Source']) for m in before['Mounts']}
    assets=mounts['/app/data/try-on-assets']
    shutil.copy2(assets/'garments.json',ROOT/'garments.before.json')
    original_env=(CURRENT/'.env').read_text()
    (ROOT/'compose-env.before.private').write_text(original_env)
    shutil.copytree(BUNDLE/'app',ROOT/'app')
    shutil.copytree(BUNDLE/'migrations',ROOT/'migrations')
    (ROOT/'Dockerfile').write_text('FROM '+before['Config']['Image']+'\nCOPY app/ /app/app/\nCOPY migrations/ /app/migrations/\n')
    run(['docker','build','--network=none','--pull=false','-t','kinu-tabi-release:'+VERSION,str(ROOT)])
    new_catalog=json.loads((BUNDLE/'assets/garments.json').read_text())
    for garment in new_catalog:
        for ref in garment.get('outfitReferences',[]):
            source=BUNDLE/'assets'/ref['file'];assert digest(source)==ref['sha256']
            destination=assets/ref['file']
            if destination.exists():assert digest(destination)==ref['sha256']
            else:shutil.copy2(source,destination)
    changed=False
    try:
        run(['docker','exec','kinu-tabi-test-api-1','python','-c',safety])
        assert (CURRENT/'.env').read_text()==original_env
        assert sum(line.startswith('RELEASE_VERSION=') for line in original_env.splitlines())==1
        changed=True
        atomic(assets/'garments.json',(BUNDLE/'assets/garments.json').read_text())
        atomic(CURRENT/'.env','\n'.join('RELEASE_VERSION='+VERSION if line.startswith('RELEASE_VERSION=') else line for line in original_env.splitlines())+'\n')
        run(['docker','compose','run','--rm','--no-deps','migrate'],cwd=CURRENT)
        run(['docker','compose','up','-d','--no-deps','api','try-on-worker'],cwd=CURRENT)
        for attempt in range(40):
            try:
                with urllib.request.urlopen('http://127.0.0.1:8000/api/try-on/garments',timeout=5) as response:
                    rows=json.load(response)['data']
                assert sum(len(r['outfitPreviews']) for r in rows)==12
                break
            except Exception:
                if attempt==39:raise
                time.sleep(1)
        assert digest(Path('/opt/kinu/runtime/app.env'))==before_env
        assert {str(p.relative_to(web)):digest(p) for p in web.rglob('*') if p.is_file()}==before_web
        result={'passed':True,'image':'kinu-tabi-release:'+VERSION,'previousImage':before['Config']['Image'],
            'schema':'0018_selected_outfit_reference','presetReferences':12,'runtimeEnvUnchanged':True,
            'awsFrontendFilesUnchanged':len(before_web),'googleCallsByRelease':0,'rollbackDirectory':str(ROOT),
            'oldAssetsAndJobsPreserved':True}
        (ROOT/'publication.json').write_text(json.dumps(result,indent=2))
        print(json.dumps(result))
    except Exception:
        if changed:
            atomic(CURRENT/'.env',original_env)
            atomic(assets/'garments.json',(ROOT/'garments.before.json').read_text())
            run(['docker','compose','up','-d','--no-deps','api','try-on-worker'],cwd=CURRENT)
        raise


if __name__=='__main__':main()
