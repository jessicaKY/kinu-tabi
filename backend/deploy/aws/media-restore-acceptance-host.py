"""Taipei EC2/RDS/S3 rehearsal with synthetic media and distinct databases only.

Run from a reviewed package directory. Never changes the running app or its env.
"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import urllib.error
import urllib.request

REGION = 'ap-east-2'
BUCKET = 'kinu-tabi-test-artifacts-gbimmvhmq9yy'
MASTER = 'arn:aws:secretsmanager:ap-east-2:478815938270:secret:rds!db-63e02146-7ac5-42fb-980b-30e0632c6400-aWkuJg'
BUNDLE = Path(__file__).resolve().parent
STAMP = datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')
ROOT = Path('/opt/kinu/runtime/step7-acceptance') / STAMP
CHECKS = []
REPORT = {'startedAtUTC': datetime.now(timezone.utc).isoformat(), 'region': REGION,
          'environment': 'AWS EC2 + private RDS + private S3', 'syntheticMediaOnly': True,
          'liveDatabaseWritten': False, 'runningAppChanged': False, 'googleCalls': 0,
          'firebaseCalls': 0, 'frontendChanged': False, 'checks': CHECKS, 'phases': []}


def run(args, *, stdin=None, env=None, output=None):
    result = subprocess.run(args, input=stdin, env=env, stdout=output or subprocess.PIPE,
                            stderr=subprocess.PIPE, text=isinstance(stdin, str) or (stdin is None and output is None))
    if result.returncode:
        # Full errors stay on the private host, never in SSM stdout with credentials.
        with (ROOT / 'private-error.log').open('ab') as log:
            for value in (result.stdout, result.stderr):
                if value: log.write(value.encode() if isinstance(value, str) else value)
        raise RuntimeError('Private cloud acceptance command failed')
    return result.stdout


def ok(label, condition):
    if not condition: raise AssertionError(label)
    CHECKS.append(label)


def aws(*args):
    return run(['aws', *args, '--region', REGION])


def save():
    (ROOT / 'report.json').write_text(json.dumps(REPORT, ensure_ascii=False, indent=2) + '\n')


def main():
    os.umask(0o077)
    ROOT.mkdir(parents=True, exist_ok=False)
    current = json.loads(run(['docker', 'inspect', 'kinu-tabi-test-api-1']))[0]
    image = current['Image']
    env = dict(row.split('=', 1) for row in current['Config']['Env'] if '=' in row)
    ok('running database is the dedicated KINU test database', env['POSTGRES_DB'] == 'kinu_test')
    REPORT['liveAIFlagObserved'] = env.get('TRY_ON_ENABLED')
    mounts = {row['Destination']: row['Source'] for row in current['Mounts']}
    ok('live private media is outside public web root',
       Path(mounts['/app/data/try-on-private']).resolve() != Path('/opt/kinu/current/web').resolve())
    REPORT['testedBaseImage'] = image
    REPORT['livePrivateMediaPath'] = mounts['/app/data/try-on-private']
    baseline = json.loads((BUNDLE / 'baseline-hashes.json').read_text())
    for name, digest in baseline.items():
        destination = ROOT / ('baseline-' + name)
        run(['docker', 'cp', 'kinu-tabi-test-api-1:/app/app/' + name, str(destination)])
        ok('cloud source matches reviewed baseline: ' + name,
           hashlib.sha256(destination.read_bytes()).hexdigest() == digest)
    source = 'kinu_step7_' + STAMP + '_source_restore_replay_check'
    target = 'kinu_step7_' + STAMP + '_target_restore_replay_check'
    REPORT.update(sourceDatabase=source, restoredDatabase=target)
    master = json.loads(aws('secretsmanager', 'get-secret-value', '--secret-id', MASTER,
                           '--query', 'SecretString', '--output', 'text'))
    create = '''import json,sys,psycopg
from psycopg import sql
p=json.load(sys.stdin)
assert p['name'].startswith('kinu_step7_') and p['name'].endswith('_restore_replay_check') and len(p['name'])<64
with psycopg.connect(host=p['host'],dbname='postgres',user=p['user'],password=p['password'],sslmode='verify-full',sslrootcert='/app/certs/rds-global-bundle.pem',autocommit=True) as c:
 c.execute(sql.SQL('CREATE DATABASE {} OWNER {} TEMPLATE template0').format(sql.Identifier(p['name']),sql.Identifier('kinuapp')))
'''

    def create_database(name):
        run(['docker', 'run', '--rm', '-i', '--network', 'host', image, 'python', '-c', create],
            stdin=json.dumps({'name': name, 'host': env['DB_HOST'], 'user': master['username'], 'password': master['password']}))

    credentials = ROOT / 'db.private.env'
    credentials.write_text('\n'.join(key + '=' + value for key, value in {
        'POSTGRES_USER': env['POSTGRES_USER'], 'POSTGRES_PASSWORD': env['POSTGRES_PASSWORD'],
        'DB_HOST': env['DB_HOST'], 'DB_PORT': env.get('DB_PORT', '5432'),
        'PGSSLMODE': 'verify-full', 'PGSSLROOTCERT': '/app/certs/rds-global-bundle.pem',
        'TRY_ON_ENABLED': 'false', 'MCP_ENABLED': 'false', 'TAPPAY_ENABLED': 'false',
        'SMTP_HOST': '', 'GOOGLE_APPLICATION_CREDENTIALS': '', 'DATABASE_URL': '', 'PYTHONPATH': '/app',
        'RETENTION_DIRECTORY': '/step7-private/retention'}.items()) + '\n')
    credentials.chmod(0o600)

    def command(db, *args, media='source'):
        assert db in (source, target) and db != 'kinu_test'
        result = run(['docker', 'run', '--rm', '--network', 'host', '--env-file', str(credentials),
                      '--env', 'POSTGRES_DB=' + db, '--env', 'TRY_ON_DIRECTORY=/step7-private/' + media,
                      '--volume', str(ROOT) + ':/step7-private',
                      '--volume', str(BUNDLE / 'tests') + ':/acceptance:ro',
                      '--volume', str(BUNDLE / 'app/retention.py') + ':/app/app/retention.py:ro',
                      '--volume', str(BUNDLE / 'app/try_on.py') + ':/app/app/try_on.py:ro',
                      image, *args])
        if args[0] == 'python':
            report = json.loads(result.strip().splitlines()[-1])
            REPORT['phases'].append(report)
            print('PASS synthetic phase ' + report['phase'], flush=True)
        save()

    try:
        create_database(source)
        command(source, 'alembic', 'upgrade', 'head')
        command(source, 'python', '/acceptance/verify_restore_replay.py', 'seed')
        dump = ROOT / 'before-deletion.dump'
        pg_env = {**os.environ, 'PGPASSWORD': env['POSTGRES_PASSWORD'], 'PGSSLMODE': 'verify-full',
                  'PGSSLROOTCERT': '/backup/rds-ca.pem'}
        run(['docker', 'cp', 'kinu-tabi-test-api-1:/app/certs/rds-global-bundle.pem', str(ROOT / 'rds-ca.pem')])
        pg = ['docker', 'run', '--rm', '-i', '--network', 'host', '--env', 'PGPASSWORD',
              '--env', 'PGSSLMODE', '--env', 'PGSSLROOTCERT', '--volume', str(ROOT) + ':/backup', 'postgres:16-bookworm']
        common = ['--host', env['DB_HOST'], '--username', env['POSTGRES_USER'], '--no-password']
        run(pg + ['pg_dump', *common, '--dbname', source, '--format=custom', '--no-owner', '--no-acl', '--file=/backup/before-deletion.dump'], env=pg_env)
        archive = ROOT / 'before-deletion-media.tar.gz'
        with tarfile.open(archive, 'w:gz') as output:
            output.add(ROOT / 'source', arcname='source')
        keys = {}
        for path in (dump, archive):
            key = 'backups/step7-media/' + STAMP + '/' + path.name
            aws('s3', 'cp', str(path), 's3://' + BUCKET + '/' + key, '--sse', 'AES256', '--only-show-errors')
            head = json.loads(aws('s3api', 'head-object', '--bucket', BUCKET, '--key', key))
            ok('encrypted S3 object: ' + path.name, head.get('ServerSideEncryption') == 'AES256')
            ok('S3 object length verified: ' + path.name, head['ContentLength'] == path.stat().st_size)
            ok('S3 seven-day expiry configured: ' + path.name, 'ExpireBackups' in head.get('Expiration', ''))
            keys[path.name] = key
        try:
            urllib.request.urlopen('https://' + BUCKET + '.s3.' + REGION + '.amazonaws.com/' + keys[archive.name], timeout=20)
        except urllib.error.HTTPError as error:
            ok('anonymous S3 media backup access denied', error.code == 403)
        else:
            raise AssertionError('Private backup is publicly accessible')
        command(source, 'python', '/acceptance/verify_restore_replay.py', 'delete')
        journal_key = 'deletion-journal/step7-media/' + STAMP + '/'
        aws('s3', 'cp', str(ROOT / 'retention'), 's3://' + BUCKET + '/' + journal_key,
            '--recursive', '--sse', 'AES256', '--only-show-errors')
        # Restore bytes downloaded from S3, not from the original local snapshot.
        downloaded = ROOT / 'downloaded';downloaded.mkdir()
        for name, key in keys.items():
            aws('s3', 'cp', 's3://' + BUCKET + '/' + key, str(downloaded / name), '--only-show-errors')
            ok('downloaded S3 bytes match: ' + name,
               hashlib.sha256((downloaded / name).read_bytes()).digest() == hashlib.sha256((ROOT / name).read_bytes()).digest())
        (ROOT / 'retention').rename(ROOT / 'original-retention')
        aws('s3', 'cp', 's3://' + BUCKET + '/' + journal_key, str(ROOT / 'retention'), '--recursive', '--only-show-errors')
        for path in (ROOT / 'original-retention').iterdir():
            ok('latest deletion journal downloaded intact: ' + path.name,
               path.read_bytes() == (ROOT / 'retention' / path.name).read_bytes())
        create_database(target)
        run(pg + ['pg_restore', *common, '--dbname', target, '--exit-on-error', '--no-owner', '--no-acl',
                  '/backup/downloaded/before-deletion.dump'], env=pg_env)
        with tarfile.open(downloaded / archive.name, 'r:gz') as stored:
            for member in stored.getmembers():
                if member.name.startswith('/') or '..' in Path(member.name).parts or member.issym() or member.islnk():
                    raise RuntimeError('Unsafe media archive')
            stored.extractall(downloaded)
        shutil.copytree(downloaded / 'source', ROOT / 'restored')
        command(target, 'python', '/acceptance/verify_restore_replay.py', 'verify', media='restored')
        ok('running app container was not replaced', json.loads(run(['docker', 'inspect', 'kinu-tabi-test-api-1']))[0]['Id'] == current['Id'])
        REPORT.update(passed=True, backupKeys=keys, journalPrefix=journal_key,
                      completedAtUTC=datetime.now(timezone.utc).isoformat())
        save()
        print(json.dumps(REPORT, ensure_ascii=False))
    finally:
        credentials.unlink(missing_ok=True)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        REPORT.update(passed=False, failureType=type(error).__name__)
        if ROOT.exists(): save()
        print(json.dumps({'passed': False, 'failureType': type(error).__name__, 'privateEvidence': str(ROOT)}))
        raise SystemExit(1)
