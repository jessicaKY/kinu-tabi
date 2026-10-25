"""Start only the owned 58736 preview, on demand when a local MCP client connects.

No login item, scheduled task or public listener is installed. An existing unrelated
service is never stopped or replaced. Logs are confined to this preview directory.
"""
import asyncio
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import httpx

TASK_DIR = Path(__file__).resolve().parent
HEALTH = 'http://127.0.0.1:58736/health'


async def healthy():
    try:
        async with httpx.AsyncClient(timeout=2, trust_env=False) as client:
            response = await client.get(HEALTH)
    except httpx.ConnectError:
        return False
    # A response from an unrelated service must never be treated as our preview.
    try:
        data = response.json()
    except ValueError:
        raise RuntimeError('58736已由其他服務使用；不會覆蓋，請回報此訊息。') from None
    if response.status_code != 200 or data.get('version') not in ('2.0.0', '2.0.0-rc.1', '0.2.0-preview') or data.get('mcpEndpoint') not in ('/mcp', '/catalog/mcp'):
        raise RuntimeError('58736服務不符合本機體驗版；不會覆蓋，請回報此訊息。')
    return True


async def ensure_local_service():
    (TASK_DIR / 'runtime').mkdir(exist_ok=True)
    if await healthy():
        return {'started': False, 'url': HEALTH}
    # Multiple new conversations can initialize concurrently; only one launches.
    with (TASK_DIR / 'runtime/preview-autostart.lock').open('a') as lock:
        deadline = time.monotonic() + 12
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise RuntimeError('本機體驗服務啟動較久，請稍後重新連接。') from None
                await asyncio.sleep(.2)
        if await healthy():
            return {'started': False, 'url': HEALTH}
        root = TASK_DIR.parent if (TASK_DIR.parent / 'backend').exists() else TASK_DIR.parents[1]
        env = {'PYTHONPATH': str(root / ('backend' if (root/'backend').exists() else 'kinu-tabi-backend')),
               'PATH': os.environ.get('PATH', os.defpath), 'PYTHONUNBUFFERED': '1'}
        with (TASK_DIR / 'runtime/preview-background.log').open('ab') as log:
            child = subprocess.Popen([sys.executable, str(TASK_DIR / 'preview_server.py')],
                cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=True)
        (TASK_DIR / 'runtime/preview-background-process.json').write_text(json.dumps({
            'pid': child.pid, 'port': 58736, 'loopbackOnly': True, 'temporary': True,
            'startedBy': 'kinu_tabi_preview MCP connection'}))
        while time.monotonic() < deadline:
            if await healthy():
                return {'started': True, 'url': HEALTH, 'pid': child.pid}
            if child.poll() is not None:
                raise RuntimeError('58736體驗服務未能啟動；請查看preview-background.log，不會改用其他埠。')
            await asyncio.sleep(.2)
        raise RuntimeError('58736體驗服務尚未就緒；不會宣稱連線成功。')
