"""Fixed recovery preparation using the existing root-owned executor mechanism.

No application container starts/stops, database writes, IAM or paid resources.
Keep the original failed service transaction and all previous executor files.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

ROOT = Path('/opt/kinu/cd')
PLAN_ID = 'KT-SANDBOX-PENDING-RUNTIME-20261211'
INPUT = ROOT/'preparations'/PLAN_ID


def need(ok, message):
    if not ok: raise ValueError(message)


def canonical(value):
    return (json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n').encode()


def sha(raw): return hashlib.sha256(raw).hexdigest()


def protected(path, limit=256000):
    path=Path(path)
    for parent in [path,*path.parents]:
        s=parent.lstat()
        need(s.st_uid==0 and not stat.S_ISLNK(s.st_mode) and not s.st_mode&0o022,'Protected input changed')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as stream:
        s=os.fstat(stream.fileno())
        need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and 0<s.st_size<=limit,'Invalid input file')
        raw=stream.read(limit+1)
    need(len(raw)<=limit,'Input limit exceeded')
    return raw


def atomic(path, raw):
    fd,name=tempfile.mkstemp(prefix='.sandbox-executor-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            os.fchmod(stream.fileno(),0o600);stream.write(raw);stream.flush();os.fsync(stream.fileno())
        os.replace(name,path)
        fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
    finally:
        if os.path.exists(name):os.unlink(name)


def check_authority(state, plan, plan_sha):
    active=state.get('active') or {}
    recovery=state.get('serviceRecovery',{}).get('sandboxPendingUpdate',{})
    before=dict(active.get('publishedBefore',{}));current=dict(state.get('published',{}))
    before.pop('recoveryRequired',None);current.pop('recoveryRequired',None)
    need(state.get('authority')=='github' and state.get('enabled') is True and
         state.get('macPublisherEnabled') is False and state['published'].get('recoveryRequired') is False and
         active.get('phase')=='services-recovery-required' and active.get('ticket')==plan['failedTicket'] and
         active.get('resultId')==plan['failedCommand'] and active.get('index')==0 and active.get('results')==[] and
         before==current and recovery.get('stage')=='install-prepared' and
         recovery.get('originalIntakeRestored') is True and recovery.get('originalPublishedRestored') is True and
         recovery.get('sourceCorrectionPending') is True and recovery.get('installationPlanSha256')==plan_sha and
         recovery.get('sourceCommit')==state.get('serviceController',{}).get('sourceCommit') and
         recovery.get('installationPlan')==plan,'Original recovery authority changed')


def command(args):
    need(args[:2]==['docker','inspect'] or args[:3]==['docker','image','inspect'],
         'Preparation can only inspect Docker')
    result=subprocess.run(args,capture_output=True,timeout=30)
    need(result.returncode==0 and len(result.stdout)<4000000,'Read-only Docker inspection failed')
    return result.stdout


def install():
    need(os.geteuid()==0,'Root preparation required');os.umask(0o077);sys.dont_write_bytecode=True
    raw=protected(INPUT/'plan.json');plan=json.loads(raw);plan_sha=sha(raw)
    need(plan['plan']==PLAN_ID and plan['instance']=='i-0822339ee16c1a738' and
         plan['servicesMayRestart'] is False and plan['iamChanges'] is False and plan['paidResources'] is False,
         'Preparation scope changed')
    previous=json.loads(protected(ROOT/'executor-activation.json'))
    need(previous==plan['previousRuntime'] and sha(protected(ROOT/'host_executor.py'))==previous['loaderSha256'] and
         plan['loaderSha256']==previous['loaderSha256'],'Current loader changed')
    sys.path.insert(0,str(ROOT/'executors'/previous['bundleSha256']))
    from host_github import HostGitReader,read_authority
    from bootstrap_host import normalized_configuration
    loader_scope={'__name__':'verified_current_loader'}
    exec(compile(protected(ROOT/'host_executor.py'),'current-loader','exec'),loader_scope)
    reader=HostGitReader()
    def authority():
        state,_=read_authority(reader);check_authority(state,plan,plan_sha)
    def baseline():
        for role,b in plan['baseline'].items():
            c=json.loads(command(['docker','inspect','kinu-tabi-test-'+role+'-1']))[0]
            need(c['Id']==b['containerId'] and c['Image']==b['imageId'] and c['State']['Running'] is True and
                 c['State']['Paused'] is False and c['State']['StartedAt']==b['startedAt'] and
                 c['RestartCount']==b['restarts'] and sha(canonical(normalized_configuration(c,role)))==b['configurationSha256'] and
                 c['Config']['Labels']['com.docker.compose.project.config_files'].split(',')==b['composeOrder'] and
                 all(sha(protected(path))==h for path,h in b['composeFiles'].items()),'Service baseline changed')
            if role=='api':need(c['State']['Health']['Status']=='healthy','API health changed')
            else:
                fence=json.loads(protected(ROOT/'worker-fences'/role/'state.json'))
                need(fence['paused'] is False and not fence['uncertain'],'Original worker is not safely restored')
    authority();baseline()
    manifest_raw=protected(INPUT/'manifest.json');manifest=json.loads(manifest_raw)
    need(sha(manifest_raw)==plan['bundleSha256'],'Manifest changed')
    sources={name:protected(INPUT/(name+'.py')) for name in manifest['modules']}
    loader_scope['verify_package'](manifest,sources)
    need({name:sha(value) for name,value in sources.items()}==plan['moduleHashes'],'Reviewed module set changed')
    archive=protected(ROOT/'artifacts'/(plan['archiveSha256']+'.docker.tar.gz'),512000000)
    need(len(archive)==plan['archiveBytes'] and sha(archive)==plan['archiveSha256'],'Preserved image archive changed')
    for role,image_id in plan['candidateImages'].items():
        candidate,original=json.loads(command(['docker','image','inspect',image_id,plan['baseline'][role]['imageId']]))
        need(candidate['Id']==image_id and candidate['Config']==original['Config'] and
             candidate['Architecture']=='arm64' and candidate['Os']=='linux','Candidate image changed')
    destination=ROOT/'executors'/plan['bundleSha256']
    need(not destination.exists(),'Already attempted; inspect without retry')
    authority();baseline();destination.mkdir(mode=0o700)
    atomic(destination/'installation-intent.json',raw)
    for name,value in sources.items():atomic(destination/(name+'.py'),value)
    atomic(destination/'manifest.json',manifest_raw)
    atomic(destination/'previous-activation.json',canonical(previous))
    authority();baseline()
    activation=dict(previous,bundleSha256=plan['bundleSha256'])
    atomic(ROOT/'executor-activation.json',canonical(activation))
    need(json.loads(protected(ROOT/'executor-activation.json'))==activation,'Activation readback changed')
    baseline();authority()
    result={'plan':PLAN_ID,'planSha256':plan_sha,'bundleSha256':plan['bundleSha256'],
        'loaderSha256':plan['loaderSha256'],'runtimeDocument':plan['runtimeDocument'],
        'archiveSha256':plan['archiveSha256'],'images':plan['candidateImages'],'imagesLoaded':True,
        'executorEnabled':True,'servicesUnchanged':True,'privateKeyExported':False,
        'workersPublished':False,'failedTicket':plan['failedTicket'],'recoveryLockRetained':True}
    atomic(destination/'installation-result.json',canonical(result));print(json.dumps(result))


def main():
    need(os.geteuid()==0,'Root preparation required')
    fd=os.open(ROOT/'host.lock',os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);install()


if __name__=='__main__':main()
