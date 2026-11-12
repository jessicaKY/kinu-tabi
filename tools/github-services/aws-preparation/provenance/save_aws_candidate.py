"""One-shot source-only preservation to a new cd/* branch under the shared CAS lock.

No Actions dispatch, main/server ref mutation, deployment, AWS or GCP calls.
Failure leaves intent and lock intact. Never retry a failed save blindly.
"""
import base64
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sys
from archive_current import api, read_state, write_state, ROOT, OUT, SOURCE

OWNER='01a1cd22-a544-7061-aeda-40b0d9543d85'
BRANCH='cd/aws-preparation-20261112'
PARENT='c0e1b88f16beb3049d00c6d48060b44e8afca7ff'
SERVER='3b82c778df3737f62c7cace6f5db3ea4e7790b5d'

def require(ok,message):
    if not ok:raise RuntimeError(message)

def collect():
    files={}
    for p in sorted((ROOT/'ops/cd-services/aws-preparation').iterdir()):
        if p.is_file() and p.suffix in ('.py','.json','.md'):
            files['tools/github-services/aws-preparation/'+p.name]=p.read_bytes()
    for name in ['aws_inventory.py','aws_inventory_result.py','save_aws_candidate.py']:
        files['tools/github-services/aws-preparation/provenance/'+name]=(ROOT/'ops/cd-services'/name).read_bytes()
    for name in ['aws-preparation-metadata.json','aws-restore-inventory.json','aws-preparation-tests.txt']:
        files['tools/github-services/aws-preparation/evidence/'+name]=(OUT/name).read_bytes()
    files['tools/github-services/aws-preparation/evidence/KT-AWS-PREP-20261112.md']=(
        ROOT/'ops/task-notes/KT-AWS-PREP-20261112.md').read_bytes()
    require(b'PREPARATION_ONLY = True' in files['tools/github-services/aws-preparation/host_executor.py'],
            'Preparation-only gate missing')
    require(b'Ran 34 tests' in files['tools/github-services/aws-preparation/evidence/aws-preparation-tests.txt']
            and b'\nOK\n' in files['tools/github-services/aws-preparation/evidence/aws-preparation-tests.txt'],'Missing test evidence')
    return files

def main():
    files=collect();state,revision=read_state()
    require(state.get('authority')=='github' and state.get('enabled') is True and
            state.get('macPublisherEnabled') is False,'Unexpected authority')
    require(state['active'] is None and not state['published']['recoveryRequired'],'Shared lock busy')
    require(state['published']['sourceCommit']==SOURCE,'Published source changed')
    require(api('GET','git/ref/heads/main')['object']['sha']==SOURCE,'Main changed')
    require(api('GET','git/ref/heads/server/current')['object']['sha']==SERVER,'Server source changed')
    require(api('GET','git/ref/heads/cd/services-identity-20261112')['object']['sha']==PARENT,'Parent changed')
    require(api('GET','git/matching-refs/heads/'+BRANCH)==[],'Branch exists; inspect, never overwrite')
    require(api('GET','pulls?state=open&head=jessicaKY%3Acd%2Faws-preparation-20261112')==[],'PR may trigger CI')
    def remote(path,ref=PARENT):
        return base64.b64decode(api('GET','contents/'+path+'?ref='+ref)['content']).decode()
    for ref in (PARENT,SOURCE):
        require(json.loads(remote('react/vercel.json',ref))['git']['deploymentEnabled']['cd/*'] is False,
                'cd branches not excluded from deployment')
    parent=api('GET','git/commits/'+PARENT)
    tree=api('GET','git/trees/'+parent['tree']['sha']+'?recursive=1')
    require(not tree['truncated'],'Tree truncated')
    workflows=sorted(x['path'] for x in tree['tree'] if x['path'].startswith('.github/workflows/') and x['type']=='blob')
    require(workflows==['.github/workflows/ci.yml','.github/workflows/frontend-cd.yml',
            '.github/workflows/release-evidence.yml','.github/workflows/services-cd.yml'],'Workflow set changed')
    for path in workflows:
        body=remote(path)
        if path.endswith('/ci.yml'):
            require("branches: ['ci/**']" in body and 'workflow_run:' not in body,'CI trigger changed')
        else:
            require('\n  workflow_dispatch:' in body and '\n  push:' not in body and
                    '\n  workflow_run:' not in body and '\n  pull_request:' not in body,'Automatic workflow changed')
    manifest={'branch':BRANCH,'parent':PARENT,'publishedFrontend':SOURCE,'owner':OWNER,
        'paths':{p:hashlib.sha256(b).hexdigest() for p,b in files.items()},
        'preparationOnly':True,'localTests':34,'awsPermissionsApplied':False,'hostInstalled':False,
        'imageArchiveCreated':False,'restorePerformed':False,'deployment':False,'newPaidResources':0}
    (OUT/'aws-candidate.json').write_text(json.dumps(manifest,indent=2)+'\n')
    if '--save' not in sys.argv:
        print(json.dumps({'ready':True,'branch':BRANCH,'files':len(files),'deployment':False}));return
    intent_path=OUT/'aws-candidate-intent.json'
    require(not intent_path.exists(),'Existing save intent: inspect, never resend')
    lock={'owner':OWNER,'phase':'aws-preparation-source-save','branch':BRANCH,
          'startedAtUTC':datetime.now(timezone.utc).isoformat()}
    intent={'lock':lock,'parent':PARENT,'manifest':manifest,'phase':'reserve-requested'}
    intent_path.write_text(json.dumps(intent,indent=2)+'\n')
    state['active']=lock
    write_state(state,revision,'Reserve shared lock for AWS preparation source archive only')
    tree=api('POST','git/trees',{'base_tree':parent['tree']['sha'],'tree':[
        {'path':p,'type':'blob','mode':'100644','content':b.decode()} for p,b in files.items()]})
    commit=api('POST','git/commits',{'parents':[PARENT],'tree':tree['sha'],
        'message':'Prepare AWS restore inventory and offline fixed-service release review; no deployment'})
    intent.update(commit=commit['sha'],phase='ref-create-requested')
    intent_path.write_text(json.dumps(intent,indent=2)+'\n')
    api('POST','git/refs',{'ref':'refs/heads/'+BRANCH,'sha':commit['sha']})
    require(api('GET','git/ref/heads/'+BRANCH)['object']['sha']==commit['sha'],'Saved ref differs')
    require(api('GET','git/ref/heads/main')['object']['sha']==SOURCE,'Main changed')
    require(api('GET','git/ref/heads/server/current')['object']['sha']==SERVER,'Server source changed')
    actual=api('GET','git/trees/'+tree['sha']+'?recursive=1')
    require(not actual['truncated'],'Saved tree truncated')
    blobs={x['path']:x['sha'] for x in actual['tree'] if x['type']=='blob'}
    for path,data in files.items():
        require(blobs[path]==hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest(),'Saved blob differs')
    require(api('GET','actions/runs?head_sha='+commit['sha'])['total_count']==0,'Unexpected Actions run')
    result=dict(manifest,commit=commit['sha'],filesVerified=len(files),actionsRunsAtCheck=0,
        savedAtUTC=datetime.now(timezone.utc).isoformat())
    current,revision=read_state()
    require(current['active']==lock and current['published']==state['published'],'Shared state changed')
    current['awsPreparationCandidate']=result;current['active']=None
    write_state(current,revision,'Archive reviewed AWS preparation candidate; services and permissions unchanged')
    final,_=read_state()
    require(final['active'] is None and final['awsPreparationCandidate']==result,'Completion readback differs')
    (OUT/'aws-candidate-result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'saved':True,'commit':commit['sha'],'filesVerified':len(files),'deployment':False}))

if __name__=='__main__':main()
