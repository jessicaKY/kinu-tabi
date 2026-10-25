"""Guarded API security-header inheritance fix; preserves runtime and frontend."""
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
    str(ACTIVE): 'ad88f99a2ecdf8545adf3550541af9717cd7f87dfb6b16e87b6d2e1260f62134',
    str(TEMPLATE): '35bbf14da1490f640e77ebdafa037fd52daa59f6752b7263d38783d628f4173a',
}
ORIGINS = ['https://kinu-tabi.vercel.app', 'https://jessicakylin.com', 'https://www.jessicakylin.com']

def patch_headers(content):
    old = 'add_header Cache-Control no-store always;'
    assert content.count(old) == 2, 'Expected two API blocks; inspect configuration drift'
    assert content.count('add_header X-Content-Type-Options nosniff always;') == 1
    assert content.count('add_header Referrer-Policy strict-origin-when-cross-origin always;') == 1
    return content.replace(old, old + '\n        add_header X-Content-Type-Options nosniff always;\n        add_header Referrer-Policy strict-origin-when-cross-origin always;')


def run(args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT).strip()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def web_state():
    directory = Path('/opt/kinu/current/web')
    return {str(p.relative_to(directory)): digest(p) for p in sorted(directory.rglob('*')) if p.is_file()}


def atomic_write(path, text):
    temporary = path.with_name(path.name + '.security-header-tmp')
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
    revised = {p: patch_headers(content) for p, content in original.items()}
    before_web = web_state()
    env_file = Path('/opt/kinu/runtime/app.env')
    before_env = digest(env_file)
    before_containers = run(['docker', 'ps', '--format', '{{.ID}} {{.Image}}']).splitlines()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup = Path('/opt/kinu/runtime/security-header-release') / stamp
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
        header_checks = []
        for path in ('/api/health', '/api/account', '/api/kimonos?gender=invalid'):
            for attempt in range(20):
                raw = run(['curl', '--silent', '--show-error', '--max-time', '15',
                           '--resolve', '43.213.13.28:443:127.0.0.1', '-D', '-', '-o', '/dev/null',
                           'https://43.213.13.28'+path])
                if 'x-content-type-options: nosniff' in raw.lower() and 'referrer-policy: strict-origin-when-cross-origin' in raw.lower():
                    break
                time.sleep(0.25)
            assert 'x-content-type-options: nosniff' in raw.lower(), path
            assert 'referrer-policy: strict-origin-when-cross-origin' in raw.lower(), path
            header_checks.append({'path': path, 'passed': True})
        health = json.loads(run(['curl', '--silent', '--show-error', '--fail', '--max-time', '15',
                                '--resolve', '43.213.13.28:443:127.0.0.1', 'https://43.213.13.28/api/health']))
        assert health['data']['database'] == 'connected'
        assert web_state() == before_web, 'Frontend files changed'
        assert digest(env_file) == before_env, 'Runtime environment changed'
        assert run(['docker', 'ps', '--format', '{{.ID}} {{.Image}}']).splitlines() == before_containers, 'Containers changed'
        evidence = {'passed': True, 'backupDirectory': str(backup), 'syntaxPassed': 'successful' in syntax,
                    'corsChecks': checks, 'headerChecks': header_checks, 'frontendFilesUnchanged': len(before_web), 'runtimeEnvUnchanged': True,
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
