"""Configure only this extracted package's legacy MCP header, without echoing secrets."""
import getpass
import json
import os
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
TARGET = ROOT / 'plugins/kinu-tabi/.mcp.json'

def configure(token):
    if not re.fullmatch(r'ktm_[A-Za-z0-9_-]{43}', token):
        raise ValueError('格式不符，請使用會員中心產生的本人 MCP token。')
    value = json.loads(TARGET.read_text())
    server = value['mcpServers']['kinu-tabi']
    if server['url'] != 'https://kinu-tabi-mcp-test-231806797310.asia-east1.run.app/mcp':
        raise ValueError('套件端點已改變，請重新下載正式套件。')
    server['headers'] = {'Authorization': 'Bearer ' + token}
    temporary = TARGET.with_suffix('.json.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
        os.replace(temporary, TARGET)
    finally:
        temporary.unlink(missing_ok=True)

if __name__ == '__main__':
    try:
        configure(getpass.getpass('本人 MCP token（不會顯示）：').strip())
    except (ValueError, OSError) as error:
        raise SystemExit(str(error)) from None
    print('只更新本套件的舊版連線設定。請安裝或重新整理Plugin；此資料夾不可再分享。')
