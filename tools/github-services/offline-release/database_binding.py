"""Candidate: enforce the published local database binding before image updates.

No commands, writes, secrets returned, or activation. Inputs are read through the
existing root-protected reader. A same-workflow reviewed installer must supply
the binding and immutable exact-image compatibility receipts first. Missing
receipts fail closed; this module does not manufacture compatibility evidence.
"""
import hashlib
import json
from pathlib import PurePosixPath
from common import need, sha

ROLES = ('api', 'hold-expiry', 'payment-reconcile', 'lifecycle-worker', 'try-on-worker')
PATH = '/opt/kinu/runtime/database-mode/binding.json'
RECEIPTS = '/opt/kinu/cd/database-compatibility/'
SOCKET_SOURCE = '/opt/kinu/postgres/run'
SOCKET_TARGET = '/run/kinu-postgres'
REQUIRED_FILES = frozenset((
    '/opt/kinu/postgres/compose.yaml',
    '/opt/kinu/postgres/.env',
    '/opt/kinu/postgres/config/pg_hba.conf',
    '/opt/kinu/postgres/config/10-app-role.sh',
    '/opt/kinu/runtime/database-mode/connections.yaml',
    '/opt/kinu/ops/backup-local-postgres.py',
    '/etc/systemd/system/kinu-local-postgres.service',
    '/etc/systemd/system/kinu-local-db-backup.service',
    '/etc/systemd/system/kinu-local-db-backup.timer',
    '/etc/systemd/system/kinu-test-backup.service',
    '/opt/kinu/bin/age',
))


def environment(entries):
    need(isinstance(entries, list) and all(isinstance(x, str) and '=' in x for x in entries),
         'Database environment shape changed')
    value = dict(x.split('=', 1) for x in entries)
    need(len(value) == len(entries), 'Duplicate database environment keys')
    return value


class DatabaseBinding:
    def __init__(self, published, read):
        self.read = read
        self.pin = published.get('databaseBindingSha256')
        self.contract = None
        if self.pin is None:
            try:
                read(PATH)
            except FileNotFoundError:
                return
            raise ValueError('Database binding exists without published authority')
        need(sha(self.pin), 'Invalid published database binding')
        self.verify_files()

    def verify_files(self):
        if self.pin is None:
            return
        raw = self.read(PATH)
        need(hashlib.sha256(raw).hexdigest() == self.pin, 'Published database binding changed')
        value = json.loads(raw)
        need(set(value) == {'version', 'mode', 'migrationId', 'appPasswordSha256',
                            'poolDatabaseSourceSha256', 'protectedFiles'} and
             value['version'] == 1 and value['mode'] == 'local-unix' and
             all(sha(value[k]) for k in ('migrationId', 'appPasswordSha256',
                                         'poolDatabaseSourceSha256')),
             'Invalid local database binding contract')
        files = value['protectedFiles']
        need(isinstance(files, dict) and set(files) == REQUIRED_FILES and
             all(sha(h) for h in files.values()), 'Database backup/configuration contract incomplete')
        for path, expected in files.items():
            need(hashlib.sha256(self.read(path,8000000 if path=='/opt/kinu/bin/age' else 256000)).hexdigest() == expected,
                 'Protected database backup/configuration file changed')
        self.contract = value

    def compatible_image(self, role, image, source_map=None):
        if self.contract is None:
            return
        need(role in ROLES and isinstance(image, str) and image.startswith('sha256:') and sha(image[7:]),
             'Invalid database-compatible image identity')
        proof = json.loads(self.read(RECEIPTS + image[7:] + '.json'))
        need(set(proof) == {'version', 'imageId', 'roles', 'sourceMapSha256',
                           'databaseSourceSha256'} and
             proof['version'] == 1 and proof['imageId'] == image and
             isinstance(proof['roles'], list) and len(proof['roles']) == len(set(proof['roles'])) and
             role in proof['roles'] and set(proof['roles']) <= set(ROLES) and
             sha(proof['sourceMapSha256']) and
             proof['databaseSourceSha256'] == self.contract['poolDatabaseSourceSha256'] and
             (source_map is None or proof['sourceMapSha256'] == source_map),
             'Image lacks reviewed bounded-pool compatibility')

    def service(self, role, env, mounts, image, source_map=None):
        need(role in ROLES and isinstance(env, dict), 'Unknown database-bound service')
        if self.contract is None:
            need(env.get('KINUTABI_DATABASE_MODE') != 'local-unix' and
                 env.get('DB_HOST') != SOCKET_TARGET and
                 not any(m.get('target') == SOCKET_TARGET for m in mounts),
                 'Local database configuration lacks published binding')
            return
        self.verify_files()
        expected = {
            'KINUTABI_DATABASE_MODE': 'local-unix', 'DB_HOST': SOCKET_TARGET, 'DB_PORT': '5432',
            'POSTGRES_DB': 'kinu_test', 'POSTGRES_USER': 'kinuapp', 'DATABASE_URL': '',
            'PGSSLMODE': 'disable', 'PGSSLROOTCERT': '', 'PGAPPNAME': 'kinu-' + role,
            'DB_POOL_SIZE': '6' if role == 'api' else '2',
            'DB_MAX_OVERFLOW': '2' if role == 'api' else '0', 'DB_POOL_TIMEOUT': '10',
        }
        need(all(env.get(k) == v for k, v in expected.items()), 'Effective database configuration differs')
        password = env.get('POSTGRES_PASSWORD', '')
        need(isinstance(password, str) and len(password) >= 32 and
             not any(c in password for c in ('\n', '\r', '\x00')) and
             hashlib.sha256(password.encode()).hexdigest() == self.contract['appPasswordSha256'],
             'Effective database credential differs')
        # Prevent libpq defaults or a secondary service file from redirecting a
        # legacy/alternative code path. Only the explicit socket binding is used.
        need(not any(env.get(k) for k in ('PGHOST', 'PGHOSTADDR', 'PGPORT', 'PGDATABASE', 'PGUSER',
                                         'PGPASSWORD', 'PGSERVICE', 'PGSERVICEFILE', 'PGPASSFILE')),
             'Conflicting libpq database configuration')
        sockets = [m for m in mounts if m.get('target') == SOCKET_TARGET]
        need(len(sockets) == 1 and sockets[0].get('source') == SOCKET_SOURCE and
             sockets[0].get('type') == 'bind' and sockets[0].get('read_only') is True,
             'Effective database socket mount differs')
        for mount in mounts:
            source = PurePosixPath(mount.get('source', ''))
            for private in (PurePosixPath('/opt/kinu/postgres/data'), PurePosixPath('/opt/kinu/postgres/secrets')):
                need(not (source == private or source in private.parents or private in source.parents),
                     'Application can access private PostgreSQL files')
        self.compatible_image(role, image, source_map)

    def inspect(self, role, raw, source_map=None):
        mounts = [{'source': m.get('Source'), 'target': m.get('Destination'), 'type': m.get('Type'),
                   'read_only': m.get('RW') is False} for m in raw.get('Mounts', [])]
        self.service(role, environment(raw['Config']['Env']), mounts, raw['Image'], source_map)

    def rendered(self, role, raw, source_map=None):
        entries = raw.get('environment', {})
        need(isinstance(entries, dict) and all(isinstance(v, str) for v in entries.values()),
             'Rendered database environment shape changed')
        # compose config serializes literal dollars escaped for reuse. Existing
        # host adapters also check equality against the complete escaped env.
        env = {key: value.replace('$$', '$') for key, value in entries.items()}
        self.service(role, env, raw.get('volumes', []), raw['image'], source_map)
