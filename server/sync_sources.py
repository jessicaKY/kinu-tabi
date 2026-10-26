#!/usr/bin/env python3
"""Match a source-host hash inventory to existing files/Git history. No cloud writes."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import zlib
ROOT=Path(__file__).resolve().parents[1]
ROLES={'api','hold-expiry','payment-reconcile','lifecycle-worker','try-on-worker'}


def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--inventory',type=Path,required=True)
 p.add_argument('--source-root',type=Path,action='append',default=[])
 p.add_argument('--command-id',required=True)
 p.add_argument('--write',action='store_true',help='Write only after every executable source is matched')
 args=p.parse_args();raw=args.inventory.read_text().strip()
 if raw.startswith('KINUHASH1:'):raw=zlib.decompress(base64.b64decode(raw.split(':',1)[1])).decode()
 inventory=json.loads(raw)
 if set(inventory['services'])!=ROLES:raise SystemExit('All five service roles required')
 needed=set();names=set()
 for role,item in inventory['services'].items():
  excluded={n:h for n,h in item['files'].items() if Path(n).name.startswith('._')}
  item['excludedMacOSMetadata']=excluded
  for n in excluded:del item['files'][n]
  for n,h in item['files'].items():
   path=Path(n)
   if path.is_absolute() or '..' in path.parts or not re.fullmatch('[0-9a-f]{64}',h):raise SystemExit('Invalid source path/hash')
   if n not in ('alembic.ini','requirements.txt','requirements-mcp.txt') and not (path.parts[0] in ('app','migrations') and path.suffix in ('.py','.html')):raise SystemExit('Unexpected source scope')
   needed.add(h);names.add(path.name)
  if not item.get('dependencies'):raise SystemExit('Missing installed package versions')
 found={}
 def consider(data):
  sha=hashlib.sha256(data).hexdigest()
  if sha in needed:found[sha]=data
 for source in args.source_root or [ROOT/'backend',ROOT/'server/source-blobs']:
  for folder,dirs,files in os.walk(source):
   dirs[:]=[d for d in dirs if not d.startswith('.') and d not in ('node_modules','__pycache__','data')]
   for name in files:
    file=Path(folder)/name
    if not file.is_symlink() and file.stat().st_size<=4*1024*1024 and (file.suffix in ('.py','.html','.ini','.txt','.before')):consider(file.read_bytes())
 objects=subprocess.check_output(['git','-C',str(ROOT),'rev-list','--objects','--all'],text=True).splitlines()
 for row in objects:
  sha,_,name=row.partition(' ')
  if Path(name).name in names:
   consider(subprocess.check_output(['git','-C',str(ROOT),'cat-file','blob',sha]))
 missing={role:{n:h for n,h in item['files'].items() if h not in found} for role,item in inventory['services'].items()}
 if any(missing.values()):
  print(json.dumps({'status':'missing','missing':missing},indent=2));raise SystemExit(1)
 print(json.dumps({'status':'all-matched','uniqueSources':len(found),'serviceFileReferences':sum(len(x['files']) for x in inventory['services'].values()),'write':args.write}))
 if args.write:
  dest=ROOT/'server/source-blobs';dest.mkdir(exist_ok=True)
  for sha,data in found.items():(dest/(sha+'.txt')).write_bytes(data)
  inventory['verification']='LIVE_HASH_MATCHED';inventory['ssmCommandId']=args.command_id
  inventory['sourceContentRetrievedFrom']='Existing explicit local source roots and Git history; no cloud source upload'
  target=ROOT/'server/source-manifest.json';temp=target.with_suffix('.tmp');temp.write_text(json.dumps(inventory,indent=2)+'\n');temp.replace(target)
  print('Update release.json separately from latest shared published state; review diff before commit.')
if __name__=='__main__':main()
