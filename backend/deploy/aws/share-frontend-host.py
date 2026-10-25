"""Guarded switch of frontend locations only; API blocks and runtime preserved."""
from datetime import datetime, timezone
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess

EXPECTED = {
    '/etc/nginx/conf.d/kinu.conf': '136608c3d9ccf1138b4ee239b543a8cc375b77f559febe1c7f3c1400d7667ed7',
    '/opt/kinu/ops/nginx.conf.template': 'd7740cd88c96f71fdca01505359d6250e0e2cab577640c6563c25ab7177d66f1',
}
ACTIVE = Path('/etc/nginx/conf.d/kinu.conf')
TEMPLATE = Path('/opt/kinu/ops/nginx.conf.template')
PRIMARY = 'https://www.jessicakylin.com'
OLD = '''    location /assets/ {
        try_files $uri =404;
        expires 1h;
    }
    location / { try_files $uri $uri/ /index.html; }'''
NEW = '''    # Frontend has a single owner on Vercel. API locations above stay local.
    location / {
        add_header Cache-Control no-store always;
        add_header X-Kinu-Frontend-Mode shared-canonical always;
        add_header X-Content-Type-Options nosniff always;
        add_header Referrer-Policy strict-origin-when-cross-origin always;
        return 307 https://www.jessicakylin.com$request_uri;
    }'''


def patch(content):
    pattern = r'(?m)^[ \t]*location /assets/\s*\{\s*try_files \$uri =404;\s*expires 1h;\s*\}\s*location /\s*\{\s*try_files \$uri \$uri/ /index\.html;\s*\}'
    revised, count = re.subn(pattern, lambda _: NEW, content)
    if count != 1:
        raise RuntimeError('Frontend locations differ; stop for configuration review')
    return revised


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT).strip()


def runtime():
    return (digest(Path('/opt/kinu/runtime/app.env')),
            run(['docker', 'ps', '--format', '{{.ID}} {{.Image}}']),
            digest(Path('/opt/kinu/current/web/index.html')))


def atomic(path, content):
    temporary = path.with_name(path.name + '.shared-tmp')
    if temporary.exists():
        raise RuntimeError('Existing temporary config: ' + str(temporary))
    try:
        shutil.copy2(path, temporary)
        temporary.write_text(content)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    for path in (ACTIVE, TEMPLATE):
        if digest(path) != EXPECTED[str(path)]:
            raise RuntimeError('Configuration guard changed: ' + str(path))
    original = {path: path.read_text() for path in (ACTIVE, TEMPLATE)}
    revised = {path: patch(content) for path, content in original.items()}
    before = runtime()
    backup = Path('/opt/kinu/runtime/shared-frontend') / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup.mkdir(parents=True, exist_ok=False, mode=0o700)
    for path in original:
        shutil.copy2(path, backup / path.name)
    try:
        for path, content in revised.items():
            atomic(path, content)
        run(['nginx', '-t'])
        run(['systemctl', 'reload', 'nginx'])
        # Reload is graceful: wait for the new config using bounded requests.
        headers = ''
        for _ in range(12):
            headers = run(['curl', '-sS', '--max-time', '5', '--resolve',
                           '43.213.13.28:443:127.0.0.1', '-I',
                           'https://43.213.13.28/looks?shared=1'])
            if 'location: ' + PRIMARY + '/looks?shared=1' in headers.lower():
                break
        assert 'location: ' + PRIMARY + '/looks?shared=1' in headers.lower(), headers
        health = json.loads(run(['curl', '-fsS', '--max-time', '15', '--resolve',
                                 '43.213.13.28:443:127.0.0.1', 'https://43.213.13.28/api/health']))
        assert health['data']['database'] == 'connected'
        assert runtime() == before, 'API runtime or retained frontend changed'
        proof = {'passed': True, 'frontendMode': 'shared-canonical', 'frontendOrigin': PRIMARY,
                 'backupDirectory': str(backup), 'apiRuntimeUnchanged': True,
                 'retainedFrontendUnchanged': True, 'apiSchema': health['data']['schemaVersion'],
                 'configurationHashes': {str(path): digest(path) for path in original}}
        (backup / 'result.json').write_text(json.dumps(proof, indent=2) + '\n')
        print(json.dumps(proof))
    except BaseException:
        for path, content in original.items():
            atomic(path, content)
        run(['nginx', '-t'])
        run(['systemctl', 'reload', 'nginx'])
        raise


if __name__ == '__main__':
    main()
