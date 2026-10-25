"""Codex-only header helper: stdout contains credentials; never run it for logs."""
import json
from pathlib import Path
import re

ENDPOINT = 'https://kinu-tabi-mcp-test-231806797310.asia-east1.run.app/mcp'
ROOT = Path(__file__).resolve().parents[1]

def authorization(root=ROOT):
    server = json.loads((root / 'mcp.json').read_text())['mcpServers']['kinu-tabi']
    if server.get('url') != ENDPOINT:
        raise ValueError('會員端點不符，停止傳送 token。')
    value = server.get('headers', {}).get('Authorization', '')
    if not re.fullmatch(r'Bearer ktm_[A-Za-z0-9_-]{43}', value):
        raise ValueError('請先在本機 mcp.json 填入有效格式的本人 token；不要貼進聊天。')
    return value

if __name__ == '__main__':
    try:
        print(json.dumps({'Authorization': authorization()}))
    except (ValueError, KeyError, OSError) as error:
        raise SystemExit(str(error)) from None
