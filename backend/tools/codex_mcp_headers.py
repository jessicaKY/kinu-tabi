"""Private local header helper. Stdout is reserved for Codex, never run for logs."""
import json
import re
import stat
from pathlib import Path

TOKEN_FILE = Path('/Users/jessicalin/codex/week19/backups/runtime-private/kinu-cloud-mcp-token')
mode = TOKEN_FILE.stat().st_mode
if not stat.S_ISREG(mode) or stat.S_IMODE(mode) & 0o077:
    raise RuntimeError('MCP token file must be private (mode 600)')
value = TOKEN_FILE.read_text().strip()
if not re.fullmatch(r'ktm_[A-Za-z0-9_-]{43}', value):
    raise RuntimeError('Invalid private member token format')
print(json.dumps({'Authorization': 'Bearer ' + value}))
