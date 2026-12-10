"""Fixed same-ticket cohost final collector; default is read-only dry preparation.

Only --apply-finalization <dry-intent-sha256> may promote the already prepared
AppSecret version and publish small typed evidence/pin. No SendCommand, service
operation, RDS mutation, IAM change, owner-key access, or acceptance rerun exists.
Owner restoration and website acceptance mean tool verification, never a human
acceptance check box. Reports must come from the main task's actual single run.
"""
import argparse
import base64
from contextlib import contextmanager
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time

REPO = Path(__file__).resolve().parents[4]
LOCAL_OPS_ROOT = None
BASE = None
LEGACY = None
LEGACY_PINS = {
    'cd-services/archive_current.py': '5ac5c911a98031597b2c11edd58a99425780268da0e51ff26f45081357e3e560',
    'cd-github/core.py':
        '39e0b86036daf03ee5364a132cbda651f648bd1a9a57a866e68756a6d2ae2ae6',
    'cd-github/save_acceptance.py':
        'fcc72c5ec167cdfacf09fe43afe27e879399b8403449e802405dfbafbedbaf54',
}
RESTORE_TOOL = None
RESTORE_TOOL_SHA = '9f040684e42044c89ca7646726c32f34ac5b74edc7e93b4d2c69e1259ed1bbc3'
RESOLVER_TOOL = None
RESOLVER_TOOL_SHA = '985b02f071c7bc8531a3e5bcea7947b87b766919afa62b422fc8e29c689b1265'
ACCOUNT, REGION = '478815938270', 'ap-east-2'
INSTANCE = 'i-0822339ee16c1a738'
RDS = 'kinu-tabi-test-r2-database-g6xb0l07oytx'
SECRET = 'arn:aws:secretsmanager:ap-east-2:478815938270:secret:AppSecret-kMHWD3UwdE6x-Xb7oQi'
BUCKET = 'kinu-tabi-test-artifacts-gbimmvhmq9yy'
DATABASE = {'DB_HOST': '/run/kinu-postgres', 'DB_PORT': '5432', 'POSTGRES_DB': 'kinu_test',
            'POSTGRES_USER': 'kinuapp', 'DATABASE_URL': '', 'PGSSLMODE': 'disable',
            'PGSSLROOTCERT': '', 'KINUTABI_DATABASE_MODE': 'local-unix',
            'DB_POOL_SIZE': '6', 'DB_MAX_OVERFLOW': '2', 'DB_POOL_TIMEOUT': '10'}
PHASES = ('services-awaiting-completion', 'awaiting-cohost-final')
SELF_SHA = None


def configure_local_paths(local_ops_root, migration_directory=None):
    """Local paths are explicit runtime inputs, never personal paths in source."""
    global LOCAL_OPS_ROOT, BASE, LEGACY, RESTORE_TOOL, RESOLVER_TOOL
    LOCAL_OPS_ROOT = Path(local_ops_root).absolute()
    LEGACY = LOCAL_OPS_ROOT / 'cd-services/archive_current.py'
    if migration_directory is not None:
        BASE = Path(migration_directory).absolute()
        RESTORE_TOOL = BASE / 'restore-integration-candidate/restore_local_backup.candidate.py'
        RESOLVER_TOOL = BASE / 'resolve_local_backup.candidate.py'


def need(value, code):
    if not value:
        raise ValueError(code)


def raw(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False) + '\n').encode()


def digest(value):
    return hashlib.sha256(raw(value)).hexdigest()


@contextmanager
def private_json_request(value):
    """A real 0600 JSON file is required by the owner's macOS AWS CLI."""
    with tempfile.TemporaryDirectory(prefix='kinu-cohost-management-request-') as temporary:
        parent = Path(temporary)
        need(parent.stat().st_uid == os.getuid() and not parent.stat().st_mode & 0o077,
             'private-request-directory-required')
        with tempfile.NamedTemporaryFile(mode='wb', dir=parent, delete=False) as stream:
            os.fchmod(stream.fileno(), 0o600);stream.write(raw(value));stream.flush();os.fsync(stream.fileno())
            path = Path(stream.name)
        try:
            yield path
        finally:
            path.unlink(missing_ok=True)


def sha(value, size=64):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{%d}' % size, value) is not None


def exact(value, keys):
    need(isinstance(value, dict) and set(value) == set(keys.split()), 'unexpected-private-report-shape')


def decode(data):
    def pairs(items):
        value = {}
        for key, item in items:
            need(key not in value, 'duplicate-json-key')
            value[key] = item
        return value
    return json.loads(data, object_pairs_hook=pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite-json')))


def safe_path(path, private=False):
    path = Path(path).absolute()
    need(not any(p.is_symlink() for p in (path, *path.parents)), 'symlink-input-rejected')
    info = path.stat()
    need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid(),
         'owner-regular-input-required')
    if private:
        need(not info.st_mode & 0o077, 'private-report-permissions-required')
    return path


def read_bytes(path, private=True, limit=2_000_000):
    path = safe_path(path, private)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as stream:
        data = stream.read(limit + 1)
    need(len(data) <= limit, 'input-too-large')
    return data


def read_json(path):
    data = read_bytes(path)
    return decode(data), hashlib.sha256(data).hexdigest()


def file_hash(path):
    path = safe_path(path)
    need(path.stat().st_size <= 10 * 1024**3, 'cipher-size-outside-reviewed-bound')
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(part)
    return h.hexdigest(), path.stat().st_size


def save(path, value, replace=False):
    target = path.with_name(path.name + '.next') if replace else path
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(raw(value)); stream.flush(); os.fsync(stream.fileno())
    if replace:
        os.replace(target, path)
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def legacy():
    need(LOCAL_OPS_ROOT is not None and LEGACY is not None, 'explicit-local-ops-root-required')
    for relative, expected in LEGACY_PINS.items():
        path = LOCAL_OPS_ROOT / relative
        need(hashlib.sha256(read_bytes(path, private=False)).hexdigest() == expected,
             'existing-management-adapter-source-changed')
    spec = importlib.util.spec_from_file_location('_cohost_existing_management', LEGACY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def protocol(source):
    """Only load the local exact files published in this ticket's source commit."""
    need(sha(source, 40), 'invalid-controller-source')
    groups = {'offline-release': ('common', 'evidence_store', 'shared_store', 'remote_evidence',
                                  'final_acceptance', 'github_transport', 'legacy_idle', 'mcp_plan'),
              'cohost-release': ('cohost_plan',), 'aws-preparation': ('ssm_contract', 'release_plan')}
    for folder, modules in groups.items():
        for name in modules:
            relative = 'tools/github-services/' + folder + '/' + name + '.py'
            data = read_bytes(REPO / relative, private=False)
            result = subprocess.run(['git', '-C', str(REPO), 'show', source + ':' + relative],
                                    capture_output=True, timeout=15)
            need(result.returncode == 0 and result.stdout == data and name not in sys.modules,
                 'controller-helper-not-exact-published-source')
        sys.path.insert(0, str(REPO / 'tools/github-services' / folder))
    import cohost_plan, ssm_contract, shared_store, remote_evidence, evidence_store, github_transport
    return cohost_plan, ssm_contract, shared_store, remote_evidence, evidence_store, github_transport


def aws(service, operation, body, mutate=False):
    allowed = {('sts', 'get-caller-identity'), ('ssm', 'get-command-invocation'),
               ('secretsmanager', 'describe-secret'), ('secretsmanager', 'get-secret-value'),
               ('secretsmanager', 'update-secret-version-stage'), ('s3api', 'head-object'),
               ('rds', 'describe-db-instances')}
    need((service, operation) in allowed and
         (operation != 'update-secret-version-stage' or mutate), 'management-operation-not-approved')
    if service == 'secretsmanager':
        need(body.get('SecretId') == SECRET, 'only-existing-app-secret-permitted')
    if operation == 'update-secret-version-stage':
        exact(body, 'SecretId VersionStage MoveToVersionId RemoveFromVersionId')
        need(body['VersionStage'] == 'AWSCURRENT', 'only-reviewed-current-stage-promotion')
    if service == 'ssm':
        exact(body, 'CommandId InstanceId PluginName')
        need(body['InstanceId'] == INSTANCE and body['PluginName'] == 'publishApproved', 'fixed-ssm-read-only')
    if service == 's3api':
        exact(body, 'Bucket Key')
        need(body['Bucket'] == BUCKET and re.fullmatch(
             r'backups/kinu-local-full-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}\.tar\.age', body['Key']),
             'fixed-encrypted-backup-only')
    if service == 'rds':
        need(body == {'DBInstanceIdentifier': RDS}, 'fixed-preserved-rds-read-only')
    endpoint = 'https://' + ('s3' if service == 's3api' else service) + '.' + REGION + '.amazonaws.com'
    with private_json_request(body) as request_path:
        result = subprocess.run(['aws', '--profile', 'kinu-admin', '--region', REGION, '--endpoint-url', endpoint, '--no-cli-pager',
            service, operation, '--cli-input-json', 'file://' + str(request_path), '--output', 'json'],
            capture_output=True, timeout=60,
            env=dict(os.environ, AWS_MAX_ATTEMPTS='1', AWS_RETRY_MODE='standard', AWS_PAGER=''))
    need(result.returncode == 0 and len(result.stdout) <= 2_000_000,
         'management-response-uncertain-retain-intent-no-resend')
    return decode(result.stdout)


def authority(state, ticket, plan_module):
    a = state.get('active') or {}
    need(state.get('authority') == 'github' and state.get('enabled') is True and
         state.get('macPublisherEnabled') is False and a.get('ticket') == ticket and
         digest(a['plan']) == ticket and a.get('phase') in PHASES and
         a['publishedBefore'] == state['published'] and not state['published'].get('recoveryRequired') and
         a['index'] == 1 and len(a['results']) == 1, 'same-completed-host-ticket-required')
    context = a['hostContext'];p = context['cohostPlan']
    need(context['kind'] == 'cohost-migrate' and context['service'] == 'database-cohost' and
         context['batchTicket'] == ticket and p['sourceCommit'] == a['plan']['sourceCommit'] and
         a['plan']['operations'] == [plan_module.operation(p, p['createdAt'])], 'fixed-cohost-context-mismatch')
    return a, p


def host_receipt(a, p, ticket, plan_module, ssm):
    value = aws('ssm', 'get-command-invocation', {'CommandId': a['resultId'],
                'InstanceId': INSTANCE, 'PluginName': 'publishApproved'})
    if value.get('DocumentName') == ssm.DOCUMENT_ARN:
        value = dict(value, DocumentName=ssm.DOCUMENT)
    need(ssm.invocation_status(value, a['resultId'])['status'] == 'success' and
         not value.get('StandardErrorContent'), 'original-host-command-not-successful')
    raw_result = value.get('StandardOutputContent', '')
    need(isinstance(raw_result, str) and len(raw_result) < 20000, 'host-receipt-too-large')
    result = decode(raw_result)
    need(result.get('requestTicket') == digest(a['hostContext']) and result.get('batchTicket') == ticket and
         type(result.get('checkedAt')) is int and a['requestedAt'] <= result['checkedAt'] <=
         a['results'][0]['checkedAt'], 'host-receipt-not-bound-to-original-operation')
    plan_module.validate_result(p, {k: v for k, v in result.items()
                                   if k not in ('requestTicket', 'batchTicket', 'checkedAt')})
    return result


def report_binding(report, a, ticket, host, now):
    need(report.get('ticket') == ticket and report.get('requestTicket') == host['requestTicket'] and
         report.get('resultId') == a['resultId'] and report.get('humanAcceptanceConfirmed') is False and
         type(report.get('startedAt')) is int and type(report.get('finishedAt')) is int and
         host['checkedAt'] <= report['startedAt'] <= report['finishedAt'] <= now and
         now - report['finishedAt'] <= 3600, 'report-not-from-this-completed-host-run')


def restore_report(directory, a, p, ticket, host, manifest, now):
    c, capture_hash = read_json(directory / 'restore.capture.json')
    exact(c, 'version kind ticket requestTicket resultId startedAt finishedAt humanAcceptanceConfirmed '
          'backupKey backupCipherSha256 cipherPath apiImageId pgImageId resolverToolSha256 '
          'restoreToolSha256 resolverReportSha256 restoreReportSha256 resolverExitCode restoreExitCode')
    report_binding(c, a, ticket, host, now)
    need(c['version'] == 1 and c['kind'] == 'cohost-owner-mac-rehearsal' and
         c['resolverToolSha256'] == RESOLVER_TOOL_SHA and c['restoreToolSha256'] == RESTORE_TOOL_SHA and
         c['resolverExitCode'] == 0 and type(c['resolverExitCode']) is int and
         c['restoreExitCode'] == 0 and type(c['restoreExitCode']) is int and
         c['apiImageId'] == p['target']['services']['api']['imageId'] and
         c['pgImageId'] == manifest['postgresImageId'] and
         c['backupKey'] == host['backupKey'] and c['backupCipherSha256'] == host['backupCipherSha256'],
         'restore-capture-image-tool-or-backup-mismatch')
    need(hashlib.sha256(read_bytes(RESTORE_TOOL, private=False)).hexdigest() == RESTORE_TOOL_SHA and
         hashlib.sha256(read_bytes(RESOLVER_TOOL, private=False)).hexdigest() == RESOLVER_TOOL_SHA,
         'restore-producer-source-changed')
    cipher_hash, cipher_size = file_hash(c['cipherPath'])
    need(cipher_hash == host['backupCipherSha256'] and cipher_size > 0, 'actual-owner-cipher-mismatch')
    resolver, resolver_hash = read_json(directory / 'resolver.report.json')
    restored, restored_hash = read_json(directory / 'restore.report.json')
    need(resolver_hash == c['resolverReportSha256'] and restored_hash == c['restoreReportSha256'],
         'native-restore-report-changed')
    need(all(resolver.get(k) is True for k in ('payloadVerified', 'databaseDumpHeaderValid',
         'latestJournalsVerified', 'ownerKeyRemainsOnMac')) and resolver.get('databaseOnly') is False and
         resolver.get('readyToServe') is False and type(resolver.get('filesVerified')) is int and
         resolver['filesVerified'] > 0, 'resolver-native-report-incomplete')
    need(all(restored.get(k) is True for k in ('passed', 'databaseRestored', 'deletionJournalsApplied',
         'deletedSubjectsAbsent', 'temporaryContainersRemoved', 'imageConfigDigestsVerified')) and
         restored.get('apiImageId') == c['apiImageId'] and
         restored.get('pgImageId') == c['pgImageId'] and
         all(restored.get(k) is False for k in ('canServe', 'databaseOnly', 'externalNetwork',
         'productionCredentialsInjected', 'apiOrWorkersStarted', 'realPaymentMailAIInvoked')) and
         restored.get('publishedPorts') == 0 and restored.get('hostMounts') == 0 and
         restored.get('invalidIndexes') == 0 and type(restored.get('restoredTables')) is int and
         restored['restoredTables'] > 0 and sha(restored.get('latestJournalCaptureSha256')),
         'native-isolated-restore-replay-or-cleanup-incomplete')
    head = aws('s3api', 'head-object', {'Bucket': BUCKET, 'Key': host['backupKey']})
    need(head.get('ContentLength') == cipher_size and head.get('ServerSideEncryption') == 'AES256',
         'original-off-host-backup-size-or-encryption-mismatch')
    return capture_hash


def website_report(directory, a, p, ticket, host, now):
    report, report_hash = read_json(directory / 'website.report.json')
    exact(report, 'version kind ticket requestTicket resultId sourceCommit startedAt finishedAt '
          'humanAcceptanceConfirmed home health browser')
    report_binding(report, a, ticket, host, now)
    need(report['version'] == 1 and report['kind'] == 'cohost-site-tool-verification' and
         report['sourceCommit'] == p['sourceCommit'], 'site-report-source-mismatch')
    home, health, browser = report['home'], report['health'], report['browser']
    exact(home, 'url statusCode bodySha256')
    exact(health, 'url statusCode bodySha256')
    exact(browser, 'url title readyState consoleErrorCount failedAppRequests screenshotSha256')
    need(home['url'] == browser['url'] == 'https://www.jessicakylin.com/' and
         home['statusCode'] == health['statusCode'] == 200 and
         health['url'] in ('https://www.jessicakylin.com/api/health', 'https://43.213.13.28/api/health'),
         'fixed-site-observations-not-successful')
    html = read_bytes(directory / 'website-home.html', limit=3_000_000)
    body = read_bytes(directory / 'website-health.json')
    shot = read_bytes(directory / 'website.png', limit=20_000_000)
    need(hashlib.sha256(html).hexdigest() == home['bodySha256'] and
         hashlib.sha256(body).hexdigest() == health['bodySha256'] and
         hashlib.sha256(shot).hexdigest() == browser['screenshotSha256'] and
         shot.startswith(b'\x89PNG\r\n\x1a\n') and len(shot) > 1024 and
         re.search(rb'<title[^>]*>[^<]*KINU', html, re.I), 'actual-site-artifacts-not-matching-report')
    payload = decode(body);data = payload.get('data', payload)
    need(data.get('status') == 'ok' and data.get('database') == 'connected' and
         data.get('schemaVersion') == p['schema'] and isinstance(browser['title'], str) and
         'KINU' in browser['title'].upper() and browser['readyState'] == 'complete' and
         type(browser['consoleErrorCount']) is int and browser['consoleErrorCount'] == 0 and
         type(browser['failedAppRequests']) is int and browser['failedAppRequests'] == 0,
         'site-tool-observation-or-database-health-incomplete')
    return report_hash


def secret_state(directory, p, promoted_allowed):
    prepared, _ = read_json(directory / 'preparation.intent.json')
    manifest_raw = read_bytes(directory / 'package-manifest.json')
    manifest = decode(manifest_raw)
    need(hashlib.sha256(manifest_raw).hexdigest() == p['package']['sha256'] and
         prepared.get('putIssued') is True and prepared.get('pendingReadbackPassed') is True,
         'unverified-preparation-intent-or-package')
    spec = prepared['spec'];old_id = spec['oldAppSecretVersionId'];new_id = spec['pendingVersionId']
    need(spec['release'] == 'KT-RDS-COHOST-20261211' and spec['instance'] == INSTANCE and
         sha(spec['migrationId']) and new_id == p['target']['appSecretVersionId'] and
         new_id == hashlib.sha256(('KT-RDS-COHOST-20261211:' + spec['migrationId']).encode()).hexdigest() and
         old_id == manifest['appSecretVersionId'] and old_id != new_id,
         'prepared-secret-versions-not-bound-to-migration-package')
    metadata = aws('secretsmanager', 'describe-secret', {'SecretId': SECRET})
    need(metadata.get('ARN') == SECRET and not metadata.get('RotationEnabled'), 'unexpected-secret-or-rotation')
    stages = metadata['VersionIdsToStages']
    current = [k for k, v in stages.items() if 'AWSCURRENT' in v]
    pending = [k for k, v in stages.items() if 'AWSPENDING' in v]
    need(current == [old_id] or (promoted_allowed and current == [new_id]), 'original-current-version-drifted')
    need(pending == [new_id], 'unique-fixed-pending-version-required')
    old_result = aws('secretsmanager', 'get-secret-value', {'SecretId': SECRET, 'VersionId': old_id})
    new_result = aws('secretsmanager', 'get-secret-value', {'SecretId': SECRET, 'VersionId': new_id})
    need(old_result['VersionId'] == old_id and new_result['VersionId'] == new_id,
         'secret-version-readback-mismatch')
    old, new = decode(old_result['SecretString']), decode(new_result['SecretString'])
    need(new == prepared['newSecret'] and digest(new) == manifest['files']['app-secret.json'] and
         old.get('DB_HOST', '').startswith(RDS + '.') and old.get('POSTGRES_DB') == 'kinu_test' and
         old.get('POSTGRES_USER') == 'kinuapp' and not old.get('DATABASE_URL') and
         set(old) <= set(new) and {k for k in old.keys() | new.keys() if old.get(k) != new.get(k)} <=
         set(DATABASE) | {'POSTGRES_PASSWORD'} and all(new.get(k) == v for k, v in DATABASE.items()),
         'unrelated-secret-values-changed')
    need(isinstance(new.get('POSTGRES_PASSWORD'), str) and re.fullmatch(r'[A-Za-z0-9_-]{64}', new['POSTGRES_PASSWORD']) and
         new['POSTGRES_PASSWORD'] != old.get('POSTGRES_PASSWORD') and
         not any(new.get(k) for k in ('PGHOST', 'PGHOSTADDR', 'PGPORT', 'PGDATABASE', 'PGUSER',
                                      'PGPASSWORD', 'PGSERVICE', 'PGSERVICEFILE', 'PGPASSFILE')),
         'unreviewed-database-secret-binding')
    return old_id, new_id, current == [new_id], manifest


def collect(args):
    global SELF_SHA
    os.umask(0o077);sys.dont_write_bytecode = True
    configure_local_paths(args.local_ops_root, args.migration_directory)
    SELF_SHA = hashlib.sha256(read_bytes(Path(__file__), private=False)).hexdigest()
    directory = Path(args.private_directory).absolute()
    need(directory.is_dir() and not any(x.is_symlink() for x in (directory, *directory.parents)) and
         directory.stat().st_uid == os.getuid() and not directory.stat().st_mode & 0o077,
         'existing-owner-private-final-directory-required')
    need(sha(args.ticket), 'fixed-ticket-required')
    fd = os.open(directory / 'finalization.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as lock:
        info = os.fstat(lock.fileno())
        need(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1 and
             not info.st_mode & 0o077, 'private-finalization-lock-required')
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return locked_collect(args, directory)


def locked_collect(args, directory):
    old_api = legacy()
    initial, _ = old_api.read_state()
    source = (initial.get('active') or {}).get('plan', {}).get('sourceCommit')
    plan_module, ssm, shared, remote, evidence_module, transport_module = protocol(source)
    writes = False
    def api(method, path, body=None):
        transport_module.check_request(method, path, body)
        need(method == 'GET' or writes, 'dry-run-cannot-publish-evidence')
        return old_api.api(method, path.removeprefix(shared.PREFIX), body)
    store, evidence = shared.SharedStore(api), remote.RemoteEvidenceStore(api)
    state, _ = store.read();a, p = authority(state, args.ticket, plan_module)
    config_result = subprocess.run(['git', '-C', str(REPO), 'show',
        source + ':tools/github-services/release-config.json'], capture_output=True, timeout=15)
    need(config_result.returncode == 0, 'published-release-profile-unavailable')
    config = decode(config_result.stdout)
    if config.get('releaseType') == 'selectable':
        config = config['releases']['cohost']
    need(config.get('releaseType') == 'cohost' and config.get('finalCollectorSha256') == SELF_SHA and
         old_api.api('GET', 'git/ref/heads/main')['object']['sha'] == source,
         'final-collector-not-pinned-in-current-reviewed-source')
    identity = aws('sts', 'get-caller-identity', {})
    arn = identity.get('Arn', '')
    need(identity.get('Account') == ACCOUNT and
         (arn == 'arn:aws:iam::' + ACCOUNT + ':root' or
          arn.endswith(':user/kinu-admin') or ':assumed-role/kinu-admin/' in arn),
         'existing-authorized-management-identity-required')
    journal_path = directory / 'finalization.journal.json'
    journal = read_json(journal_path)[0] if journal_path.exists() else None
    host = host_receipt(a, p, args.ticket, plan_module, ssm)
    old_id, new_id, promoted, manifest = secret_state(directory, p, bool(journal and journal['promotionIssued']))
    now = int(time.time())
    restore_hash = restore_report(directory, a, p, args.ticket, host, manifest, now)
    website_hash = website_report(directory, a, p, args.ticket, host, now)
    rds = aws('rds', 'describe-db-instances', {'DBInstanceIdentifier': RDS})['DBInstances']
    need(len(rds) == 1 and rds[0]['DBInstanceIdentifier'] == RDS and
         rds[0]['DBInstanceStatus'] == 'available', 'original-rds-not-preserved-available')
    fixed = {'version': 1, 'ticket': args.ticket, 'requestTicket': host['requestTicket'],
             'resultId': a['resultId'], 'sourceCommit': source, 'collectorSha256': SELF_SHA,
             'packageSha256': p['package']['sha256'], 'oldVersionId': old_id, 'newVersionId': new_id,
             'hostReceiptSha256': digest(host), 'restoreEvidenceSha256': restore_hash,
             'websiteEvidenceSha256': website_hash, 'backupKey': host['backupKey'],
             'backupCipherSha256': host['backupCipherSha256'], 'publishedSha256': digest(state['published'])}
    intent_path = directory / 'finalization.intent.json'
    if intent_path.exists():
        intent, _ = read_json(intent_path)
        need({k: v for k, v in intent.items() if k not in ('createdAt', 'expiresAt')} == fixed,
             'sealed-finalization-inputs-changed')
    else:
        need(not args.apply_finalization, 'dry-preparation-required-before-apply')
        intent = dict(fixed, createdAt=now, expiresAt=now + 3600)
        save(intent_path, intent)
    intent_sha = digest(intent)
    if not args.apply_finalization:
        return {'prepared': True, 'intentSha256': intent_sha, 'ticket': args.ticket,
                'promotionPerformed': False, 'cloudWrites': 0, 'humanAcceptanceConfirmed': False}
    need(args.apply_finalization == intent_sha and intent['createdAt'] <= now < intent['expiresAt'],
         'explicit-current-dry-intent-approval-required')
    if journal is None:
        journal = {'intentSha256': intent_sha, 'promotionIssued': False,
                   'evidenceWriteIssued': False, 'pinWriteIssued': False}
        save(journal_path, journal)
    need(journal['intentSha256'] == intent_sha, 'existing-attempt-belongs-to-another-intent')
    def fresh_authority():
        current, revision = store.read();active, planned = authority(current, args.ticket, plan_module)
        need(active['resultId'] == a['resultId'] and active['hostContext'] == a['hostContext'] and
             digest(current['published']) == fixed['publishedSha256'] and planned == p and
             old_api.api('GET', 'git/ref/heads/main')['object']['sha'] == source,
             'same-ticket-authority-changed-before-write')
        return current, revision
    fresh_authority()
    if not journal['promotionIssued']:
        need(not promoted, 'unexpected-prior-promotion')
        # Read current/pending contents and stages again immediately before send.
        secret_state(directory, p, False)
        journal['promotionIssued'] = True;save(journal_path, journal, replace=True)
        result = aws('secretsmanager', 'update-secret-version-stage', {
            'SecretId': SECRET, 'VersionStage': 'AWSCURRENT', 'MoveToVersionId': new_id,
            'RemoveFromVersionId': old_id}, mutate=True)
        need(result.get('ARN') == SECRET, 'promotion-response-uncertain-no-resend')
    # A previously issued promotion is only read back, never automatically resent.
    _, _, promoted, _ = secret_state(directory, p, True)
    need(promoted, 'issued-promotion-not-confirmed-do-not-resend')
    fresh_authority()
    facts = {'version': 1, 'kind': 'cohost-final', 'ticket': args.ticket,
             'requestTicket': host['requestTicket'], 'resultId': a['resultId'],
             'hostReceiptSha256': digest(host), 'identity': host['identity'],
             'configurationSha256': host['configurationSha256'], 'bindingSha256': host['bindingSha256'],
             'appSecretVersionId': new_id, 'secretPromoted': True,
             'backupCipherSha256': host['backupCipherSha256'], 'backupKey': host['backupKey'],
             'ownerRestoreVerified': True, 'restoreEvidenceSha256': restore_hash,
             'websiteAccepted': True, 'websiteEvidenceSha256': website_hash,
             'pendingRecordsPreserved': host['pendingRecordsPreserved'], 'rdsPreserved': True,
             'ownerRestoreMode': 'owner-mac-tool-rehearsal', 'websiteVerificationMode': 'tool-verification',
             'humanAcceptanceConfirmed': False}
    plan_module.validate_final(facts)
    if 'record' not in journal:
        journal['record'] = evidence_module.receipt('final', args.ticket, source, int(time.time()), SELF_SHA, facts)
        journal['evidenceKey'] = digest(journal['record']);save(journal_path, journal, replace=True)
    need(journal['record']['facts'] == facts and journal['evidenceKey'] == digest(journal['record']),
         'issued-final-evidence-changed')
    record, key = journal['record'], journal['evidenceKey']
    need(record['kind'] == 'final' and record['subject'] == args.ticket and
         record['sourceCommit'] == source and record['collectorSha256'] == SELF_SHA and
         type(record['checkedAt']) is int and host['checkedAt'] <= record['checkedAt'] <= int(time.time()),
         'sealed-final-receipt-source-changed')
    remote.checked_record(record)
    writes = True
    if not journal['evidenceWriteIssued']:
        fresh_authority()
        journal['evidenceWriteIssued'] = True;save(journal_path, journal, replace=True)
        path = remote.RemoteEvidenceStore.path(key)
        result = api('PUT', shared.PREFIX + 'contents/' + path, {'branch': shared.BRANCH,
            'message': 'Record same-ticket cohost management tool verification',
            'content': base64.b64encode(raw(record)).decode()})
        need(result['content']['path'] == path and result['content']['sha'] == shared.blob_sha(raw(record)),
             'evidence-write-response-uncertain-no-resend')
    need(evidence.get(key) == record, 'issued-evidence-readback-failed-no-resend')
    current, revision = fresh_authority()
    pin = {'evidenceSha256': key, 'collectorSha256': SELF_SHA}
    existing = current.get('cohostFinalEvidence', {}).get(args.ticket)
    if not journal['pinWriteIssued']:
        need(existing is None, 'different-final-evidence-pin-exists')
        current.setdefault('cohostFinalEvidence', {})[args.ticket] = pin
        journal['pinWriteIssued'] = True;save(journal_path, journal, replace=True)
        store.write(revision, current, 'Pin same-ticket cohost final evidence; retain lock for controller completion')
    readback, _ = store.read()
    authority(readback, args.ticket, plan_module)
    need(readback.get('cohostFinalEvidence', {}).get(args.ticket) == pin, 'pin-readback-unconfirmed-no-resend')
    return {'finalEvidencePinned': True, 'ticket': args.ticket, 'evidenceSha256': key,
            'appSecretVersionId': new_id, 'promotionReadbackVerified': True,
            'controllerCompletionRequired': True, 'sharedLockRetained': True,
            'ownerRestoreMode': 'owner-mac-tool-rehearsal', 'websiteVerificationMode': 'tool-verification',
            'humanAcceptanceConfirmed': False, 'rdsDeleted': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ticket', required=True)
    parser.add_argument('--private-directory', type=Path, required=True)
    parser.add_argument('--local-ops-root', type=Path, required=True)
    parser.add_argument('--migration-directory', type=Path, required=True)
    parser.add_argument('--apply-finalization', metavar='DRY_INTENT_SHA256')
    args = parser.parse_args()
    try:
        result = collect(args)
    except Exception as error:
        print(json.dumps({'completed': False, 'failureType': type(error).__name__,
                          'sharedLockRetained': True, 'automaticRetry': False}))
        return 1
    print(json.dumps(result, sort_keys=True));return 0


if __name__ == '__main__':
    raise SystemExit(main())
