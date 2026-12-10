"""Pure fixed-scope preparation contract. Candidate only; no side effects."""
import hashlib
import json
import re
import time

RELEASE = 'KT-RDS-COHOST-20261211'
REGION = 'ap-east-2'
ACCOUNT = '478815938270'
INSTANCE = 'i-0822339ee16c1a738'
SECRET = 'arn:aws:secretsmanager:ap-east-2:478815938270:secret:AppSecret-kMHWD3UwdE6x-Xb7oQi'
POOL_SHA = '401186c73e587f2b75484462e929d7008155e8ac933ec12ab4574f5923105b30'
ROLES = ('api', 'hold-expiry', 'payment-reconcile', 'lifecycle-worker', 'try-on-worker')
DATABASE = {'DB_HOST': '/run/kinu-postgres', 'DB_PORT': '5432', 'POSTGRES_DB': 'kinu_test',
            'POSTGRES_USER': 'kinuapp', 'DATABASE_URL': '', 'PGSSLMODE': 'disable',
            'PGSSLROOTCERT': '', 'KINUTABI_DATABASE_MODE': 'local-unix',
            'DB_POOL_SIZE': '6', 'DB_MAX_OVERFLOW': '2', 'DB_POOL_TIMEOUT': '10'}
CHANGED_KEYS = frozenset((*DATABASE, 'POSTGRES_PASSWORD'))
LIBPQ_KEYS = ('PGHOST', 'PGHOSTADDR', 'PGPORT', 'PGDATABASE', 'PGUSER', 'PGPASSWORD',
              'PGSERVICE', 'PGSERVICEFILE', 'PGPASSFILE')


def need(ok, code):
    if not ok:
        raise ValueError(code)


def raw(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False) + '\n').encode()


def digest(value):
    return hashlib.sha256(raw(value)).hexdigest()


def sha(value, length=64):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{%d}' % length, value) is not None


def validate_intent(spec):
    need(set(spec) == {'version', 'release', 'instance', 'migrationId', 'pendingVersionId',
                      'oldAppSecretVersionId', 'sourceCommit', 'authoritySha256', 'owner',
                      'createdAt', 'expiresAt'}, 'intent-shape')
    need(spec['version'] == 1 and spec['release'] == RELEASE and spec['instance'] == INSTANCE,
         'intent-scope')
    need(sha(spec['migrationId']) and sha(spec['sourceCommit'], 40) and sha(spec['authoritySha256'])
         and isinstance(spec['owner'], str) and spec['owner'], 'intent-identity')
    need(spec['pendingVersionId'] == hashlib.sha256((RELEASE + ':' + spec['migrationId']).encode()).hexdigest(),
         'pending-version-must-be-fixed-to-intent')
    need(isinstance(spec['oldAppSecretVersionId'], str) and re.fullmatch(r'[A-Za-z0-9-]{32,64}',
         spec['oldAppSecretVersionId']) and spec['pendingVersionId'] != spec['oldAppSecretVersionId'],
         'source-version-shape')
    now = int(time.time())
    need(type(spec['createdAt']) is int and type(spec['expiresAt']) is int and
         spec['createdAt'] <= now < spec['expiresAt'] <= spec['createdAt'] + 3600, 'intent-expired')


def authority(spec, read_authority):
    """read_authority must perform a fresh read of the existing shared authority."""
    validate_intent(spec)
    state = read_authority()
    active = state.get('active') or {}
    need(digest(state) == spec['authoritySha256'] and active.get('owner') == spec['owner'] and
         active.get('sourceCommit') == spec['sourceCommit'] and not state.get('recoveryRequired') and
         not state.get('published', {}).get('recoveryRequired'), 'shared-authority-differs')
    return state


def validate_transition(old, new):
    need(isinstance(old, dict) and isinstance(new, dict) and set(old) <= set(new), 'secret-map-shape')
    need(old.get('DB_HOST', '').startswith('kinu-tabi-test-r2-database-g6xb0l07oytx.') and
         old.get('POSTGRES_DB') == 'kinu_test' and old.get('POSTGRES_USER') == 'kinuapp' and
         not old.get('DATABASE_URL'), 'unexpected-source-database')
    changed = {k for k in old.keys() | new.keys() if old.get(k) != new.get(k)}
    need(changed <= CHANGED_KEYS and all(new.get(k) == v for k, v in DATABASE.items()),
         'unrelated-secret-change')
    password = new.get('POSTGRES_PASSWORD')
    need(isinstance(password, str) and re.fullmatch(r'[A-Za-z0-9_-]{64}', password) and
         password != old.get('POSTGRES_PASSWORD'), 'fresh-app-password-required')
    need(not any(new.get(k) for k in LIBPQ_KEYS), 'conflicting-libpq-secret')


def service_environment(role, original, secret, image):
    need(role in ROLES and isinstance(original, dict), 'role-or-environment-shape')
    need(not any(original.get(k) for k in LIBPQ_KEYS), 'conflicting-live-libpq-settings')
    result = dict(original, **DATABASE, POSTGRES_PASSWORD=secret['POSTGRES_PASSWORD'],
                  PGAPPNAME='kinu-' + role)
    result['DB_POOL_SIZE'] = '6' if role == 'api' else '2'
    result['DB_MAX_OVERFLOW'] = '2' if role == 'api' else '0'
    if role != 'api':
        need(original.get('KINU_CD_FENCE_DIR') == '/run/kinu-cd' and
             original.get('KINU_CD_IMAGE_ID', '').startswith('sha256:'), 'worker-fence-missing')
        result['KINU_CD_IMAGE_ID'] = image
    return result
