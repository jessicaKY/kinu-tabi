"""Narrow, guarded Nginx upload-origin correction; preserves application/runtime."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import time

ACTIVE = Path('/etc/nginx/conf.d/kinu.conf')
TEMPLATE = Path('/opt/kinu/ops/nginx.conf.template')
EXPECTED = {
    str(ACTIVE): 'b61c1d409c47de884b542dadfd69fe41f2ad8c5e2a0aab77a80adc8c8de1467d',
    str(TEMPLATE): 'b3069c757e791e9263ac12d5720e1e63c625aebdb64190bdb9d649c881284e71',
}
ORIGINS = ['https://kinu-tabi.vercel.app', 'https://jessicakylin.com', 'https://www.jessicakylin.com']
MAP = ('map $http_origin $kinu_upload_origin {\n    default "";\n'
       + ''.join(f'    "{origin}" "{origin}";\n' for origin in ORIGINS) + '}\n')
OLD = 'add_header Access-Control-Allow-Origin "https://kinu-tabi.vercel.app" always;'
NEW = 'add_header Access-Control-Allow-Origin $kinu_upload_origin always;'


def run(args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT).strip()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def web_state():
    directory = Path('/opt/kinu/current/web')
    return {str(p.relative_to(directory)): digest(p) for p in sorted(directory.rglob('*')) if p.is_file()}


def atomic_write(path, text):
    temporary = path.with_name(path.name + '.upload-origin-tmp')
    assert not temporary.exists(), temporary
    try:
        shutil.copy2(path, temporary)
        temporary.write_text(text)
        os.chmod(temporary, stat.S_IMODE(path.stat().st_mode))
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def main():
    for name, expected in EXPECTED.items():
        assert digest(Path(name)) == expected, f'Configuration changed: {name}'
    original = {p: p.read_text() for p in (ACTIVE, TEMPLATE)}
    assert original[ACTIVE].count(OLD) == 1
    assert '$kinu_upload_origin' not in original[ACTIVE]
    assert 'location /api/try-on/uploads/' not in original[TEMPLATE]
    start = original[ACTIVE].index(' location /api/try-on/uploads/ {')
    end = original[ACTIVE].index(' location /api/ {', start)
    upload_block = original[ACTIVE][start:end].replace(OLD, NEW)
    revised = {
        ACTIVE: MAP + original[ACTIVE].replace(OLD, NEW),
        TEMPLATE: MAP + original[TEMPLATE].replace(' location /api/ {', upload_block + ' location /api/ {', 1),
    }
    for content in revised.values():
        assert content.count(NEW) == 1 and content.count('map $http_origin') == 1
        assert 'Access-Control-Allow-Origin "*"' not in content
    before_web = web_state()
    env_file = Path('/opt/kinu/runtime/app.env')
    before_env = digest(env_file)
    before_containers = run(['docker', 'ps', '--format', '{{.ID}} {{.Image}}']).splitlines()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup = Path('/opt/kinu/runtime/upload-origin-release') / stamp
    backup.mkdir(parents=True, exist_ok=False, mode=0o700)
    for p in original:
        shutil.copy2(p, backup / p.name)
    changed = False
    try:
        changed = True
        for p, content in revised.items():
            atomic_write(p, content)
        syntax = run(['nginx', '-t'])
        run(['systemctl', 'reload', 'nginx'])
        checks = []
        for origin in [*ORIGINS, 'https://untrusted.invalid']:
            for attempt in range(20):
                headers = run(['curl', '--silent', '--show-error', '--fail', '--max-time', '15',
                               '--resolve', '43.213.13.28:443:127.0.0.1', '-X', 'OPTIONS', '-D', '-', '-o', '/dev/null',
                               'https://43.213.13.28/api/try-on/uploads/domain-check',
                               '-H', 'Origin: ' + origin, '-H', 'Access-Control-Request-Method: PUT',
                               '-H', 'Access-Control-Request-Headers: content-type'])
                values = [line.split(':', 1)[1].strip() for line in headers.splitlines()
                          if line.lower().startswith('access-control-allow-origin:')]
                if values == ([origin] if origin in ORIGINS else []):
                    break
                time.sleep(0.25)
            assert values == ([origin] if origin in ORIGINS else []), (origin, values)
            checks.append({'origin': origin, 'allowOrigin': values, 'passed': True})
        health = json.loads(run(['curl', '--silent', '--show-error', '--fail', '--max-time', '15',
                                '--resolve', '43.213.13.28:443:127.0.0.1', 'https://43.213.13.28/api/health']))
        assert health['data']['database'] == 'connected'
        assert web_state() == before_web, 'Frontend files changed'
        assert digest(env_file) == before_env, 'Runtime environment changed'
        assert run(['docker', 'ps', '--format', '{{.ID}} {{.Image}}']).splitlines() == before_containers, 'Containers changed'
        evidence = {'passed': True, 'backupDirectory': str(backup), 'syntaxPassed': 'successful' in syntax,
                    'corsChecks': checks, 'frontendFilesUnchanged': len(before_web), 'runtimeEnvUnchanged': True,
                    'containersUnchanged': True, 'apiRestarted': False, 'frontendPublished': False,
                    'databaseConnected': True, 'capabilities': health['meta']['capabilities'],
                    'configurationHashes': {str(p): digest(p) for p in original}}
        (backup / 'result.json').write_text(json.dumps(evidence, indent=2) + '\n')
        print(json.dumps(evidence))
    except BaseException:
        if changed:
            for p in original:
                shutil.copy2(backup / p.name, p)
            run(['nginx', '-t'])
            run(['systemctl', 'reload', 'nginx'])
        raise


if __name__ == '__main__':
    main()
