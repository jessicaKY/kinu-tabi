"""Save the exact reviewed service candidate to a new cd/* branch, never activate."""
import argparse
import base64
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from archive_current import api, read_state, write_state, ROOT, OUT, SOURCE
from save_aws_candidate import require

OWNER='01a1cd22-a544-7061-aeda-40b0d9543d85'
BRANCH='cd/services-cicd-20261112'
PARENT='5dc89d7dc91ef740951e185644da4a58b802e7af'
CATALOG=OUT/'services-cicd-save-candidate.json'

def collect():
    raw=CATALOG.read_bytes();manifest=json.loads(raw)
    require(manifest['branch']==BRANCH and manifest['parent']==PARENT
            and manifest['repository']=='jessicaKY/kinu-tabi','候選目的地不符')
    files={}
    for target,entry in manifest['paths'].items():
        require(target=='.github/workflows/aws-services-cd.yml' or target.startswith('tools/github-services/'),
                '包含範圍外遠端路徑')
        require('..' not in Path(target).parts,'遠端路徑不符')
        path=(ROOT/entry['local']).resolve()
        require(path.is_relative_to(ROOT/'ops/cd-services') or path.is_relative_to(OUT)
                or path==ROOT/'ops/task-notes/KT-AWS-PREP-20261112.md','來源超出候選範圍')
        data=path.read_bytes();data.decode('utf8')
        require(len(data)==entry['bytes'] and hashlib.sha256(data).hexdigest()==entry['sha256'],'候選內容已改，須重審')
        files[target]=data
    require(len(files)==manifest['files'] and sum(map(len,files.values()))==manifest['bytes'],'候選清單不符')
    return manifest,files,hashlib.sha256(raw).hexdigest()

def main():
    p=argparse.ArgumentParser();p.add_argument('--save-approved-manifest-sha256');args=p.parse_args()
    manifest,files,sha=collect()
    if args.save_approved_manifest_sha256:
        require(args.save_approved_manifest_sha256==sha,'本人批准批次hash不符')
    state,revision=read_state()
    require(state.get('authority')=='github' and state.get('enabled') is True and state.get('macPublisherEnabled') is False,'權威不符')
    require(state['active'] is None and not state['published']['recoveryRequired'],'共用鎖使用中')
    require(state['published']['sourceCommit']==SOURCE,'正式基準已變')
    refs={name:api('GET','git/ref/heads/'+name)['object']['sha'] for name in ['main','server/current','cd/aws-preparation-20261112']}
    require(refs['main']==SOURCE and refs['cd/aws-preparation-20261112']==PARENT,'來源已變')
    require(api('GET','git/matching-refs/heads/'+BRANCH)==[],'分支已存在，先核對，不覆蓋')
    require(api('GET','pulls?state=open&head=jessicaKY%3Acd%2Fservices-cicd-20261112')==[],'已有PR可能觸發CI')
    def remote(path,ref=PARENT):return base64.b64decode(api('GET','contents/'+path+'?ref='+ref)['content']).decode()
    for ref in (PARENT,SOURCE):
        require(json.loads(remote('react/vercel.json',ref))['git']['deploymentEnabled']['cd/*'] is False,'保存分支未排除部署')
    parent=api('GET','git/commits/'+PARENT)
    tree=api('GET','git/trees/'+parent['tree']['sha']+'?recursive=1')
    require(not tree['truncated'],'來源清單不完整')
    workflows=sorted(x['path'] for x in tree['tree'] if x['path'].startswith('.github/workflows/') and x['type']=='blob')
    require(workflows==['.github/workflows/ci.yml','.github/workflows/frontend-cd.yml',
            '.github/workflows/release-evidence.yml','.github/workflows/services-cd.yml'],'workflow集合已變')
    for path in workflows:
        body=remote(path)
        if path.endswith('/ci.yml'):require("branches: ['ci/**']" in body and 'workflow_run:' not in body,'CI觸發條件已變')
        else:require('\n  workflow_dispatch:' in body and all(x not in body for x in ['\n  push:','\n  pull_request:','\n  workflow_run:']),'已有自動觸發workflow')
    new=files['.github/workflows/aws-services-cd.yml'].decode()
    require('\n  workflow_dispatch:' in new and all(x not in new for x in ['\n  push:','\n  pull_request:','\n  workflow_run:']),'新候選含自動觸發')
    preflight={'ready':True,'branch':BRANCH,'files':len(files),'bytes':manifest['bytes'],'manifestSha256':sha,'preflightCloudWrites':0}
    if not args.save_approved_manifest_sha256:
        (OUT/'services-cicd-save-preflight.json').write_text(json.dumps(preflight,indent=2)+'\n')
        print(json.dumps(preflight));return
    lock={'owner':OWNER,'phase':'service-candidate-source-save','branch':BRANCH,'manifestSha256':sha,
          'startedAtUTC':datetime.now(timezone.utc).isoformat()}
    with (OUT/'services-cicd-save-intent.json').open('x') as f:json.dump({'lock':lock,'refs':refs},f,indent=2)
    state['active']=lock
    write_state(state,revision,'Reserve shared lock for approved service CI/CD candidate source save')
    tree=api('POST','git/trees',{'base_tree':parent['tree']['sha'],'tree':[
        {'path':p,'mode':'100644','type':'blob','content':data.decode()} for p,data in files.items()]})
    commit=api('POST','git/commits',{'tree':tree['sha'],'parents':[PARENT],
        'message':'Save service CI/CD candidates and verified AWS identity; no activation'})
    api('POST','git/refs',{'ref':'refs/heads/'+BRANCH,'sha':commit['sha']})
    require(api('GET','git/ref/heads/'+BRANCH)['object']['sha']==commit['sha'],'保存分支讀回不符')
    actual=api('GET','git/trees/'+tree['sha']+'?recursive=1');require(not actual['truncated'],'保存清單截斷')
    blobs={x['path']:x['sha'] for x in actual['tree'] if x['type']=='blob'}
    for p,data in files.items():require(blobs[p]==hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest(),'遠端blob不符')
    require(all(api('GET','git/ref/heads/'+name)['object']['sha']==value for name,value in refs.items()),'其他分支已變')
    require(api('GET','actions/runs?head_sha='+commit['sha'])['total_count']==0,'意外觸發Actions')
    current,revision=read_state();require(current['active']==lock and current['published']==state['published'],'共用狀態已變，保留鎖')
    proof=dict(preflight,commit=commit['sha'],filesVerified=len(files),savedAtUTC=datetime.now(timezone.utc).isoformat(),
               sourceSaved=True,actionsRunsAtCheck=0,activation=False)
    current['serviceCicdCandidate']=proof;current['active']=None
    write_state(current,revision,'Complete source-only service CI/CD candidate archive')
    final,_=read_state();require(final['active'] is None and final['serviceCicdCandidate']==proof,'完成讀回不符')
    (OUT/'services-cicd-save-result.json').write_text(json.dumps(proof,indent=2)+'\n')
    print(json.dumps(proof))

if __name__=='__main__':main()
