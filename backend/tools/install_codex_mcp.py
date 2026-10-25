"""Install one explicitly authorized cloud MCP config; preserve all other settings.

Requires the member to create their token on the website. No token is embedded in
this script or the Codex config. Apply requires filesystem approval outside the
workspace. The original config is backed up privately before changing anything.
"""
import argparse
from datetime import datetime,timezone
import os
from pathlib import Path
import re
import tomllib

ROOT=Path(__file__).resolve().parents[2]
TOKEN=ROOT/'backups/runtime-private/kinu-cloud-mcp-token'
CONFIG=Path('/Users/jessicalin/.codex/config.toml')
HELPER=ROOT/'kinu-tabi-backend/tools/codex_mcp_headers.py'
BLOCK='''\n[mcp_servers.kinu-tabi-cloud]
url = "https://kinu-tabi-mcp-test-231806797310.asia-east1.run.app/mcp"
http_headers_helper = "/usr/bin/python3 /Users/jessicalin/codex/week19/kinu-tabi-backend/tools/codex_mcp_headers.py"
startup_timeout_sec = 30
tool_timeout_sec = 30
default_tools_approval_mode = "prompt"
enabled = true
'''
p=argparse.ArgumentParser();p.add_argument('--apply',action='store_true');args=p.parse_args()
original=CONFIG.read_text()
data=tomllib.loads(original)
if 'kinu-tabi-cloud' in data.get('mcp_servers',{}):
    raise RuntimeError('Existing KINU server must be reviewed instead of overwritten')
updated=original.rstrip()+'\n'+BLOCK
assert tomllib.loads(updated)['mcp_servers']['kinu-tabi-cloud']['enabled'] is True
if not args.apply:
    print(BLOCK)
    raise SystemExit(0)
assert TOKEN.is_file() and TOKEN.stat().st_mode & 0o077 == 0
assert re.fullmatch(r'ktm_[A-Za-z0-9_-]{43}',TOKEN.read_text().strip())
backup=ROOT/'backups/runtime-private'/('codex-config-before-kinu-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.toml')
backup.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
fd=os.open(backup,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as f:f.write(original)
# Write through the existing path; do not change unrelated entries or permissions.
CONFIG.write_text(updated)
assert tomllib.loads(CONFIG.read_text())['mcp_servers']['kinu-tabi-cloud']['url'].endswith('/mcp')
print('Installed kinu-tabi-cloud with private local header helper. No token printed.')
print('Private rollback config: '+str(backup))
