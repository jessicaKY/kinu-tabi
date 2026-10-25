"""Step 7 evidence using new local databases, synthetic media and substitute providers.

Does not restart services, migrate the live database, send mail or call payment/AI.
Leaves uniquely named fixture databases and evidence available for inspection.
"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
STAMP = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')
OUT = ROOT / 'docs' / ('step7-isolated-acceptance-' + STAMP)
PRIVATE = ROOT / 'data' / 'acceptance-snapshots' / ('step7-' + STAMP)
COMPOSE = ['docker', 'compose', '-f', 'compose.yaml', '-f', 'compose.acceptance.yaml']
REPORT = dict(startedAtUTC=datetime.now(timezone.utc).isoformat(), environment='local isolated PostgreSQL',
              cloudAcceptance=False, liveDatabaseTouched=False, applicationRestarted=False,
              externalCalls=0, actualPayment=False, actualEmail=False, actualGoogleGeneration=False,
              realMemberData=False, frontendChanged=False, suites=[])


def run(args, env=None, log=None, stdin=None, stdout=None):
    result = subprocess.run(args, cwd=ROOT, env=env, input=stdin, stdout=stdout or subprocess.PIPE,
                            stderr=subprocess.PIPE, text=stdout is None and not isinstance(stdin, bytes))
    if log:
        def decode(value):
            return value.decode('utf-8', 'replace') if isinstance(value, bytes) else value or ''
        with log.open('a') as output:
            output.write(decode(result.stdout) + decode(result.stderr))
    if result.returncode:
        raise RuntimeError('Isolated command failed; inspect ' + str(log or OUT))
    return result.stdout


def create_database(name):
    if not name.startswith('kinu_step7_') or len(name) > 63:
        raise RuntimeError('Invalid isolated database name')
    run(['docker', 'compose', 'exec', '-T', 'db', 'sh', '-c',
         'createdb -U "$POSTGRES_USER" "$1"', 'sh', name], log=OUT / 'database-creation.log')


def command(database, *args, media='source'):
    env = {**os.environ, 'ACCEPTANCE_DATABASE': database}
    base = COMPOSE + ['run', '--rm', '--no-deps',
        '--volume', str(ROOT / 'app') + ':/app/app:ro',
        '--volume', str(ROOT / 'migrations') + ':/app/migrations:ro',
        '--volume', str(PRIVATE) + ':/step7-private',
        '--env', 'RETENTION_DIRECTORY=/step7-private/retention',
        '--env', 'TRY_ON_DIRECTORY=/step7-private/' + media,
        '--env', 'TRY_ON_ENABLED=false', '--env', 'MCP_ENABLED=false',
        '--env', 'TAPPAY_ENABLED=false', '--env', 'SMTP_HOST=',
        '--env', 'GOOGLE_APPLICATION_CREDENTIALS=',
        'acceptance']
    return run(base + list(args), env=env, log=OUT / (database + '.log'))


def suite(name, database, module):
    create_database(database)
    command(database, 'alembic', 'upgrade', 'head')
    command(database, 'python', '-m', module)
    REPORT['suites'].append(dict(name=name, database=database, passed=True))
    print('PASS ' + name, flush=True)
    save()


def save():
    (OUT / 'report.json').write_text(json.dumps(REPORT, ensure_ascii=False, indent=2) + '\n')


def main():
    os.umask(0o077)
    OUT.mkdir(parents=True, exist_ok=False)
    PRIVATE.mkdir(parents=True, exist_ok=False)
    try:
        suite('catalog-to-QR-to-rental-return', 'kinu_step7_' + STAMP + '_core_journey_check',
              'tests.verify_core_journey')
        suite('lifecycle-and-role-boundaries', 'kinu_step7_' + STAMP + '_lifecycle_step6_check',
              'tests.verify_lifecycle')
        source = 'kinu_step7_' + STAMP + '_source_restore_replay_check'
        target = 'kinu_step7_' + STAMP + '_target_restore_replay_check'
        create_database(source)
        command(source, 'alembic', 'upgrade', 'head')
        command(source, 'python', '-m', 'tests.verify_restore_replay', 'seed')
        dump = PRIVATE / 'before-deletion.dump'
        with dump.open('wb') as output:
            run(['docker', 'compose', 'exec', '-T', 'db', 'sh', '-c',
                 'pg_dump -U "$POSTGRES_USER" --format=custom --no-owner --no-acl "$1"',
                 'sh', source], stdout=output, log=OUT / 'pg-dump.log')
        shutil.copytree(PRIVATE / 'source', PRIVATE / 'before-delete-media')
        command(source, 'python', '-m', 'tests.verify_restore_replay', 'delete')
        create_database(target)
        run(['docker', 'compose', 'exec', '-T', 'db', 'sh', '-c',
             'pg_restore -U "$POSTGRES_USER" --dbname "$1" --no-owner --no-acl --exit-on-error',
             'sh', target], stdin=dump.read_bytes(), log=OUT / 'pg-restore.log')
        shutil.copytree(PRIVATE / 'before-delete-media', PRIVATE / 'restored')
        command(target, 'python', '-m', 'tests.verify_restore_replay', 'verify', media='restored')
        REPORT['suites'].append(dict(name='real-dump-restore-media-and-latest-deletion-replay',
            sourceDatabase=source, restoredDatabase=target, passed=True,
            dumpSha256=hashlib.sha256(dump.read_bytes()).hexdigest(), dumpBytes=dump.stat().st_size))
        REPORT['passed'] = True
        REPORT['completedAtUTC'] = datetime.now(timezone.utc).isoformat()
        save()
        print('PASS real-dump-restore-media-and-latest-deletion-replay', flush=True)
        print('REPORT ' + str(OUT / 'report.json'), flush=True)
    except Exception as error:
        REPORT.update(passed=False, failureType=type(error).__name__, failure=str(error))
        save()
        print('FAIL ' + str(error), flush=True)
        sys.exit(1)


if __name__ == '__main__':
    main()
