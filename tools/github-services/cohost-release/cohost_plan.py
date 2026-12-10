"""One approved RDS-to-local transition. Pure schema and injected orchestration.

No arbitrary commands, paths, schema migration, RDS stop/delete, or retries.
Private inputs live under the fixed package directory and are never in this plan.
"""
import re
from common import need, exact, digest, sha

INSTANCE = 'i-0822339ee16c1a738'
REGION = 'ap-east-2'
SOURCE_DATABASE = 'kinu-tabi-test-r2-database-g6xb0l07oytx'
SCHEMA = '0019_image_edits'
ROOT = '/opt/kinu/cd'
ROLES = ('api', 'hold-expiry', 'payment-reconcile', 'lifecycle-worker', 'try-on-worker')
SERVICE = 'database-cohost'
KIND = 'cohost-migrate'
POOL_SOURCE_SHA256 = '401186c73e587f2b75484462e929d7008155e8ac933ec12ab4574f5923105b30'


def image(value):
    return isinstance(value, str) and value.startswith('sha256:') and sha(value[7:])


def validate_identity(value, previous=False):
    need(type(previous) is bool, 'Invalid cohost identity direction')
    exact(value, 'mode images configurationSha256' + ('' if previous else ' bindingSha256'))
    exact(value['images'], ' '.join(ROLES))
    need(value['mode'] == ('rds' if previous else 'local-unix') and
         all(image(v) for v in value['images'].values()) and sha(value['configurationSha256']) and
         (previous or sha(value['bindingSha256'])), 'Invalid fixed five-writer cohost identity')
    return value


def validate(p, now):
    exact(p, 'version sourceCommit createdAt expiresAt instance region sourceDatabase schema '
             'baseline target package maintenanceApproved preservePendingRecords')
    need(p['version'] == 1 and sha(p['sourceCommit'], 40) and p['instance'] == INSTANCE and
         p['region'] == REGION and p['sourceDatabase'] == SOURCE_DATABASE and p['schema'] == SCHEMA,
         'Cohost identity outside fixed migration scope')
    need(type(now) is int and type(p['createdAt']) is int and type(p['expiresAt']) is int and
         p['createdAt'] <= now < p['expiresAt'] <= p['createdAt'] + 3600,
         'Cohost plan expired or not yet valid')
    need(p['maintenanceApproved'] is True, 'Cohost maintenance must be explicitly approved')
    need(p['preservePendingRecords'] is True, 'Pending business records must be preserved unchanged')
    exact(p['baseline'], ' '.join(ROLES))
    for role, b in p['baseline'].items():
        exact(b, 'containerId imageId configurationSha256 composeFiles composeOrder startedAt restarts')
        need(sha(b['containerId']) and image(b['imageId']) and sha(b['configurationSha256']) and
             isinstance(b['startedAt'], str) and b['startedAt'] and
             type(b['restarts']) is int and b['restarts'] >= 0, 'Incomplete current writer identity')
        need(isinstance(b['composeFiles'], dict) and isinstance(b['composeOrder'], list) and
             1 <= len(b['composeOrder']) <= 20 and all(isinstance(x, str) for x in b['composeOrder']) and
             len(b['composeOrder']) == len(set(b['composeOrder'])) and
             set(b['composeOrder']) == set(b['composeFiles']), 'Incomplete protected compose chain')
        for path, value in b['composeFiles'].items():
            need(isinstance(path, str) and re.fullmatch(r'/opt/kinu/[A-Za-z0-9_./-]+', path) and
                 '..' not in path.split('/') and sha(value), 'Unapproved baseline compose file')
    t = p['target']
    exact(t, 'mode bindingSha256 poolSourceSha256 overlaySha256 appSecretVersionId services')
    need(t['mode'] == 'local-unix' and sha(t['bindingSha256']) and sha(t['overlaySha256']) and
         t['poolSourceSha256'] == POOL_SOURCE_SHA256, 'Unreviewed local binding or bounded-pool source')
    need(isinstance(t['appSecretVersionId'], str) and re.fullmatch(
         r'(?:[0-9a-f]{64}|[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})', t['appSecretVersionId']),
         'Fixed pending AppSecret version identifier required')
    exact(t['services'], ' '.join(ROLES))
    for role, c in t['services'].items():
        exact(c, 'imageId configurationSha256 sourceMapSha256 markerSha256')
        need(image(c['imageId']) and c['imageId'] != p['baseline'][role]['imageId'] and
             all(sha(c[k]) for k in ('configurationSha256', 'sourceMapSha256', 'markerSha256')),
             'Every writer needs an archived bounded-pool candidate and approved target configuration')
    exact(p['package'], 'sha256')
    need(sha(p['package']['sha256']), 'Missing immutable cohost package manifest')
    return p


def package_directory(p):
    """Caller-supplied paths are deliberately absent from the public plan."""
    exact(p['package'], 'sha256')
    need(sha(p['package']['sha256']), 'Invalid cohost package identifier')
    return ROOT + '/cohost-input/' + p['package']['sha256']


def previous(p):
    return {'mode': 'rds', 'images': {r: p['baseline'][r]['imageId'] for r in ROLES},
            'configurationSha256': digest(p['baseline'])}


def candidate(p):
    return {'mode': 'local-unix', 'images': {r: p['target']['services'][r]['imageId'] for r in ROLES},
            'configurationSha256': digest(p['target']), 'bindingSha256': p['target']['bindingSha256']}


def operation(p, now):
    validate(p, now)
    return {'id': KIND, 'service': SERVICE, 'kind': KIND, 'candidate': candidate(p),
            'previous': previous(p), 'configurationSha256': digest(p['target'])}


def expected(p):
    """Checks the host must actually establish; this helper itself proves nothing."""
    return {'identity': candidate(p), 'configurationSha256': digest(p['target']), 'schema': SCHEMA,
            'bindingSha256': p['target']['bindingSha256'], 'restoreVerified': True, 'dataMatched': True,
            'poolCapsVerified': True, 'socketVerified': True, 'allWritersResumed': True,
            'rdsPreserved': True, 'appSecretVersionId': p['target']['appSecretVersionId'],
            'secretPromotionRequired': True, 'pendingRecordsPreserved': True}


def validate_backup(value):
    exact(value, 'backupCipherSha256 backupKey')
    need(sha(value['backupCipherSha256']) and isinstance(value['backupKey'], str) and
         re.fullmatch(r'backups/kinu-local-full-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}\.tar\.age', value['backupKey']),
         'Fresh complete encrypted backup identity invalid')
    return value


def validate_result(p, result):
    base = expected(p)
    exact(result, ' '.join(base) + ' backupCreated backupCipherSha256 backupKey')
    need(all((result[k] is v if type(v) is bool else result[k] == v) for k, v in base.items()) and
         result['backupCreated'] is True,
         'Cohost host acceptance differs from approved target')
    validate_backup({k: result[k] for k in ('backupCipherSha256', 'backupKey')})
    return result


def validate_final(facts):
    """Small cohost final-evidence shape; caller must bind it to the active ticket.

    Only an explicitly pinned management collector can attest promotion, owner
    recovery, and the one website acceptance. A content hash alone is not trust.
    """
    exact(facts, 'version kind ticket requestTicket resultId hostReceiptSha256 identity '
          'configurationSha256 bindingSha256 appSecretVersionId secretPromoted '
          'backupCipherSha256 backupKey ownerRestoreVerified restoreEvidenceSha256 '
          'websiteAccepted websiteEvidenceSha256 pendingRecordsPreserved rdsPreserved '
          'ownerRestoreMode websiteVerificationMode humanAcceptanceConfirmed')
    need(type(facts['version']) is int and facts['version'] == 1 and facts['kind'] == 'cohost-final',
         'Invalid cohost final-evidence version')
    for key in ('ticket', 'requestTicket', 'hostReceiptSha256', 'configurationSha256', 'bindingSha256',
                'backupCipherSha256', 'restoreEvidenceSha256', 'websiteEvidenceSha256'):
        need(sha(facts[key]), 'Missing cohost final-evidence fingerprint')
    need(isinstance(facts['resultId'], str) and re.fullmatch(
         r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', facts['resultId']), 'Invalid fixed SSM result ID')
    need(isinstance(facts['appSecretVersionId'], str) and re.fullmatch(
         r'(?:[0-9a-f]{64}|[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})', facts['appSecretVersionId']),
         'Invalid promoted AppSecret version')
    identity = validate_identity(facts['identity'])
    need(identity['configurationSha256'] == facts['configurationSha256'] and
         identity['bindingSha256'] == facts['bindingSha256'], 'Final cohost identity differs')
    validate_backup({k: facts[k] for k in ('backupCipherSha256', 'backupKey')})
    for key in ('secretPromoted', 'ownerRestoreVerified', 'websiteAccepted',
                'pendingRecordsPreserved', 'rdsPreserved'):
        need(facts[key] is True, 'Cohost final management/recovery/acceptance gate incomplete')
    need(facts['ownerRestoreMode'] == 'owner-mac-tool-rehearsal' and
         facts['websiteVerificationMode'] == 'tool-verification' and
         facts['humanAcceptanceConfirmed'] is False,
         'Tool verification must not impersonate human acceptance')
    return facts


def migrate(p, host, journal, now):
    """One attempt; any failure retains the ticket and requires reviewed recovery.

    verify_restored must compare the final RDS exported snapshot with the new DB;
    restoreVerified is local copy verification, not owner/off-host backup recovery.
    The host reads the pinned AWSPENDING version, never writes Secrets Manager;
    same-ticket management promotion and owner recovery are required final gates.
    Draining checks running processes and worker fences, not all-zero persistent
    payment/booking records. The final snapshot comparison preserves those rows.
    The host adapter owns the fixed paths, private credentials, locks and commands.
    """
    validate(p, now)
    host.preflight(p)
    host.authority()
    journal('prepare-database-requested', {'packageSha256': p['package']['sha256']})
    host.prepare_database(p)
    host.authority()
    journal('drain-writers-requested', {'roles': list(ROLES)})
    host.drain_writers(p)
    host.verify_writers_drained(p)
    journal('writers-drained', {'roles': list(ROLES)})
    host.authority()
    journal('restore-database-requested', {'sourceDatabase': SOURCE_DATABASE, 'schema': SCHEMA})
    host.restore_database(p)
    host.verify_restored(p)
    journal('database-copy-verified', {'schema': SCHEMA, 'rdsPreserved': True})
    host.authority()
    journal('switch-bindings-requested', {'bindingSha256': p['target']['bindingSha256']})
    host.switch_bindings(p)
    host.authority()
    # Durable write must complete before any application container can start.
    journal('writes-may-have-started', {'writesMayHaveStarted': True, 'automaticDatabaseRollback': False})
    host.activate_services(p)
    host.verify_candidate(p)
    host.authority()
    journal('resume-writers-requested', {'roles': list(ROLES)})
    host.resume_writers(p)
    result = host.verify_resumed(p)
    need(result == expected(p), 'Cohost writer acceptance incomplete')
    host.authority()
    journal('create-backup-requested', {'encrypted': True, 'ownerRestoreVerified': False})
    backup = validate_backup(host.create_backup(p))
    result = dict(result, backupCreated=True, **backup)
    validate_result(p, result)
    journal('cohost-host-verified', result)
    return result
