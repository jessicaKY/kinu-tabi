"""Single installed entrypoint, same authority and SSM document for both protocols."""
import sys
from host_github import HostGitReader
from worker_executor import read_initial_authority

def main():
    state,_=read_initial_authority(HostGitReader())
    context=(state.get('active') or {}).get('hostContext') or {}
    if context.get('kind')=='cohost-migrate' and context.get('service')=='database-cohost':
        from cohost_executor import main as run
    elif context.get('kind')=='update':
        from update_executor import main as run
    elif context.get('service')=='api':
        from api_executor import main as run
    else:
        from worker_executor import main as run
    return run()
if __name__=='__main__':sys.exit(main())
