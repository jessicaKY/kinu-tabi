"""Root-owned fixed SSM loader. Absent/disabled activation fails before imports.

Install as /opt/kinu/cd/host_executor.py only after reviewing the exact bundle.
It loads verified source bytes, never a cached pyc or runner-supplied file path.
"""
import hashlib
import importlib.abc
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys

ROOT = Path('/opt/kinu/cd')
MODULES = frozenset('bootstrap_host common drill evidence_store final_acceptance host_github '
    'legacy_idle mcp_plan release_plan service_controller shared_store ssm_contract '
    'worker_bootstrap worker_executor worker_fence worker_request '
    'api_plan api_request api_host api_executor service_executor '
    'update_plan update_request update_host update_executor database_binding '
    'cohost_plan cohost_request cohost_host cohost_executor'.split())


def require(ok):
    if not ok: raise ValueError('Fixed executor package is unavailable or changed')


def protected(path, limit):
    for parent in [*reversed(path.parents),path]:
        s=parent.lstat()
        require(s.st_uid==0 and not stat.S_ISLNK(s.st_mode) and s.st_mode & 0o022==0)
        if parent != path: require(stat.S_ISDIR(s.st_mode))
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as f:
        s=os.fstat(f.fileno())
        require(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and
                s.st_mode & 0o022==0 and 0<s.st_size<=limit)
        raw=f.read(limit+1)
    require(len(raw)<=limit)
    return raw


def verify_package(manifest, sources):
    require(set(manifest)=={'version','entrypoint','modules'} and manifest['version']==1 and
            manifest['entrypoint']=='service_executor' and set(manifest['modules'])==MODULES and
            set(sources)==MODULES)
    for name, raw in sources.items():
        expected=manifest['modules'][name]
        require(isinstance(expected,str) and re.fullmatch('[0-9a-f]{64}',expected) and
                hashlib.sha256(raw).hexdigest()==expected)
        compile(raw,name+'.py','exec')


class VerifiedSources(importlib.abc.MetaPathFinder,importlib.abc.Loader):
    def __init__(self,sources,directory):self.sources,self.directory=sources,directory
    def find_spec(self,fullname,path=None,target=None):
        if fullname in self.sources:
            return importlib.util.spec_from_loader(fullname,self,origin=str(self.directory/(fullname+'.py')))
    def create_module(self,spec):return None
    def exec_module(self,module):
        name=module.__spec__.name
        module.__file__=str(self.directory/(name+'.py'))
        exec(compile(self.sources[name],module.__file__,'exec'),module.__dict__)


def main():
    try:
        require(os.geteuid()==0 and sys.flags.isolated==1 and len(sys.argv)==3 and
                sys.argv[1]=='--ticket' and re.fullmatch('[0-9a-f]{64}',sys.argv[2]) and
                os.environ.get('SSM_Ticket')==sys.argv[2])
        activation=json.loads(protected(ROOT/'executor-activation.json',16000))
        require(set(activation)=={'version','enabled','bundleSha256','loaderSha256'} and
                activation['version']==1 and activation['enabled'] is True and
                re.fullmatch('[0-9a-f]{64}',activation['bundleSha256']) and
                hashlib.sha256(protected(Path(__file__),64000)).hexdigest()==activation['loaderSha256'])
        directory=ROOT/'executors'/activation['bundleSha256']
        raw=protected(directory/'manifest.json',16000)
        require(hashlib.sha256(raw).hexdigest()==activation['bundleSha256'])
        manifest=json.loads(raw)
        sources={name:protected(directory/(name+'.py'),128000) for name in MODULES}
        verify_package(manifest,sources)
        require(not any(name in sys.modules for name in MODULES))
        sys.dont_write_bytecode=True
        sys.meta_path.insert(0,VerifiedSources(sources,directory))
        import service_executor
        return service_executor.main()
    except Exception:
        print('Fixed executor refused this request; inspect package and shared transaction.',file=sys.stderr)
        return 1


if __name__=='__main__':sys.exit(main())
