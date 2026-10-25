"""Apply approved Sandbox settings already stored in the existing app Secret.

Never accepts or prints credential values. Does not initialize or migrate databases.
Invoke on the test EC2 only, with KINUTEST_APP_SECRET set to its existing secret ARN.
"""
import json
import os
from pathlib import Path
import subprocess

REGION = 'ap-east-2'
EXPECTED_SECRET = 'arn:aws:secretsmanager:ap-east-2:478815938270:secret:AppSecret-kMHWD3UwdE6x-Xb7oQi'

def main():
    secret_id = os.environ['KINUTEST_APP_SECRET']
    if secret_id != EXPECTED_SECRET:
        raise RuntimeError('Unexpected test secret')
    raw = subprocess.check_output(['aws', 'secretsmanager', 'get-secret-value', '--secret-id', secret_id,
                                   '--region', REGION, '--query', 'SecretString', '--output', 'text'], text=True)
    settings = json.loads(raw)
    if settings.get('POSTGRES_DB') != 'kinu_test' or settings.get('POSTGRES_USER') != 'kinuapp':
        raise RuntimeError('Unexpected test database')
    if settings.get('TAPPAY_ENVIRONMENT') != 'sandbox':
        raise RuntimeError('Only Sandbox is allowed')
    keys = ('TAPPAY_PARTNER_KEY', 'TAPPAY_MERCHANT_ID')
    if not all(isinstance(settings.get(k), str) and settings[k] for k in keys):
        raise RuntimeError('Sandbox settings incomplete')
    env = Path('/opt/kinu/runtime/app.env')
    lines = env.read_text().splitlines()
    updates = {k: settings[k] for k in keys}
    updates.update(TAPPAY_ENVIRONMENT='sandbox', TAPPAY_ENABLED='true', TAPPAY_PRODUCTION_READY='false')
    if any(any(c in v for c in ('\n', '\r', '\x00')) for v in updates.values()):
        raise RuntimeError('Invalid setting')
    # Keep a private rollback copy; exclude credentials from command output.
    before = env.with_name('app.env.pre-sandbox')
    if not before.exists():
        fd = os.open(before, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as handle:
            handle.write(env.read_text())
    lines = [line for line in lines if line.split('=', 1)[0] not in updates]
    lines.extend(k + '=' + json.dumps(v) for k, v in updates.items())
    temp = env.with_suffix('.sandbox.tmp')
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as handle:
        handle.write('\n'.join(lines) + '\n')
    os.replace(temp, env)
    subprocess.run(['docker', 'compose', 'up', '-d', 'api', 'hold-expiry', 'payment-reconcile', 'lifecycle-worker'],
                   cwd='/opt/kinu/current', check=True)
    print('Sandbox runtime applied; production remains disabled. No payment submitted.')

if __name__ == '__main__':
    main()
