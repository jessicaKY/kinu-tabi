"""Fixed protected-material preparation; candidate, no live activation.

The reviewed coordinator/installer calls prepare(migration_id, reader). This is
not an alternative SSM command endpoint. Only fixed read commands and new files
under /opt/kinu/cd/cohost-preparation and cohost-input are permitted. No PG start,
service stop/create, live env write, Secrets Manager write or stage promotion.
"""
import copy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import time
from bootstrap_host import normalized_configuration, protected_file
from cohost_host import INSTALL, PACKAGE_FILES
from database_binding import REQUIRED_FILES
from host_github import read_authority
from preparation_contract import (REGION, SECRET, POOL_SHA, ROLES, authority, digest,
                                  need, raw, service_environment, sha, validate_transition)

ROOT = Path('/opt/kinu/cd')
SOCKET_BIND = '/opt/kinu/postgres/run:/run/kinu-postgres:ro'
AGE_SHA = '41b072352f4561018949623c674d16ef704019b9108a9bbdbd21292efebfc94f'
ASSETS = frozenset(('postgres-compose.yaml', 'postgres-hba.conf', 'postgres-init-role.sh',
                    'backup-local-postgres.py', 'postgres.service', 'backup.timer',
                    'backup.service.template', 'daily-backup.service.template', 'age'))


def root_directory(path):
    path = Path(path)
    for entry in (path, *path.parents):
        info = entry.lstat()
        need(stat.S_ISDIR(info.st_mode) and not stat.S_ISLNK(info.st_mode) and
             info.st_uid == 0 and not info.st_mode & 0o022, 'root-protected-directory-required')
    return path


def protected_private(path, limit=2000000):
    path = Path(path)
    value = protected_file(path, limit)
    info = path.lstat()
    need(not info.st_mode & 0o077 and info.st_nlink == 1, 'private-root-file-required')
    return value


def save(path, value):
    root_directory(path.parent)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(value); stream.flush(); os.fsync(stream.fileno())


def command(args, timeout=30):
    # Every caller below constructs fixed argv. There is intentionally no shell.
    result = subprocess.run(args, capture_output=True, timeout=timeout, env={
        'PATH': '/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin', 'HOME': '/nonexistent',
        'LANG': 'C.UTF-8', 'AWS_MAX_ATTEMPTS': '1', 'AWS_RETRY_MODE': 'standard', 'AWS_PAGER': ''})
    need(result.returncode == 0 and len(result.stdout) <= 4000000, 'fixed-prepare-read-failed')
    return result.stdout


def secret_version(version, stage):
    value = json.loads(command(['aws', '--region', REGION, '--endpoint-url',
                               'https://secretsmanager.ap-east-2.amazonaws.com', '--no-cli-pager', 'secretsmanager',
                               'get-secret-value', '--secret-id', SECRET, '--version-id', version,
                               '--version-stage', stage]))
    need(value['ARN'] == SECRET and value['VersionId'] == version and stage in value['VersionStages'],
         'fixed-secret-version-differs')
    if stage == 'AWSPENDING':
        need(set(value['VersionStages']) == {'AWSPENDING'}, 'pending-was-promoted-or-relabeled')
    return json.loads(value['SecretString'])


def overlay_bytes(environments, targets):
    lines = ['services:']
    for role in ROLES:
        escaped = {key: value.replace('$', '$$') for key, value in environments[role].items()}
        lines.extend(['  ' + json.dumps(role) + ':', '    env_file: !reset []',
                      '    environment: !override ' + json.dumps(escaped, sort_keys=True),
                      '    image: ' + json.dumps(targets[role]['imageId']),
                      '    pull_policy: never', '    volumes:', '      - ' + json.dumps(SOCKET_BIND)])
    return ('\n'.join(lines) + '\n').encode()


def target_configuration(original, role, environment):
    """Fixed short-bind Docker representation; final combined check must confirm.

    Do not weaken normalized_configuration if actual Docker output differs.
    This is an expected hash, not a statement that a new container was inspected.
    """
    value = copy.deepcopy(original)
    need(not any(m.get('Destination') == '/run/kinu-postgres' for m in value['Mounts']),
         'source-already-has-local-socket')
    value['Config']['Env'] = [k + '=' + v for k, v in environment.items()]
    binds = value['HostConfig'].get('Binds') or []
    need(isinstance(binds, list) and SOCKET_BIND not in binds, 'source-bind-shape')
    value['HostConfig']['Binds'] = [*binds, SOCKET_BIND]
    value['Mounts'].append({'Type': 'bind', 'Source': '/opt/kinu/postgres/run',
                            'Destination': '/run/kinu-postgres', 'Mode': 'ro',
                            'RW': False, 'Propagation': 'rprivate'})
    return digest(normalized_configuration(value, role))


def prepare(migration_id, reader):
    """Return a nonsecret plan fragment; retain all private files locally on host."""
    need(os.geteuid() == 0 and sha(migration_id), 'protected-root-preparation-required')
    os.umask(0o077)
    directory = root_directory(ROOT / 'cohost-preparation' / migration_id)
    spec = json.loads(protected_private(directory / 'request.json'))
    need(set(spec) == {'version', 'intent', 'postgresImageId', 'reviewedImageCandidatesSha256',
                      'assetSha256'} and spec['version'] == 1 and
         spec['intent']['migrationId'] == migration_id, 'preparation-request-shape')
    intent = spec['intent']
    fresh_authority = lambda: read_authority(reader, time.time)[0]
    authority(intent, fresh_authority)
    root_directory(ROOT)
    fd = os.open(ROOT / 'host.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        need(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1
             and not info.st_mode & 0o077, 'protected-host-lock-required')
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        authority(intent, fresh_authority)
        receipt_path = directory / 'preparation-receipt.json'
        if receipt_path.exists():
            receipt = json.loads(protected_private(receipt_path))
            need(receipt.get('requestSha256') == digest(spec), 'prepared-request-changed')
            package = root_directory(ROOT / 'cohost-input' / receipt['package']['sha256'])
            manifest_raw = protected_private(package / 'manifest.json')
            need(hashlib.sha256(manifest_raw).hexdigest() == receipt['package']['sha256'],
                 'prepared-package-changed')
            manifest = json.loads(manifest_raw)
            need(set(manifest['files']) == PACKAGE_FILES, 'prepared-file-list-changed')
            for name, expected in manifest['files'].items():
                need(hashlib.sha256(protected_private(package / name, 8000000)).hexdigest() == expected,
                     'prepared-file-changed')
            return receipt
        need(not Path('/opt/kinu/postgres').exists() and
             not Path('/opt/kinu/runtime/database-mode/binding.json').exists(),
             'database-already-prepared-or-live-recovery-required')
        need(set(spec['assetSha256']) == ASSETS and all(sha(h) for h in spec['assetSha256'].values()),
             'asset-manifest-shape')
        assets = {}
        for name in ASSETS:
            value = protected_private(directory / 'assets' / name, 8000000)
            need(hashlib.sha256(value).hexdigest() == spec['assetSha256'][name], 'reviewed-asset-changed')
            assets[name] = value
        need(spec['assetSha256']['age'] == AGE_SHA, 'reviewed-age-binary-required')
        image_raw = protected_private(directory / 'image-candidates.json')
        need(sha(spec['reviewedImageCandidatesSha256']) and
             hashlib.sha256(image_raw).hexdigest() == spec['reviewedImageCandidatesSha256'],
             'reviewed-image-metadata-changed')
        images = json.loads(image_raw)
        need(images['release'] == intent['release'] and set(images['services']) == set(ROLES),
             'image-metadata-scope')
        pg_image = spec['postgresImageId']
        need(isinstance(pg_image, str) and pg_image.startswith('sha256:') and sha(pg_image[7:]),
             'pinned-pg-image-required')
        pg = json.loads(command(['docker', 'image', 'inspect', pg_image]))[0]
        pg_env = dict(e.split('=', 1) for e in pg['Config'].get('Env', []))
        need(pg['Id'] == pg_image and pg['Architecture'] == 'arm64' and pg['Os'] == 'linux'
             and pg_env.get('PG_MAJOR') == '16', 'existing-reviewed-pg16-image-required')
        need(json.loads(command(['docker', 'version', '--format', '{{json .Server.Version}}'])) == '25.0.16',
             'reviewed-docker-version-required')
        old = secret_version(intent['oldAppSecretVersionId'], 'AWSCURRENT')
        new = secret_version(intent['pendingVersionId'], 'AWSPENDING')
        validate_transition(old, new)
        originals, baseline, targets, environments = {}, {}, {}, {}
        for role in ROLES:
            item = images['services'][role]
            need(item['databaseModuleSha256'] == POOL_SHA and sha(item['sourceMapSha256']) and
                 sha(item['markerSha256']) and isinstance(item['imageId'], str) and
                 item['imageId'].startswith('sha256:') and sha(item['imageId'][7:]),
                 'bounded-pool-source-proof-required')
            value = json.loads(command(['docker', 'inspect', 'kinu-tabi-test-' + role + '-1']))[0]
            need(value['State']['Running'] is True and value['State']['Paused'] is False and
                 value['Image'] == item['baseImageId'], 'formal-service-baseline-differs')
            before_image = json.loads(command(['docker', 'image', 'inspect', value['Image']]))[0]
            after_image = json.loads(command(['docker', 'image', 'inspect', item['imageId']]))[0]
            need(after_image['Id'] == item['imageId'] and after_image['Architecture'] == 'arm64' and
                 after_image['Os'] == 'linux' and before_image['Config'] == after_image['Config'],
                 'candidate-image-executable-settings-differ')
            entries = value['Config']['Env']
            env = dict(e.split('=', 1) for e in entries)
            need(len(env) == len(entries) and all(isinstance(v, str) for v in env.values()) and
                 all(env.get(k) == old.get(k) for k in ('DB_HOST', 'POSTGRES_DB', 'POSTGRES_USER',
                                                       'POSTGRES_PASSWORD')) and
                 env.get('PGSSLMODE') == 'verify-full' and not env.get('DATABASE_URL'),
                 'live-database-environment-differs')
            chain = value['Config']['Labels']['com.docker.compose.project.config_files'].split(',')
            need(1 <= len(chain) <= 20 and len(chain) == len(set(chain)) and
                 all(re.fullmatch(r'/opt/kinu/[A-Za-z0-9_./-]+', p) and '..' not in p.split('/') for p in chain),
                 'protected-compose-chain-required')
            hashes = {p: hashlib.sha256(protected_file(p)).hexdigest() for p in chain}
            baseline[role] = {'containerId': value['Id'], 'imageId': value['Image'],
                              'configurationSha256': digest(normalized_configuration(value, role)),
                              'composeFiles': hashes, 'composeOrder': chain,
                              'startedAt': value['State']['StartedAt'], 'restarts': value['RestartCount']}
            environments[role] = service_environment(role, env, new, item['imageId'])
            targets[role] = {'imageId': item['imageId'], 'sourceMapSha256': item['sourceMapSha256'],
                             'markerSha256': item['markerSha256'],
                             'configurationSha256': target_configuration(value, role, environments[role])}
            originals[role] = value
        # New unique staging directory: interrupted preparation is reviewed,
        # never silently regenerated with different passwords or package hashes.
        work = directory / 'package-working'
        work.mkdir(mode=0o700)
        materials = {name: value for name, value in assets.items() if not name.endswith('.template')}
        for name in ('backup.service', 'daily-backup.service'):
            template = assets[name + '.template']
            need(template.count(b'@@APP_SECRET_VERSION_ID@@') == 1, 'backup-version-template-differs')
            materials[name] = template.replace(b'@@APP_SECRET_VERSION_ID@@', intent['pendingVersionId'].encode())
        materials['postgres-image.env'] = ('KINU_POSTGRES_IMAGE=' + pg_image + '\n').encode()
        materials['admin-password'] = secrets.token_urlsafe(48).encode()
        materials['app-password'] = new['POSTGRES_PASSWORD'].encode()
        materials['app-secret.json'] = raw(new)
        materials['connections.yaml'] = overlay_bytes(environments, targets)
        protected = {INSTALL[name]: hashlib.sha256(value).hexdigest() for name, value in materials.items()
                     if name in INSTALL and INSTALL[name] in REQUIRED_FILES}
        need(set(protected) == REQUIRED_FILES, 'binding-protected-file-set-incomplete')
        materials['binding.json'] = raw({'version': 1, 'mode': 'local-unix', 'migrationId': migration_id,
                                        'appPasswordSha256': hashlib.sha256(materials['app-password']).hexdigest(),
                                        'poolDatabaseSourceSha256': POOL_SHA, 'protectedFiles': protected})
        for role in ROLES:
            item = targets[role]
            same = [r for r in ROLES if targets[r]['imageId'] == item['imageId']]
            need(all(targets[r]['sourceMapSha256'] == item['sourceMapSha256'] for r in same),
                 'shared-image-source-map-differs')
            materials[role + '.compatibility.json'] = raw({'version': 1, 'imageId': item['imageId'],
                'roles': same, 'sourceMapSha256': item['sourceMapSha256'], 'databaseSourceSha256': POOL_SHA})
        need(set(materials) == PACKAGE_FILES, 'cohost-package-contract-differs')
        for name, value in materials.items():
            save(work / name, value)
        for role in ROLES:
            argv = ['docker', 'compose', '--project-name', 'kinu-tabi-test']
            for path in baseline[role]['composeOrder']:
                argv += ['--file', path]
            rendered = json.loads(command([*argv, '--file', str(work / 'connections.yaml'),
                                           'config', '--format', 'json']))['services'][role]
            escaped = {k: v.replace('$', '$$') for k, v in environments[role].items()}
            need(rendered['image'] == targets[role]['imageId'] and rendered.get('environment') == escaped,
                 'effective-complete-environment-differs')
            sockets = [m for m in rendered.get('volumes', []) if m.get('target') == '/run/kinu-postgres']
            need(len(sockets) == 1 and sockets[0].get('source') == '/opt/kinu/postgres/run' and
                 sockets[0].get('type') == 'bind' and sockets[0].get('read_only') is True,
                 'effective-socket-mount-differs')
        # Final same-lock read-only guard before sealing. No service is changed.
        authority(intent, fresh_authority)
        for role, before in baseline.items():
            value = json.loads(command(['docker', 'inspect', before['containerId']]))[0]
            need(value['Id'] == before['containerId'] and value['State']['Running'] is True and
                 value['State']['StartedAt'] == before['startedAt'] and value['RestartCount'] == before['restarts'] and
                 digest(normalized_configuration(value, role)) == before['configurationSha256'],
                 'service-drift-during-preparation')
            for path, expected in before['composeFiles'].items():
                need(hashlib.sha256(protected_file(path)).hexdigest() == expected, 'compose-drift-during-preparation')
        need(secret_version(intent['oldAppSecretVersionId'], 'AWSCURRENT') == old and
             secret_version(intent['pendingVersionId'], 'AWSPENDING') == new, 'secret-drift-during-preparation')
        manifest_raw = raw({'version': 1, 'postgresImageId': pg_image,
                            'appSecretVersionId': intent['oldAppSecretVersionId'],
                            'files': {k: hashlib.sha256(v).hexdigest() for k, v in materials.items()}})
        package_sha = hashlib.sha256(manifest_raw).hexdigest()
        save(work / 'manifest.json', manifest_raw)
        destination = root_directory(ROOT / 'cohost-input') / package_sha
        need(not destination.exists(), 'immutable-package-already-exists-without-receipt')
        os.rename(work, destination)
        receipt = {'version': 1, 'requestSha256': digest(spec), 'migrationId': migration_id,
                   'baseline': baseline, 'package': {'sha256': package_sha},
                   'target': {'mode': 'local-unix', 'bindingSha256': hashlib.sha256(materials['binding.json']).hexdigest(),
                              'poolSourceSha256': POOL_SHA,
                              'overlaySha256': hashlib.sha256(materials['connections.yaml']).hexdigest(),
                              'appSecretVersionId': intent['pendingVersionId'], 'services': targets},
                   'liveServicesChanged': False, 'postgresStarted': False, 'secretPromoted': False,
                   'targetConfigurationActuallyObserved': False}
        save(receipt_path, raw(receipt))
        for path in (destination, destination.parent, directory):
            sync_fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(sync_fd)
            finally:
                os.close(sync_fd)
        return receipt
    finally:
        os.close(fd)
