"""Management-side candidate: one fixed AWSPENDING version, never promotion.

Call prepare(spec, private_directory, fresh_shared_authority_reader) only from
the existing authorized coordinator. No standalone CLI, arbitrary AWS operation,
secret printing, automatic Put retry or change to AWSCURRENT.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess
import tempfile
from preparation_contract import (ACCOUNT, REGION, SECRET, DATABASE, authority, need,
                                  raw, validate_intent, validate_transition)


def private_directory(path):
    path = Path(path).absolute()
    need(not any(p.is_symlink() for p in (path, *path.parents)), 'symlink-private-directory')
    info = path.stat()
    need(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077,
         'private-directory-required')
    return path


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


def read_private(path):
    need(not path.is_symlink(), 'symlink-intent')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        need(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
             and not info.st_mode & 0o077 and info.st_size <= 2000000, 'private-intent-required')
        return json.load(stream)


def aws(service, operation, request):
    allowed = {('sts', 'get-caller-identity'), ('secretsmanager', 'describe-secret'),
               ('secretsmanager', 'get-secret-value'), ('secretsmanager', 'put-secret-value')}
    need((service, operation) in allowed, 'unapproved-management-operation')
    if service == 'secretsmanager':
        need(request.get('SecretId') == SECRET, 'unapproved-secret')
    if operation == 'put-secret-value':
        need(request.get('VersionStages') == ['AWSPENDING'], 'only-pending-stage-permitted')
    env = dict(os.environ, AWS_MAX_ATTEMPTS='1', AWS_RETRY_MODE='standard', AWS_PAGER='')
    # macOS AWS CLI requires a real JSON file. Secret values never enter argv.
    endpoint = 'https://' + service + '.' + REGION + '.amazonaws.com'
    with tempfile.TemporaryDirectory(prefix='kinu-cohost-secret-request-') as temporary:
        parent = Path(temporary)
        need(parent.stat().st_uid == os.getuid() and not parent.stat().st_mode & 0o077,
             'private-request-directory-required')
        with tempfile.NamedTemporaryFile(mode='wb', dir=parent, delete=False) as stream:
            os.fchmod(stream.fileno(), 0o600);stream.write(raw(request));stream.flush();os.fsync(stream.fileno())
            request_path = Path(stream.name)
        try:
            result = subprocess.run(['aws', '--profile', 'kinu-admin', '--region', REGION, '--endpoint-url', endpoint,
                                     '--no-cli-pager', service, operation, '--cli-input-json', 'file://' + str(request_path)],
                                    capture_output=True, timeout=60, env=env)
        finally:
            request_path.unlink(missing_ok=True)
    need(result.returncode == 0, 'management-call-failed-retain-intent-no-resend')
    return json.loads(result.stdout)


def stage_metadata(spec):
    value = aws('secretsmanager', 'describe-secret', {'SecretId': SECRET})
    need(value.get('ARN') == SECRET and not value.get('RotationEnabled'), 'unexpected-secret-or-rotation')
    versions = value['VersionIdsToStages']
    current = [k for k, stages in versions.items() if 'AWSCURRENT' in stages]
    pending = [k for k, stages in versions.items() if 'AWSPENDING' in stages]
    need(current == [spec['oldAppSecretVersionId']] and
         pending in ([], [spec['pendingVersionId']]), 'secret-stages-conflict')
    return versions


def prepare(spec, directory, read_authority):
    """Returns only nonsecret IDs/status. A failed issued PUT is never resent."""
    validate_intent(spec)
    directory = private_directory(directory)
    lock_fd = os.open(directory / 'prepare.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(lock_fd)
        need(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
             and not info.st_mode & 0o077, 'private-prepare-lock-required')
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        authority(spec, read_authority)
        identity = aws('sts', 'get-caller-identity', {})
        arn = identity.get('Arn', '')
        need(identity.get('Account') == ACCOUNT and
             (arn == 'arn:aws:iam::' + ACCOUNT + ':root' or
              arn.endswith(':user/kinu-admin') or ':assumed-role/kinu-admin/' in arn),
             'existing-kinu-admin-identity-required')
        path = directory / (spec['migrationId'] + '.intent.json')
        versions = stage_metadata(spec)
        current = aws('secretsmanager', 'get-secret-value',
                      {'SecretId': SECRET, 'VersionId': spec['oldAppSecretVersionId'], 'VersionStage': 'AWSCURRENT'})
        need(current['VersionId'] == spec['oldAppSecretVersionId'], 'source-secret-version-differs')
        old = json.loads(current['SecretString'])
        if path.exists():
            intent = read_private(path)
            need(intent.get('spec') == spec and type(intent.get('putIssued')) is bool,
                 'private-intent-differs')
            new = intent['newSecret']
        else:
            need(not any('AWSPENDING' in labels for labels in versions.values()) and
                 spec['pendingVersionId'] not in versions, 'pending-version-already-exists')
            new = dict(old, **DATABASE, POSTGRES_PASSWORD=secrets.token_urlsafe(48))
            validate_transition(old, new)
            intent = {'spec': spec, 'newSecret': new, 'putIssued': False, 'pendingReadbackPassed': False}
            save(path, intent)
        validate_transition(old, new)
        if not intent['putIssued']:
            authority(spec, read_authority)
            versions = stage_metadata(spec)
            need(spec['pendingVersionId'] not in versions and
                 not any('AWSPENDING' in labels for labels in versions.values()), 'pending-stage-changed')
            # Durable before send: timeout/crash can only be followed by readback.
            intent['putIssued'] = True
            save(path, intent, replace=True)
            result = aws('secretsmanager', 'put-secret-value',
                         {'SecretId': SECRET, 'ClientRequestToken': spec['pendingVersionId'],
                          'SecretString': raw(new).decode(), 'VersionStages': ['AWSPENDING']})
            need(result['VersionId'] == spec['pendingVersionId'] and
                 set(result['VersionStages']) == {'AWSPENDING'}, 'pending-put-result-differs')
        pending = aws('secretsmanager', 'get-secret-value',
                      {'SecretId': SECRET, 'VersionId': spec['pendingVersionId'], 'VersionStage': 'AWSPENDING'})
        need(pending['VersionId'] == spec['pendingVersionId'] and
             set(pending['VersionStages']) == {'AWSPENDING'} and json.loads(pending['SecretString']) == new,
             'pending-secret-readback-differs')
        stage_metadata(spec)
        authority(spec, read_authority)
        intent['pendingReadbackPassed'] = True
        save(path, intent, replace=True)
        return {'prepared': True, 'migrationId': spec['migrationId'],
                'oldAppSecretVersionId': spec['oldAppSecretVersionId'],
                'pendingVersionId': spec['pendingVersionId'], 'awscurrentUnchanged': True,
                'promotionPerformed': False}
    finally:
        os.close(lock_fd)
