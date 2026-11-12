"""Prepared fixed host executor. Not installed/enabled by this preparation task.

Only root-reviewed, content-addressed bundles are accepted. SSM receives one hash,
never a script, URL, image tag, compose path, secret, or arbitrary command.
"""
import argparse
from datetime import datetime,timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from release_plan import ROOT, ROLES, Stop, need, digest, full_sha, canonical, compile_plan, assert_host_matches

# Removing this gate requires a separately reviewed live lock/SSM integration release.
# A config flag, SSM environment variable or root invocation cannot enable this candidate.
PREPARATION_ONLY = True

def secure_file(path):
    path=Path(path)
    for parent in [path,*path.parents]:
        st=parent.lstat()
        need(not stat.S_ISLNK(st.st_mode) and st.st_uid==0 and st.st_mode & 0o022==0,
             '執行器、核准資料及父目錄須由root保護，不接受symlink或其他使用者可寫')
    need(stat.S_ISREG(path.stat().st_mode) and path.stat().st_size<256000,'核准檔案型態或大小不符')
    return path.read_bytes()

def command(args):
    # No shell, no output forwarding, no retries, no docker pull/build/login.
    p=subprocess.run(args,capture_output=True,timeout=120,env={
        'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','HOME':'/root','LANG':'C.UTF-8'},cwd=ROOT)
    need(p.returncode==0,'固定主機命令失敗；保留批次狀態，不直接重送')
    return p.stdout

def snapshot(compiled):
    c=json.loads(command(['docker','inspect',compiled['container']]))[0]
    image=json.loads(command(['docker','image','inspect',compiled['candidateImage']]))[0]
    files=c['Config']['Labels']['com.docker.compose.project.config_files'].split(',')
    # Before activation this must exactly equal the reviewed compose chain.
    need(files==list(compiled['configFiles']),'Compose設定鏈改變')
    return {'imageId':c['Image'],'running':c['State']['Running'],
            'configFiles':{p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in files},
            'candidateImageId':image['Id'],'candidateArchitecture':image['Architecture']}

def activate(compiled,run,observe,save):
    """Injected I/O permits isolated failure tests without Docker or production access."""
    before=observe()
    assert_host_matches(compiled,before['selected'])
    save('activation-requested')  # Durable before the only mutating Docker command.
    try:
        run(compiled['releaseCommand'])
        after=observe()
        need(after['selected']['imageId']==compiled['candidateImage'] and after['selected']['running'] is True,
             '新成品未運行')
        need(after['selected']['configFiles']==compiled['configFiles'],'發布後原設定雜湊改變')
        need(after['selected']['composeFiles']==list(compiled['configFiles'])+
             [compiled['directory']+'/release.json'],'發布後Compose鏈不符')
        need(after['others']==before['others'],'其他服務版本意外變動')
        if compiled['service']=='api':need(after['health']=='healthy','API健康尚未通過')
    except Exception:
        save('recovery-required')
        raise
    save('host-checked-awaiting-cloud-acceptance')
    return {'hostChecked':True,'imageId':compiled['candidateImage'],'service':compiled['service'],
            'otherServicesUnchanged':True,'cloudAcceptanceComplete':False,'automaticRollback':False}

def execute(ticket):
    need(not PREPARATION_ONLY,'此候選僅供離線審查；尚無已驗收的共同鎖與SSM接線，禁止主機執行')
    need(full_sha(ticket),'只接受64位核對碼')
    need(os.geteuid()==0 and os.environ.get('SSM_Ticket')==ticket,'僅接受限定SSM文件環境')
    config=json.loads(secure_file(ROOT+'/config.json'))
    need(config.get('enabled') is True,'發布執行器尚未啟用')
    for name in ('host_executor.py','release_plan.py','host_github.py','host_authority.py',
                 'aws_gates.py','ssm_contract.py','common.py','shared_store.py','evidence_store.py'):
        need(hashlib.sha256(secure_file(ROOT+'/'+name)).hexdigest()==config['files'][name],'執行器版本改變')
    bundle=json.loads(secure_file(ROOT+'/approved/'+ticket+'.json'))
    plan,baseline=bundle['plan'],bundle['baseline']
    need(digest(plan)==ticket,'核准版本hash不符')
    need(bundle.get('servicePlan')==plan,'主機讀鎖計畫不等於本次執行計畫')
    compiled=compile_plan(plan,baseline)
    # The GitHub controller must hold the shared cloud lock before sending this ticket.
    # This host mutex is only a second-line overlap guard, not another release authority.
    lockpath=Path(ROOT)/'host.lock'
    fd=os.open(lockpath,os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        directory=Path(compiled['directory'])
        need(not directory.exists(),'批次已開始過；只可查結果，不能重跑')
        # Validate the parent before creating any transaction or lock data.
        for parent in [directory.parent,*directory.parent.parents]:
            st=parent.lstat()
            need(stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode) and
                 st.st_uid==0 and st.st_mode & 0o022==0,'批次父目錄未受root保護')
        directory.mkdir(mode=0o700)
        sync_directory(directory.parent)
        for name,value in [('plan',plan),('baseline',baseline),('release',compiled['releaseOverride']),
                           ('rollback',compiled['rollbackOverride'])]:
            durable_new(directory/(name+'.json'),canonical(value))
        def save(phase):
            entry={'ticket':ticket,'phase':phase,'atUTC':datetime.now(timezone.utc).isoformat()}
            fd=os.open(directory/'journal.jsonl',os.O_WRONLY|os.O_CREAT|os.O_APPEND|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'a') as journal:
                journal.write(json.dumps(entry)+'\n');journal.flush();os.fsync(journal.fileno())
            sync_directory(directory)
        initial=snapshot(compiled)
        def observe():
            roles={r:json.loads(command(['docker','inspect','kinu-tabi-test-'+r+'-1']))[0] for r in ROLES}
            selected=roles[compiled['service']]
            value=dict(initial,imageId=selected['Image'],running=selected['State']['Running'])
            # Rehash the original config files before/after; no secret values are emitted.
            value['configFiles']={p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in compiled['configFiles']}
            value['composeFiles']=selected['Config']['Labels']['com.docker.compose.project.config_files'].split(',')
            return {'selected':value,'others':{r:{'imageId':c['Image'],'running':c['State']['Running'],
                    'id':c['Id'],'restarts':c['RestartCount']} for r,c in roles.items() if r!=compiled['service']},
                    'health':selected['State'].get('Health',{}).get('Status')}
        save('preflight-passed')
        from host_github import verify_execution
        authority_proof={}
        def authorized_command(args):
            need(args==compiled['releaseCommand'],'禁止執行核准範圍外的主機命令')
            authority_proof.update(verify_execution(bundle))
            need(authority_proof['serviceTicket']==ticket,'主機讀回的共用鎖版本不符')
            # Independent GitHub read is immediately before the sole Docker mutation.
            save('cloud-authority-verified')
            return command(args)
        result=activate(compiled,authorized_command,observe,save)
        result['authorityRead']=authority_proof['authorityRead']
        durable_new(directory/'result.json',canonical(result))
        return result

def sync_directory(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)

def durable_new(path,data):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as file:
        file.write(data);file.flush();os.fsync(file.fileno())
    sync_directory(Path(path).parent)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--ticket',required=True);args=parser.parse_args()
    os.umask(0o077)
    try: print(json.dumps(execute(args.ticket),sort_keys=True))
    except Exception:
        print('AWS發布未完成；保留批次狀態，請查核，不自動重試或還原。',file=sys.stderr)
        sys.exit(1)
