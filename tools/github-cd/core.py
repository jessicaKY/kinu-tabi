"""Frontend promotion transaction. No credentials or cloud I/O in this module.

The installed CLI supplies fixed adapters. Tests supply fakes; neither tests nor
the development checkout is an installed production authority.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
import time
import uuid

PROJECT = 'prj_S8T76QIUuf6UsA7cZ1uN8mNUpTCo'
TEAM = 'team_o36lQEnKNFHoegYhXQioOJ38'
DOMAINS = ('www.jessicakylin.com', 'kinu-tabi.vercel.app')
ORIGINS = tuple('https://' + d for d in DOMAINS) + ('https://43.213.13.28',)
NAMESPACE = 'kinu-frontend-production-v1'


class Stop(ValueError):
    pass


def need(value, reason):
    if not value:
        raise Stop(reason)


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True) + '\n').encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def decode(raw):
    def pairs(items):
        result = {}
        for k, v in items:
            need(k not in result, 'Duplicate JSON key')
            result[k] = v
        return result
    need(len(raw) <= 2 * 1024 * 1024, 'JSON too large')
    return json.loads(raw, object_pairs_hook=pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(Stop('Non-finite JSON')))


def read(path):
    with Path(path).open('rb') as f:
        return decode(f.read(2 * 1024 * 1024 + 1))


def sync_dir(path):
    fd = os.open(str(path), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic(path, value, mode=0o600):
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix='.pending-')
    try:
        with os.fdopen(fd, 'wb') as f:
            os.fchmod(f.fileno(), mode)
            f.write(canonical(value)); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)
        sync_dir(path.parent)
    finally:
        Path(tmp).unlink(missing_ok=True)


def exclusive(path, value):
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as f:
        f.write(canonical(value)); f.flush(); os.fsync(f.fileno())
    sync_dir(Path(path).parent)


def match(value, pattern):
    return type(value) is str and re.fullmatch(pattern, value) is not None


def validate_files(files):
    need(type(files) is dict and 'index.html' in files and 1 <= len(files) <= 5000, 'Invalid file inventory')
    total = 0
    for name, meta in files.items():
        need(type(name) is str and match(name, r'[A-Za-z0-9_./@+ -]+') and
             str(PurePosixPath(name)) == name and not name.startswith('/') and
             not any(x in ('.', '..') for x in name.split('/')), 'Unsafe asset path')
        need(type(meta) is dict and set(meta) == {'sha256', 'bytes'} and
             match(meta['sha256'], '[0-9a-f]{64}') and type(meta['bytes']) is int and
             0 <= meta['bytes'] <= 200 * 1024 * 1024, 'Invalid asset digest/size')
        total += meta['bytes']
    need(total <= 1024 * 1024 * 1024, 'Inventory exceeds local archive cap')


def validate_request(request):
    need(type(request) is dict and set(request) == {
        'owner', 'sourceCommit', 'deployment', 'ciRun', 'ciAttempt', 'files', 'routes', 'schema'}, 'Invalid request fields')
    need(match(request['owner'], '[a-zA-Z0-9-]{1,100}') and
         match(request['sourceCommit'], '[0-9a-f]{40}') and
         match(request['deployment'], 'dpl_[a-zA-Z0-9]{10,80}'), 'Invalid identity')
    need(type(request['ciRun']) is int and request['ciRun'] > 0 and
         type(request['ciAttempt']) is int and request['ciAttempt'] > 0, 'Invalid CI reference')
    need(request['schema'] == '0019_image_edits', 'Unreviewed backend schema')
    need(type(request['routes']) is list and len(request['routes']) <= 40 and
         all(match(r, r'/[A-Za-z0-9_/-]*') and '..' not in r and '//' not in r
             and not r.startswith('/api') for r in request['routes']), 'Invalid routes')
    validate_files(request['files'])


def validate_manifest(m, policy_digest):
    need(type(m) is dict and set(m) == {'version', 'namespace', 'releaseId', 'nonce', 'project', 'team',
        'request', 'previousDeployment', 'previousCommit', 'stateDigest', 'policyDigest',
        'deploymentFingerprint', 'servedFilesDigest', 'issuedAt', 'expiresAt'}, 'Invalid manifest fields')
    need(type(m['version']) is int and m['version'] == 1 and m['namespace'] == NAMESPACE and
         m['project'] == PROJECT and m['team'] == TEAM and m['policyDigest'] == policy_digest, 'Wrong manifest scope/policy')
    need(all(match(m[k], '[0-9a-f]{64}') for k in ('stateDigest', 'policyDigest', 'deploymentFingerprint', 'servedFilesDigest')),
         'Invalid fingerprint')
    need(all(match(m[k], '[0-9a-f-]{36}') and str(uuid.UUID(m[k])) == m[k] for k in ('releaseId', 'nonce')), 'Invalid nonce')
    need(type(m['issuedAt']) is int and type(m['expiresAt']) is int and
         0 < m['expiresAt'] - m['issuedAt'] <= 900, 'Invalid approval lifetime')
    validate_request(m['request'])
    need(m['servedFilesDigest'] == digest(m['request']['files']), 'Asset inventory changed')


