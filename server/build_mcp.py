#!/usr/bin/env python3
"""Build the published MCP source without depending on an old private base image."""
from pathlib import Path
import hashlib
import shutil
import subprocess
import tempfile
ROOT=Path(__file__).resolve().parents[1]
FILES=['backend/app/__init__.py','backend/app/mcp_server.py','backend/app/catalog_mcp.py','backend/app/outfit_picker.py','backend/app/outfit_picker.html']
FILES += ['mcp-preview/'+name for name in ['production_server.py','preview_server.py','selection_bridge.py','local_picker.html','VERSION.json','requirements.txt']]
def main():
 fingerprint=hashlib.sha256(b''.join((ROOT/f).read_bytes() for f in FILES) + (ROOT/'server/requirements.mcp.lock').read_bytes()).hexdigest()[:16]
 tag='kinu-portable-mcp:'+fingerprint
 if subprocess.run(['docker','image','inspect',tag],capture_output=True).returncode==0:
  print('Reusing MCP image:',tag);return
 with tempfile.TemporaryDirectory(prefix='kinu-mcp-source-') as d:
  dest=Path(d)
  for name in FILES:
   relative=name.removeprefix('backend/')
   p=dest/relative;p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,p)
  shutil.copyfile(ROOT/'server/requirements.mcp.lock',dest/'requirements.lock')
  (dest/'Dockerfile').write_text('''FROM python:3.13-slim-bookworm
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app PORT=8001
COPY requirements.lock /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY . /app
CMD ["python", "/app/mcp-preview/production_server.py"]
''')
  subprocess.run(['docker','build','-t',tag,str(dest)],check=True)
 subprocess.run(['docker','run','--rm','--network=none','--entrypoint','python',tag,'-c',"import sys;sys.path.insert(0,'/app/mcp-preview');import production_server;print('MCP source imports OK; no external requests')"],check=True)
 print('MCP image:',tag)
if __name__=='__main__':main()
