#!/usr/bin/env python3
"""Run on the source host. Prints hashes/package versions only, never app.env or source."""
import base64
from datetime import datetime, timezone
import json
import subprocess
import zlib
ROLES=('api','hold-expiry','payment-reconcile','lifecycle-worker','try-on-worker')
READ="""import pathlib,json,hashlib
root=pathlib.Path('/app');result={};paths=[]
for folder in ['app','migrations']:
 paths += [p for p in (root/folder).rglob('*') if p.is_file() and not p.is_symlink() and not p.name.startswith('._') and p.suffix in ('.py','.html')]
paths += [root/n for n in ['requirements.txt','requirements-mcp.txt','alembic.ini'] if (root/n).is_file()]
for p in paths:result[str(p.relative_to(root))]=hashlib.sha256(p.read_bytes()).hexdigest()
print(json.dumps(result))
"""
def main():
 out={'atUTC':datetime.now(timezone.utc).isoformat(),'services':{}}
 for role in ROLES:
  name='kinu-tabi-test-'+role+'-1'
  info=json.loads(subprocess.check_output(['docker','inspect',name]))[0]
  out['services'][role]={'image':info['Config']['Image'],'imageId':info['Image'],'files':json.loads(subprocess.check_output(['docker','exec',name,'python','-c',READ])),'dependencies':json.loads(subprocess.check_output(['docker','exec',name,'python','-m','pip','list','--format=json']))}
 encoded=base64.b64encode(zlib.compress(json.dumps(out).encode(),9)).decode()
 if len(encoded)>=23000:raise SystemExit('Metadata exceeds console limit; split roles before retrying. Nothing exported.')
 print('KINUHASH1:'+encoded)
if __name__=='__main__':main()
