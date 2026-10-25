"""Backup then update only local API/try-on worker, with unchanged environment."""
from datetime import datetime, timezone
import hashlib,json,os
from pathlib import Path
import shutil,subprocess,time
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT.parent/'backups/runtime-private'/('selected-outfit-local-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
os.umask(0o077);OUT.mkdir(parents=True)

def run(args, binary=False):
    r=subprocess.run(args,cwd=ROOT,capture_output=True,text=not binary)
    if r.returncode:
        (OUT/'error.private.log').write_bytes(r.stdout+r.stderr if binary else (r.stdout+r.stderr).encode())
        raise RuntimeError('Local update stopped; private error retained')
    return r.stdout

before={service:json.loads(run(['docker','inspect','kinu-tabi-local-'+service+'-1']))[0] for service in ['api','try-on-worker']}
files=before['api']['Config']['Labels']['com.docker.compose.project.config_files'].split(',')
compose=['docker','compose']
for f in files:compose+=['-f',f]
config=json.loads(run(compose+['config','--format','json']))
for service,container in before.items():
    env=dict(e.split('=',1) for e in container['Config']['Env'])
    assert env['DB_HOST']=='db'
    assert all(env.get(k)==str(v) for k,v in config['services'][service]['environment'].items()),'Environment differs; do not restart'
safety="""from app.database import get_engine
from sqlalchemy import text
with get_engine().connect() as c:
 assert c.execute(text("SELECT count(*) FROM ai_try_on.jobs WHERE status IN ('QUEUED','PROCESSING','UNKNOWN')")).scalar_one()==0
"""
run(['docker','exec','kinu-tabi-local-api-1','python','-c',safety])
dump=run(compose+['exec','-T','db','sh','-c','pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc'],binary=True)
(OUT/'before.dump').write_bytes(dump)
media=ROOT/'data/try-on-private/media'
if media.exists():shutil.copytree(media,OUT/'media')
run(compose+['build','api','migrate','try-on-worker'])
run(['docker','exec','kinu-tabi-local-api-1','python','-c',safety])
try:
    run(compose+['run','--rm','--no-deps','migrate'])
    run(compose+['up','-d','--no-deps','api','try-on-worker'])
    for attempt in range(30):
        try:
            check=json.loads(run(['docker','exec','kinu-tabi-local-api-1','python','-c',"import json,urllib.request; print(json.dumps(json.load(urllib.request.urlopen('http://127.0.0.1:8000/api/try-on/garments'))))"]))
            assert sum(len(r['outfitPreviews']) for r in check['data'])==12
            break
        except Exception:
            if attempt==29:raise
            time.sleep(1)
    for service,old in before.items():
        new=json.loads(run(['docker','inspect','kinu-tabi-local-'+service+'-1']))[0]
        assert sorted(old['Config']['Env'])==sorted(new['Config']['Env'])
    result={'passed':True,'schema':'0018_selected_outfit_reference','presetReferences':12,
        'environmentUnchanged':True,'googleCalls':0,'backupDirectory':str(OUT),
        'dumpSHA256':hashlib.sha256(dump).hexdigest()}
    (ROOT/'docs/selected-outfit-local-publication-2026-10-23.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result))
except Exception:
    for old in before.values():run(['docker','tag',old['Image'],old['Config']['Image']])
    run(compose+['up','-d','--no-deps','api','try-on-worker'])
    raise
