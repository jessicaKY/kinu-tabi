"""Shared task ledger with atomic, advisory scope reservation (local filesystem only)."""
import argparse, fcntl, json, os
from pathlib import Path, PurePosixPath
from datetime import datetime, timezone
from release_guard import atomic_json
ROOT = Path(__file__).resolve().parents[1]
ACTIVE = {'working', 'ready', 'integrating', 'blocked'}

def scope(value):
    p = PurePosixPath(value)
    if p.is_absolute() or '..' in p.parts or not p.parts:
        raise ValueError('Scopes must be workspace-relative files or directories')
    return str(p)

def overlaps(a, b):
    return a == b or a.startswith(b+'/') or b.startswith(a+'/')

def transact(directory, action, owner=None, task=None, title=None, scopes=None, note=None, status=None):
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=True)
    if (directory / 'github-authority.json').exists():
        import importlib.util
        spec = importlib.util.spec_from_file_location('kinu_cloud_refresh', ROOT / 'ops/cd-github/refresh_local.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.refresh(directory, atomic_json)
    with (directory/'tasks.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = directory/'tasks.json'
        data = json.loads(path.read_text()) if path.exists() else {'tasks':{}}
        if action == 'list': return data
        if not owner or not task: raise ValueError('Thread ID and task ID are required')
        now = datetime.now(timezone.utc).isoformat()
        if action == 'register':
            if task in data['tasks']: raise ValueError('Task ID already exists; update it, do not overwrite')
            scopes = [scope(s) for s in scopes or []]
            if not scopes or not title: raise ValueError('Title and scopes are required')
            conflicts = [k for k,v in data['tasks'].items() if v['status'] in ACTIVE and any(overlaps(a,b) for a in scopes for b in v['scopes'])]
            if conflicts: raise ValueError('Scope reserved by: '+', '.join(conflicts))
            published = json.loads((directory/'published.json').read_text())
            data['tasks'][task] = {'ownerThreadId':owner,'title':title,'scopes':scopes,'baseCommit':published['sourceCommit'],'status':'working','history':[]}
        else:
            record = data['tasks'][task]
            if record['ownerThreadId'] != owner: raise ValueError('Only the owner can update this task')
            if status not in ACTIVE | {'integrated','cancelled'} or not note: raise ValueError('Status and evidence/note are required')
            if record['status'] not in ACTIVE: raise ValueError('Closed tasks are immutable; register follow-up task')
            record['status'] = status
        data['tasks'][task]['history'].append({'atUTC':now,'status':data['tasks'][task]['status'],'note':note or 'Registered before changes'})
        atomic_json(path,data)
        return data['tasks'][task]

if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['list','register','update']);p.add_argument('--owner');p.add_argument('--task');p.add_argument('--title');p.add_argument('--scope',action='append',dest='scopes');p.add_argument('--note');p.add_argument('--status')
    a=p.parse_args()
    try: print(json.dumps(transact(ROOT/'.kinu-release',**vars(a)),ensure_ascii=False,indent=2))
    except (ValueError,KeyError) as e: p.exit(1,str(e)+'\n')
