"""Cohost host dispatch reached only through the reviewed, hash-verified SSM loader."""
import argparse,fcntl,json,os,stat,sys,time
from pathlib import Path
from common import need,digest,sha
from host_github import HostGitReader
from worker_executor import read_initial_authority,durable_new
from cohost_host import CohostHost
import cohost_plan,cohost_request

def execute(ticket):
    need(os.geteuid()==0 and sha(ticket) and os.environ.get('SSM_Ticket')==ticket,'Fixed SSM invocation required')
    reader=HostGitReader();state,_=read_initial_authority(reader)
    value=(state.get('active') or {}).get('hostContext',{})
    cohost_request.verify(state,value,ticket,int(time.time()))
    parent=Path(cohost_plan.ROOT)/'transactions'
    for path in [parent,*parent.parents]:
        s=path.lstat();need(stat.S_ISDIR(s.st_mode) and not stat.S_ISLNK(s.st_mode) and s.st_uid==0 and
                           s.st_mode&0o022==0,'Cohost transaction parent not protected')
    fd=os.open(cohost_plan.ROOT+'/host.lock',os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        directory=parent/ticket
        directory.mkdir(mode=0o700)  # Never re-enter an already attempted operation.
        durable_new(directory/'request.json',value)
        def journal(phase,data):
            entry={'at':int(time.time()),'requestTicket':ticket,'phase':phase,'data':data}
            f=os.open(directory/'journal.jsonl',os.O_WRONLY|os.O_CREAT|os.O_APPEND|os.O_NOFOLLOW,0o600)
            with os.fdopen(f,'w') as stream:stream.write(json.dumps(entry,sort_keys=True)+'\n');stream.flush();os.fsync(stream.fileno())
        try:
            host=CohostHost(value['cohostPlan'],value,reader,directory,journal)
            try:result=cohost_plan.migrate(value['cohostPlan'],host,journal,int(time.time()))
            finally:host.close()
            result.update(requestTicket=ticket,batchTicket=value['batchTicket'],checkedAt=int(time.time()))
            durable_new(directory/'result.json',result)
            return result
        except BaseException:
            journal('recovery-required',{'automaticRollback':False,'automaticRetry':False})
            raise

def main():
    p=argparse.ArgumentParser();p.add_argument('--ticket',required=True);args=p.parse_args();os.umask(0o077)
    try:result=execute(args.ticket)
    except Exception as error:
        import traceback
        f=traceback.extract_tb(error.__traceback__)[-1]
        print(json.dumps({'errorType':type(error).__name__,'module':Path(f.filename).name,'line':f.lineno}),file=sys.stderr)
        return 1
    print(json.dumps(result,sort_keys=True,separators=(',',':')));return 0
