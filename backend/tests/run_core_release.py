"""Orchestrate fresh, isolated PostgreSQL checks; never changes the live checkout/DB."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
STAMP=datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
OUT=ROOT/'docs'/('core-acceptance-'+STAMP)
OUT.mkdir(parents=True,exist_ok=False)
COMPOSE=['docker','compose','-f','compose.yaml','-f','compose.acceptance.yaml']
JOBS=[('schema','schema_check','tests.verify_schema',False),('api','api_schema_check','tests.verify_api',False),
      ('booking','step5_check','tests.verify_booking',False),('orders','step6_check','tests.verify_orders',False),
      ('lifecycle','lifecycle_step6_check','tests.verify_lifecycle',False),('photography','photography_check','tests.verify_photography',False),
      ('new_catalog','outfit_catalog_check','tests.verify_outfit_catalog',False),('looks','looks_check','tests.verify_saved_looks',True),
      ('notifications','notifications_check','tests.verify_notifications',False),('mail_tool','mail_delivery_check','tests.verify_mail_acceptance',False),
      ('website_ai','try_on_check','tests.verify_try_on',True),('mcp','mcp_try_on_check','tests.verify_mcp_try_on',True)]
REPORT={'baselineBackup':'KT-20261023-001-pre-core-acceptance','migrationTarget':'0017_merge_catalog_quota','externalCallsEnabled':False,'results':[]}

def execute(args,env,log):
    result=subprocess.run(args,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    with log.open('a') as output:output.write(result.stdout)
    return result

for label,suffix,module,self_migrates in JOBS:
    name=f'kinu_r_{STAMP}_{suffix}'
    env={**os.environ,'ACCEPTANCE_DATABASE':name}
    log=OUT/(label+'.log')
    subprocess.run(['docker','compose','exec','-T','db','sh','-c','createdb -U "$POSTGRES_USER" "$1"','sh',name],cwd=ROOT,check=True,capture_output=True)
    base=COMPOSE+['run','--rm','--no-deps','acceptance']
    if not self_migrates:
        result=execute(base+['alembic','upgrade','head'],env,log)
        if result.returncode:
            REPORT['results'].append({'suite':label,'database':name,'passed':False,'phase':'migration','log':str(log)})
            print('FAIL '+label+' migration',flush=True);continue
    result=execute(base+['python','-m',module],env,log)
    entry={'suite':label,'database':name,'passed':result.returncode==0,'log':str(log),'summary':result.stdout[-700:]}
    REPORT['results'].append(entry)
    print(('PASS ' if entry['passed'] else 'FAIL ')+label,flush=True)
    (OUT/'report.json').write_text(json.dumps(REPORT,ensure_ascii=False,indent=2)+'\n')
REPORT['passed']=all(r['passed'] for r in REPORT['results'])
REPORT['suiteCount']=len(REPORT['results'])
(OUT/'report.json').write_text(json.dumps(REPORT,ensure_ascii=False,indent=2)+'\n')
print('REPORT '+str(OUT/'report.json'),flush=True)
sys.exit(0 if REPORT['passed'] else 1)
