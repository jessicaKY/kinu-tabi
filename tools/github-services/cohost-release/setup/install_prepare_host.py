"""Fixed admin preparation, following the existing reviewed runtime installer.

No service/container start/stop, IAM change, secret write, RDS mutation, or
publication. Install the fixed executor, preload reviewed images, and prepare
private local materials under the existing shared preparation reservation.
"""
import argparse
import base64
import fcntl
import gzip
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

ROOT = Path('/opt/kinu/cd')
RELEASE = 'KT-RDS-COHOST-20261211'
PLAN = 'KT-RDS-COHOST-PREP-20261211'
ROLES = ('api', 'hold-expiry', 'payment-reconcile', 'lifecycle-worker', 'try-on-worker')


def need(value, code):
    if not value:
        raise ValueError(code)


def raw(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False) + '\n').encode()


def digest(value):
    return hashlib.sha256(raw(value)).hexdigest()


def protected(path, limit=512_000_000):
    path = Path(path)
    for parent in (path, *path.parents):
        info = parent.lstat()
        need(info.st_uid == 0 and not stat.S_ISLNK(info.st_mode) and not info.st_mode & 0o022,
             'unprotected-install-input')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= limit,
             'invalid-install-input')
        return stream.read(limit + 1)


def command(args, timeout=180):
    result = subprocess.run(args, capture_output=True, timeout=timeout,
        env={'PATH': '/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin', 'HOME': '/nonexistent',
             'LANG': 'C.UTF-8', 'AWS_MAX_ATTEMPTS': '1', 'AWS_RETRY_MODE': 'standard', 'AWS_PAGER': ''})
    need(result.returncode == 0 and len(result.stdout) <= 4_000_000,
         'fixed-preparation-command-failed-retain-lock')
    return result.stdout


def save_new(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(data);stream.flush();os.fsync(stream.fileno())


def atomic(path, data):
    fd, name = tempfile.mkstemp(prefix='.cohost-install-', dir=path.parent)
    with os.fdopen(fd, 'wb') as stream:
        os.fchmod(stream.fileno(), 0o600);stream.write(data);stream.flush();os.fsync(stream.fileno())
    os.replace(name, path)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--migration-id', required=True)
    args = parser.parse_args()
    need(os.geteuid() == 0 and re.fullmatch('[0-9a-f]{64}', args.migration_id), 'fixed-root-preparation-required')
    os.umask(0o077);sys.dont_write_bytecode = True
    directory = ROOT / 'cohost-preparation' / args.migration_id
    installation = json.loads(protected(directory / 'installation.json', 1_000_000))
    need(set(installation) == {'inputs', 'intent'}, 'installation-envelope-changed')
    inputs, intent = installation['inputs'], installation['intent']
    need(inputs['plan'] == PLAN and inputs['release'] == RELEASE and
         inputs['instance'] == 'i-0822339ee16c1a738' and inputs['region'] == 'ap-east-2' and
         inputs['migrationId'] == args.migration_id == intent['migrationId'] and
         hashlib.sha256(protected(Path(__file__))).hexdigest() == inputs['installerSha256'],
         'unreviewed-installer-or-scope')
    previous = json.loads(protected(ROOT / 'executor-activation.json'))
    need(previous == inputs['previousRuntime'] and
         hashlib.sha256(protected(ROOT / 'host_executor.py')).hexdigest() == previous['loaderSha256'],
         'installed-runtime-drifted')
    sys.path.insert(0, str(ROOT / 'executors' / previous['bundleSha256']))
    from host_github import HostGitReader, read_authority
    from bootstrap_host import normalized_configuration
    reader = HostGitReader()
    def authority():
        state, _ = read_authority(reader)
        a = state.get('active') or {}
        need(state.get('authority') == 'github' and state.get('enabled') is True and
             state.get('macPublisherEnabled') is False and not state['published'].get('recoveryRequired') and
             a.get('phase') == 'cohost-preparation' and a.get('plan') == PLAN and
             a.get('inputsSha256') == digest(inputs) and a.get('migrationId') == args.migration_id and
             a.get('owner') == inputs['owner'] and a.get('sourceCommit') == inputs['sourceCommit'] and
             a.get('publishedBefore') == state['published'] and digest(state) == intent['authoritySha256'],
             'fresh-shared-preparation-authority-changed')
        return state
    def baseline():
        need(set(inputs['baseline']) == set(ROLES), 'five-current-writers-required')
        for role, old in inputs['baseline'].items():
            value = json.loads(command(['docker', 'inspect', 'kinu-tabi-test-' + role + '-1']))[0]
            paths = value['Config']['Labels']['com.docker.compose.project.config_files'].split(',')
            need(value['Id'] == old['containerId'] and value['Image'] == old['imageId'] and
                 value['State']['Running'] is True and value['State']['Paused'] is False and
                 value['State']['StartedAt'] == old['startedAt'] and value['RestartCount'] == old['restarts'] and
                 paths == old['composeOrder'] and digest(normalized_configuration(value, role)) ==
                 old['configurationSha256'] and all(hashlib.sha256(protected(Path(path))).hexdigest() == sha
                 for path, sha in old['composeFiles'].items()), 'live-service-baseline-drifted')
            if role == 'api':
                need(value['State'].get('Health', {}).get('Status') == 'healthy', 'api-not-healthy')
    lock_fd = os.open(ROOT / 'host.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock_fd, 'w') as host_lock:
        lock_info = os.fstat(host_lock.fileno())
        need(stat.S_ISREG(lock_info.st_mode) and lock_info.st_uid == 0 and lock_info.st_nlink == 1 and
             not lock_info.st_mode & 0o077, 'private-host-lock-required')
        fcntl.flock(host_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        authority();baseline()
        need(not (directory / 'installation-result.json').exists(), 'prior-install-attempt-requires-readback')
        manifest_raw = protected(directory / 'bundle-manifest.json')
        need(hashlib.sha256(manifest_raw).hexdigest() == inputs['bundleSha256'], 'bundle-manifest-changed')
        manifest = json.loads(manifest_raw)
        loader = protected(directory / 'host_executor.py')
        need(hashlib.sha256(loader).hexdigest() == inputs['loaderSha256'], 'loader-changed')
        spec = importlib.util.spec_from_file_location('_reviewed_cohost_loader', directory / 'host_executor.py')
        loaded = importlib.util.module_from_spec(spec);spec.loader.exec_module(loaded)
        sources = {name: protected(directory / 'modules' / (name + '.py'), 128000) for name in manifest['modules']}
        loaded.verify_package(manifest, sources)
        for name, expected in inputs['preparationSources'].items():
            need(hashlib.sha256(protected(directory / name)).hexdigest() == expected, 'preparation-source-changed')
        image_raw = protected(directory / 'image-candidates.json')
        need(hashlib.sha256(image_raw).hexdigest() == inputs['imageCandidatesSha256'], 'image-metadata-changed')
        images = json.loads(image_raw)
        need(set(images['services']) == set(ROLES), 'candidate-writer-set-changed')
        archive = inputs['candidateArchive']
        records = authority().get('serviceImageArchives', [])
        proofs = [r for r in records if digest(r) == inputs['imageArchiveRecordSha256']]
        need(len(proofs) == 1 and proofs[0]['sha256'] == archive['sha256'] and
             proofs[0]['bytes'] == archive['bytes'] and all(proofs[0].get(k) is True for k in
             ('downloadVerified', 'restoreLoadVerified', 'sensitiveLayerReviewPassed')),
             'actual-reviewed-remote-image-archive-receipt-required')
        space = os.statvfs(ROOT)
        need(space.f_bavail * space.f_frsize > archive['bytes'] * 3 + 1_000_000_000,
             'insufficient-private-preparation-space')
        transport = protected(directory / 'lfs_transport.py')
        need(hashlib.sha256(transport).hexdigest() == inputs['lfsTransportSha256'], 'fixed-lfs-source-changed')
        scope = {'__name__': '_reviewed_lfs_transport'}
        exec(compile(transport, 'reviewed-lfs-transport', 'exec'), scope)
        archive_path = ROOT / 'artifacts' / (archive['sha256'] + '.docker.tar.gz')
        if not archive_path.exists():
            scope['LFS'](scope['host_download_headers'](), base=scope['SSH_BASE']).download(
                archive['sha256'], archive['bytes'], archive_path)
        data = protected(archive_path)
        need(len(data) == archive['bytes'] and hashlib.sha256(data).hexdigest() == archive['sha256'],
             'fixed-image-archive-mismatch')
        del data
        authority();save_new(directory / 'image-load-intent.json', raw(archive))
        command(['docker', 'image', 'load', '--input', str(archive_path)], 240)
        for role, candidate in images['services'].items():
            image = json.loads(command(['docker', 'image', 'inspect', candidate['imageId']]))[0]
            old = json.loads(command(['docker', 'image', 'inspect', inputs['baseline'][role]['imageId']]))[0]
            need(image['Id'] == candidate['imageId'] and image['Architecture'] == 'arm64' and
                 image['Os'] == 'linux' and image['Config'] == old['Config'], 'preloaded-image-runtime-config-differs')
        pg = json.loads(command(['docker', 'image', 'inspect', inputs['postgresImageId']]))[0]
        need(pg['Id'] == inputs['postgresImageId'] and pg['Architecture'] == 'arm64' and
             dict(e.split('=', 1) for e in pg['Config']['Env']).get('PG_MAJOR') == '16', 'pinned-pg16-image-not-preloaded')
        baseline();authority()
        destination = ROOT / 'executors' / inputs['bundleSha256']
        need(not destination.exists(), 'executor-install-already-attempted-do-not-repeat')
        destination.mkdir(mode=0o700)
        for name, content in sources.items():
            save_new(destination / (name + '.py'), content)
        save_new(destination / 'manifest.json', manifest_raw)
        save_new(destination / 'previous-loader.py', protected(ROOT / 'host_executor.py'))
        save_new(destination / 'previous-activation.json', raw(previous))
        save_new(destination / 'installation-inputs.json', raw(inputs))
        (ROOT / 'cohost-input').mkdir(mode=0o700, exist_ok=True)
        baseline();authority()
        atomic(ROOT / 'host_executor.py', loader)
        activation = {'version': 1, 'enabled': True, 'bundleSha256': inputs['bundleSha256'],
                      'loaderSha256': inputs['loaderSha256']}
        atomic(ROOT / 'executor-activation.json', raw(activation))
        need(json.loads(protected(ROOT / 'executor-activation.json')) == activation and
             hashlib.sha256(protected(ROOT / 'host_executor.py')).hexdigest() == inputs['loaderSha256'],
             'executor-activation-readback-failed')
        baseline();authority()
        # The preparer takes host.lock itself; keep the GitHub reservation stable
        # while releasing this process's lock for the fixed child invocation.
        fcntl.flock(host_lock, fcntl.LOCK_UN)
        child = ('import json,sys;sys.dont_write_bytecode=True;'
                 'sys.path.insert(0,' + repr(str(destination)) + ');'
                 'sys.path.insert(0,' + repr(str(directory)) + ');'
                 'from host_github import HostGitReader;from prepare_host_materials import prepare;'
                 'print(json.dumps(prepare(' + repr(args.migration_id) + ',HostGitReader()),sort_keys=True))')
        preparation = json.loads(command(['/usr/bin/python3', '-I', '-c', child], 240))
        fcntl.flock(host_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        baseline();authority()
        need(preparation['baseline'] == inputs['baseline'] and preparation['migrationId'] == args.migration_id,
             'material-preparation-baseline-changed')
        package_raw = protected(ROOT / 'cohost-input' / preparation['package']['sha256'] / 'manifest.json')
        need(hashlib.sha256(package_raw).hexdigest() == preparation['package']['sha256'],
             'prepared-private-manifest-changed')
        result = {'plan': PLAN, 'planSha256': digest(inputs), 'migrationId': args.migration_id,
                  'bundleSha256': inputs['bundleSha256'], 'loaderSha256': inputs['loaderSha256'],
                  'runtimeDocument': inputs['runtimeDocument'], 'packageSha256': preparation['package']['sha256'],
                  'postgresRepoDigests': pg.get('RepoDigests', []),
                  'images': {r: images['services'][r]['imageId'] for r in ROLES}, 'imagesLoaded': True,
                  'executorEnabled': True, 'servicesUnchanged': True, 'privateKeyExported': False,
                  'deployed': False, 'preparation': preparation, 'packageManifest': json.loads(package_raw)}
        save_new(directory / 'installation-result.json', raw(result))
        response = {'prepared': True, 'receiptSha256': digest(result),
                    'receiptGzipBase64': base64.b64encode(gzip.compress(raw(result), mtime=0)).decode()}
        need(len(raw(response)) < 20000, 'safe-ssm-receipt-bound-exceeded-use-recorded-host-result')
        print(json.dumps(response, sort_keys=True))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(json.dumps({'prepared': False, 'failureType': type(error).__name__,
                          'automaticRetry': False, 'sharedLockRetained': True}))
        raise SystemExit(1)
