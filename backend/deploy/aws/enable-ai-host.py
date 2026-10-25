"""Enable approved AI upload/worker on the dedicated Taipei test EC2.

Input bundle contains public garment references and keyless WIF configuration
only. No predictions, migrations, personal ADC, payment changes or reseeding.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import urllib.request

ROOT = Path('/opt/kinu')
CURRENT = ROOT / 'current'
RUNTIME = ROOT / 'runtime'
RELEASE = Path(__file__).resolve().parent
ENV = RUNTIME / 'app.env'
COMPOSE_ENV = CURRENT / '.env'
OVERRIDE = CURRENT / 'compose.ai.yaml'
EXPECTED_ROLE = 'arn:aws:sts::478815938270:assumed-role/kinu-tabi-test-r2-AppRole-ehPqKcGDRsf1/i-0822339ee16c1a738'


def run(args, **kw):
    return subprocess.run(args, check=True, **kw)


def parse(value):
    result = {}
    for line in value.splitlines():
        if '=' in line and not line.startswith('#'):
            key, value = line.split('=', 1)
            try:
                result[key] = json.loads(value)
            except ValueError:
                result[key] = value
    return result


def atomic(path, value, mode=0o600):
    temporary = path.with_name(path.name + '.ai.tmp')
    fd = os.open(temporary, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, mode)
    with os.fdopen(fd, 'w') as handle:
        handle.write(value)
    os.replace(temporary, path)


def main():
    os.umask(0o077)
    caller = subprocess.check_output(['aws', 'sts', 'get-caller-identity', '--query', 'Arn', '--output', 'text', '--region', 'ap-east-2'], text=True).strip()
    assert caller == EXPECTED_ROLE, 'Wrong EC2 identity'
    before_env = ENV.read_text()
    before_compose = COMPOSE_ENV.read_text()
    settings = parse(before_env)
    config = parse(before_compose)
    assert settings['POSTGRES_DB'] == 'kinu_test' and settings['POSTGRES_USER'] == 'kinuapp'
    assert settings['TAPPAY_ENVIRONMENT'] == 'sandbox'
    assert settings.get('TAPPAY_PRODUCTION_READY', 'false') == 'false'
    assert settings.get('TRY_ON_ENABLED') == 'false'
    assert config['RELEASE_VERSION'] == 'KT-20261023-mcp-business-v2', 'Concurrent release changed; inspect before retry'
    assert not OVERRIDE.exists(), 'AI override exists; inspect before retry'
    wif = json.loads((RELEASE / 'google-wif.json').read_text())
    assert wif['type'] == 'external_account'
    assert wif['audience'] == '//iam.googleapis.com/projects/231806797310/locations/global/workloadIdentityPools/kinu-aws-test/providers/kinu-ec2'
    assert not any(k in wif for k in ('private_key', 'refresh_token', 'client_secret'))
    assets = json.loads((RELEASE / 'try-on-assets/garments.json').read_text())
    assert len(assets) == 6 and all(x['enabled'] for x in assets)
    for row in assets:
        assert Path(row['file']).name == row['file'] and (RELEASE / 'try-on-assets' / row['file']).is_file()
    image = 'kinu-tabi-release:' + config['RELEASE_VERSION']
    # Must not start a worker against pre-existing queued/uncertain jobs.
    preflight = '''from app.database import get_engine
from sqlalchemy import text
import json
with get_engine().connect() as c:
 active=c.execute(text("SELECT count(*) FROM ai_try_on.jobs WHERE status IN ('QUEUED','PROCESSING','UNKNOWN')")).scalar_one()
 assert active==0, 'Existing active AI jobs require review'
 ids=c.execute(text("SELECT id FROM kimonos WHERE is_active=true")).scalars().all()
 print(json.dumps({'activeAiJobs':active,'activeKimonoIds':ids}))
'''
    run(['docker', 'compose', 'exec', '-T', 'api', 'python', '-c', preflight], cwd=CURRENT)
    target_assets = RUNTIME / 'try-on-assets'
    assert not target_assets.exists(), 'Assets already present; inspect before retry'
    shutil.copytree(RELEASE / 'try-on-assets', target_assets)
    credential = RUNTIME / 'google-wif.json'
    assert not credential.exists(), 'WIF file exists; inspect before retry'
    atomic(credential, json.dumps(wif, indent=2) + '\n')
    auth_check = '''import google.auth,json
from google.auth.transport.requests import AuthorizedSession,Request
c,_=google.auth.load_credentials_from_file('/app/google-wif.json',scopes=['https://www.googleapis.com/auth/cloud-platform'])
c.refresh(Request())
s=AuthorizedSession(c)
r=s.post('https://cloudresourcemanager.googleapis.com/v1/projects/project-b089868a-2341-4678-b6d:testIamPermissions',json={'permissions':['aiplatform.endpoints.predict','serviceusage.services.use']},timeout=30)
assert r.status_code==200, 'Google permission check failed'
assert set(r.json().get('permissions',[]))=={'aiplatform.endpoints.predict','serviceusage.services.use'}, 'Google prediction permission missing'
print(json.dumps({'googleAuthentication':'keyless-success','requiredPermissionsVerified':True,'predictionCalls':0}))
'''
    # Host networking lets only this dedicated worker use EC2 IMDSv2 without
    # weakening the instance metadata hop limit or exporting AWS secret keys.
    run(['docker', 'run', '--rm', '--network', 'host', '--mount',
         f'type=bind,src={credential},dst=/app/google-wif.json,readonly', image, 'python', '-c', auth_check])
    validation = '''import json
from app.try_on_images import asset_catalog,asset_path,normalize
catalog=asset_catalog()
assert len(catalog)==6
for identifier in catalog: normalize(asset_path(identifier).read_bytes())
print(json.dumps({'validGarments':len(catalog)}))
'''
    run(['docker', 'run', '--rm', '--mount', f'type=bind,src={target_assets},dst=/app/data/try-on-assets,readonly',
         image, 'python', '-c', validation])
    stamp = str(int(time.time()))
    env_backup = ENV.with_name('app.env.pre-ai-' + stamp)
    compose_backup = COMPOSE_ENV.with_name('.env.pre-ai-' + stamp)
    atomic(env_backup, before_env)
    atomic(compose_backup, before_compose)
    import secrets
    updates = {'TRY_ON_ENABLED': 'true', 'GOOGLE_CLOUD_PROJECT': 'project-b089868a-2341-4678-b6d',
               'GOOGLE_CLOUD_LOCATION': 'us-central1', 'TRY_ON_MODEL': 'virtual-try-on-001',
               'GOOGLE_APPLICATION_CREDENTIALS': '/app/google-wif.json',
               'TRY_ON_DIRECTORY': '/app/data/try-on-private', 'TRY_ON_ASSET_DIRECTORY': '/app/data/try-on-assets',
               'TRY_ON_PUBLIC_BASE_URL': 'https://43.213.13.28',
               'TRY_ON_MEDIA_SECRET': settings.get('TRY_ON_MEDIA_SECRET') or secrets.token_hex(32)}
    override = '''services:
  api:
    volumes:
      - ./runtime/try-on-assets:/app/data/try-on-assets:ro
  try-on-worker:
    image: kinu-tabi-release:${RELEASE_VERSION:?Set RELEASE_VERSION}
    restart: unless-stopped
    network_mode: host
    env_file: ./runtime/app.env
    command: [python, -m, app.try_on_worker]
    logging:
      driver: json-file
      options:
        max-size: 5m
        max-file: '3'
    volumes:
      - ./runtime/retention:/app/data/retention
      - ./runtime/media:/app/data/try-on-private
      - ./runtime/try-on-assets:/app/data/try-on-assets:ro
      - ./runtime/google-wif.json:/app/google-wif.json:ro
    depends_on:
      api:
        condition: service_healthy
'''
    try:
        lines = [x for x in before_env.splitlines() if x.split('=', 1)[0] not in updates]
        atomic(ENV, '\n'.join(lines + [k + '=' + json.dumps(v) for k, v in updates.items()]) + '\n')
        atomic(OVERRIDE, override)
        lines = [x for x in before_compose.splitlines() if not x.startswith('COMPOSE_FILE=')]
        atomic(COMPOSE_ENV, '\n'.join(lines + ['COMPOSE_FILE=compose.yaml:compose.ai.yaml']) + '\n')
        run(['docker', 'compose', 'config', '--quiet'], cwd=CURRENT)
        run(['docker', 'compose', 'up', '-d', 'api', 'hold-expiry', 'payment-reconcile', 'lifecycle-worker', 'try-on-worker'], cwd=CURRENT)
        for _ in range(40):
            try:
                with urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3) as response:
                    health = json.load(response)
                if health['data']['database'] == 'connected' and health['meta']['capabilities']['aiGeneration']:
                    break
            except (OSError, ValueError):
                pass
            time.sleep(1)
        else:
            raise RuntimeError('AI API health failed')
        time.sleep(4)
        worker = json.loads(subprocess.check_output(['docker', 'inspect', 'kinu-tabi-test-try-on-worker-1'], text=True))[0]
        assert worker['State']['Running'] and worker['RestartCount'] == 0, 'Worker failed to stay running'
        assert parse(ENV.read_text())['TAPPAY_ENVIRONMENT'] == settings['TAPPAY_ENVIRONMENT']
        evidence = {'aiEnabled': True, 'workerRunning': True, 'googleAuth': 'AWS WIF; exact role and instance',
                    'garments': 6, 'predictionCallsByDeployment': 0, 'personalCredentialsUploaded': False,
                    'privateMedia': 'encrypted EC2 filesystem; not S3 media adapter',
                    'mediaBackupIncluded': False, 'schemaChanged': False,
                    'rollbackEnv': str(env_backup), 'rollbackComposeEnv': str(compose_backup),
                    'composeOverride': str(OVERRIDE), 'capabilities': health['meta']['capabilities']}
        atomic(RUNTIME / 'ai-enable-evidence.json', json.dumps(evidence, indent=2) + '\n')
        print(json.dumps(evidence))
    except BaseException:
        run(['docker', 'compose', 'stop', 'try-on-worker'], cwd=CURRENT)
        atomic(ENV, before_env)
        atomic(COMPOSE_ENV, before_compose)
        OVERRIDE.unlink(missing_ok=True)
        run(['docker', 'compose', 'up', '-d', 'api', 'hold-expiry', 'payment-reconcile', 'lifecycle-worker'], cwd=CURRENT)
        raise


if __name__ == '__main__':
    main()
