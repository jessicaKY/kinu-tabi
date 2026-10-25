"""Apply accepted MCP business code to the isolated Taipei test host only.

No database migrations or changes to payment/AI settings. Preserve old image and
private runtime configuration for rollback. All inputs are public release code.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import urllib.request
from urllib.error import HTTPError

BASE = Path('/opt/kinu')
RELEASE = Path(__file__).resolve().parent
CURRENT = BASE / 'current'
ENV = BASE / 'runtime/app.env'
COMPOSE_ENV = CURRENT / '.env'
OLD_IMAGE = 'kinu-tabi-release:KT-20261023-core-accepted'
RUNNING_BASE = 'kinu-tabi-release:KT-20261023-mcp-business'
VERSION = 'KT-20261023-mcp-business-v2'
NEW_IMAGE = 'kinu-tabi-release:' + VERSION
ENDPOINT = 'https://kinu-tabi-mcp-test-231806797310.asia-east1.run.app/mcp'


def run(args, **kw):
    return subprocess.run(args, check=True, **kw)


def parse(value):
    result = {}
    for line in value.splitlines():
        if '=' not in line or line.startswith('#'):
            continue
        k, v = line.split('=', 1)
        try:
            result[k] = json.loads(v)
        except ValueError:
            result[k] = v
    return result


def private_copy(path, suffix):
    target = path.with_name(path.name + suffix)
    if target.exists():
        raise RuntimeError('Rollback copy exists; inspect before rerun')
    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'w') as out:
        out.write(path.read_text())
    return target


def atomic(path, value):
    temp = path.with_name(path.name + '.mcp.tmp')
    fd = os.open(temp, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'w') as out:
        out.write(value)
    os.replace(temp, path)


def main():
    before = ENV.read_text()
    settings = parse(before)
    assert settings['POSTGRES_DB'] == 'kinu_test'
    assert settings['POSTGRES_USER'] == 'kinuapp'
    assert settings['TRY_ON_ENABLED'] == 'false'
    assert settings['TAPPAY_ENVIRONMENT'] == 'sandbox'
    assert settings.get('TAPPAY_PRODUCTION_READY', 'false') == 'false'
    inspect = subprocess.check_output(['docker', 'image', 'inspect', RUNNING_BASE, '--format', '{{.Id}}'], text=True).strip()
    assert parse(COMPOSE_ENV.read_text())['RELEASE_VERSION'] == 'KT-20261023-mcp-business'
    container = subprocess.check_output(['docker', 'compose', 'ps', '-q', 'api'], cwd=CURRENT, text=True).strip()
    assert container
    running_image = subprocess.check_output(['docker', 'inspect', container, '--format', '{{.Image}}'], text=True).strip()
    assert running_image == inspect, 'Running cloud image differs from the approved cloud base tag'
    dockerfile = RELEASE / 'Dockerfile'
    dockerfile.write_text('FROM ' + OLD_IMAGE + '\nCOPY app/booking.py app/main.py app/mcp_identity.py /app/app/\n')
    run(['docker', 'build', '-t', NEW_IMAGE, str(RELEASE)])
    run(['docker', 'run', '--rm', NEW_IMAGE, 'python', '-c',
         'from app.main import create_app; from app.mcp_identity import enabled; print("MCP business imports passed")'])
    env_backup = private_copy(ENV, '.pre-mcp-business-v2')
    compose_backup = private_copy(COMPOSE_ENV, '.pre-mcp-business-v2')
    updates = {'MCP_ENABLED': 'true', 'MCP_PUBLIC_ENDPOINT': ENDPOINT,
               'WEB_BASE_URL': 'https://kinu-tabi.vercel.app'}
    lines = [x for x in before.splitlines() if x.split('=', 1)[0] not in updates]
    lines.extend(k + '=' + json.dumps(v) for k, v in updates.items())
    try:
        atomic(ENV, '\n'.join(lines) + '\n')
        compose_lines = [x for x in COMPOSE_ENV.read_text().splitlines() if not x.startswith('RELEASE_VERSION=')]
        atomic(COMPOSE_ENV, '\n'.join(compose_lines + ['RELEASE_VERSION=' + VERSION]) + '\n')
        run(['docker', 'compose', 'up', '-d', 'api', 'hold-expiry', 'payment-reconcile', 'lifecycle-worker'], cwd=CURRENT)
        health = None
        for _ in range(30):
            try:
                with urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3) as response:
                    health = json.load(response)
                if health['data']['database'] == 'connected' and health['meta']['capabilities']['mcp'] is True:
                    break
            except (OSError, ValueError):
                pass
            time.sleep(1)
        else:
            raise RuntimeError('MCP business health check failed')
        try:
            urllib.request.urlopen('http://127.0.0.1:8000/api/mcp/ping', timeout=3)
        except HTTPError as error:
            if error.code != 401:
                raise RuntimeError('MCP route missing or authentication failed') from None
        else:
            raise RuntimeError('MCP route must reject unauthenticated requests')
    except BaseException:
        atomic(ENV, env_backup.read_text())
        atomic(COMPOSE_ENV, compose_backup.read_text())
        run(['docker', 'compose', 'up', '-d', 'api', 'hold-expiry', 'payment-reconcile', 'lifecycle-worker'], cwd=CURRENT)
        raise
    role = 'unavailable'
    try:
        request = urllib.request.Request('http://169.254.169.254/latest/api/token', method='PUT',
                   headers={'X-aws-ec2-metadata-token-ttl-seconds': '60'})
        with urllib.request.urlopen(request, timeout=2) as response:
            token = response.read().decode()
        request = urllib.request.Request('http://169.254.169.254/latest/meta-data/iam/security-credentials/',
                   headers={'X-aws-ec2-metadata-token': token})
        with urllib.request.urlopen(request, timeout=2) as response:
            role = response.read().decode().strip()
    except OSError:
        pass
    print(json.dumps({'image': NEW_IMAGE, 'database': health['data']['database'],
        'capabilities': health['meta']['capabilities'], 'mcpEndpoint': ENDPOINT,
        'awsRoleName': role, 'paymentEnvironment': 'sandbox',
        'googleCredentialsTransferred': False, 'databaseMigrated': False,
        'secretManagerModified': False, 'rollback': [str(env_backup), str(compose_backup)]}))


if __name__ == '__main__':
    main()
