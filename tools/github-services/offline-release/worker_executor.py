"""Fixed SSM entry implementation; installation/enablement is a separate action."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import sys
import time

from common import need,digest,sha
from host_github import HostGitReader,read_authority,AuthorityChanged
from bootstrap_host import BootstrapHost,ROOT
import worker_request
import worker_bootstrap


def durable_new(path,value):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as f:
        json.dump(value,f,sort_keys=True);f.write('\n');f.flush();os.fsync(f.fileno())
    directory=os.open(Path(path).parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(directory)
    finally:os.close(directory)


def read_initial_authority(reader):
    # SSM may start before the runner records its command ID. Only this initial
    # read, before journals or service actions, may restart once with fresh data.
    try:return read_authority(reader)
    except AuthorityChanged:return read_authority(reader)


def execute(ticket):
    need(os.geteuid()==0 and sha(ticket) and os.environ.get('SSM_Ticket')==ticket,'Fixed SSM invocation required')
    reader=HostGitReader();state,_=read_initial_authority(reader)
    value=state.get('active',{}).get('hostContext',{})
    worker_request.verify(state,value,ticket,int(time.time()))
    plan=value['bootstrapPlan'];inner=digest(plan)
    # Installer must create the protected parent, not the SSM caller.
    parent=Path(ROOT+'/transactions')
    import stat
    for path in [parent,*parent.parents]:
        s=path.lstat();need(stat.S_ISDIR(s.st_mode) and not stat.S_ISLNK(s.st_mode) and
            s.st_uid==0 and s.st_mode&0o022==0,'Transaction parent not root protected')
    fd=os.open(ROOT+'/host.lock',os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        directory=parent/inner
        if value['kind']=='bootstrap':directory.mkdir(mode=0o700)
        else:
            prior=json.loads((directory/'bootstrap-result.json').read_text())
            need(prior.get('ticket')==inner and prior.get('stagedPaused') is True and
                 prior.get('resumed') is False,'No completed paused bootstrap to resume')
        durable_new(directory/(value['kind']+'-request.json'),value)
        def journal(phase,data):
            entry={'at':int(time.time()),'requestTicket':ticket,'phase':phase,'data':data}
            f=os.open(directory/'journal.jsonl',os.O_WRONLY|os.O_CREAT|os.O_APPEND|os.O_NOFOLLOW,0o600)
            with os.fdopen(f,'a') as stream:
                stream.write(json.dumps(entry,sort_keys=True)+'\n');stream.flush();os.fsync(stream.fileno())
        host=BootstrapHost(plan,reader=reader)
        journal('host-request-verified',{'kind':value['kind'],'batchTicket':value['batchTicket']})
        try:
            if value['kind']=='bootstrap':result=worker_bootstrap.stage(plan,host,journal,int(time.time()))
            else:result=worker_bootstrap.resume(plan,host,journal,value['acceptance'],int(time.time()))
            result.update(requestTicket=ticket,kind=value['kind'],checkedAt=int(time.time()))
            durable_new(directory/(value['kind']+'-result.json'),result)
            journal('host-operation-complete',{'resultSha256':digest(result)})
            return result
        except BaseException:
            journal('recovery-required',{'automaticResume':False,'automaticRollback':False})
            raise


def main():
    p=argparse.ArgumentParser();p.add_argument('--ticket',required=True);args=p.parse_args()
    os.umask(0o077)
    try:result=execute(args.ticket)
    except Exception as error:
        import traceback
        frames=traceback.extract_tb(error.__traceback__)
        location=frames[-1] if frames else None
        print(json.dumps({'errorType':type(error).__name__,
            'module':Path(location.filename).name if location else None,
            'line':location.lineno if location else None}),file=sys.stderr)
        print('Worker operation incomplete; retain shared lock and inspect the fixed transaction journal.',file=sys.stderr)
        return 1
    print(json.dumps(result,sort_keys=True,separators=(',',':')));return 0


if __name__=='__main__':sys.exit(main())
