#!/usr/bin/env python3
"""Portable KINU backend. Explicit private state; never operates existing AWS deployment."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / 'server'
ROLES = ('api', 'hold-expiry', 'payment-reconcile', 'lifecycle-worker', 'try-on-worker')


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def run(args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def read_env(path):
    result = {}
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        key, sep, value = line.partition('=')
        if not sep or not re.fullmatch('[A-Z][A-Z0-9_]*', key):
            raise ValueError('Use KEY=value lines in private app.env')
        result[key] = value
    return result


def verify_sources():
    manifest = json.loads((SERVER / 'source-manifest.json').read_text())
    for role in ROLES:
        for name, sha in manifest['services'][role]['files'].items():
            p = Path(name)
            if not re.fullmatch('[0-9a-f]{64}', sha):
                raise ValueError('Invalid source digest')
            if p.is_absolute() or '..' in p.parts:
                raise ValueError('Invalid source path')
            if digest(SERVER / 'source-blobs' / (sha + '.txt')) != sha:
                raise ValueError('Source hash mismatch: ' + role + '/' + name)
    return manifest


class Server:
    def __init__(self, state):
        self.state = Path(state).resolve()
        if any(c in str(self.state) for c in ('\n', '$', ':')):
            raise ValueError('State path cannot contain newline, dollar sign, or colon')
        self.project = 'kinu-portable-' + hashlib.sha256(str(self.state).encode()).hexdigest()[:10]
        inputs = [SERVER / 'source-manifest.json', SERVER / 'Dockerfile'] + sorted((ROOT / 'backend/data/seeds').glob('*.json')) + sorted((ROOT / 'backend/data/catalog').glob('*.json'))
        self.image = 'kinu-portable:' + hashlib.sha256(''.join(digest(p) for p in inputs).encode()).hexdigest()[:16]
        self.env = {**os.environ, 'KINUTABI_STATE': str(self.state), 'KINUTABI_IMAGE': self.image}
        # Never inherit a different stack or compose override from the caller.
        for key in ('COMPOSE_FILE', 'COMPOSE_PROJECT_NAME', 'COMPOSE_PROFILES'):
            self.env.pop(key, None)

    def compose(self, *args, **kwargs):
        return run(['docker', 'compose', '-p', self.project, '-f', str(SERVER / 'compose.yaml'), *args],
                   env=self.env, **kwargs)

    def init(self):
        self.state.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.state.chmod(0o700)
        for folder in ('media', 'retention', 'assets', 'edit-assets', 'credentials', 'backups'):
            (self.state / folder).mkdir(exist_ok=True, mode=0o700)
        path = self.state / 'app.env'
        if not path.exists():
            text = (SERVER / 'app.env.example').read_text()
            for _ in range(text.count('GENERATE_LOCALLY')):
                text = text.replace('GENERATE_LOCALLY', secrets.token_hex(32), 1)
            with path.open('x') as f:
                f.write(text)
            path.chmod(0o600)
        print('Private state ready:', self.state)

    def check(self):
        verify_sources()
        env = read_env(self.state / 'app.env')
        if (self.state / 'app.env').stat().st_mode & 0o077:
            raise ValueError('app.env must have mode 600')
        for key in ('POSTGRES_DB', 'POSTGRES_USER', 'POSTGRES_PASSWORD', 'VOUCHER_SIGNING_SECRET', 'TRY_ON_MEDIA_SECRET'):
            if not env.get(key) or 'GENERATE_' in env[key]:
                raise ValueError('Missing private configuration: ' + key)
        if env.get('DB_HOST') != 'db' or env.get('DATABASE_URL'):
            raise ValueError('This portable stack only manages its own local db; use the documented RDS migration path separately')
        run(['docker', 'info'], stdout=subprocess.DEVNULL)
        self.compose('config', '--quiet')
        return env

    def build(self, all_roles=False):
        manifest = verify_sources()
        for role in (ROLES if all_roles else ('api',)):
            image = self.image + '-' + role
            existing = subprocess.run(['docker', 'image', 'inspect', image], capture_output=True)
            if existing.returncode == 0:
                print('Reusing', image)
                continue
            with tempfile.TemporaryDirectory(prefix='kinu-source-') as tmp:
                target = Path(tmp)
                for name, sha in manifest['services'][role]['files'].items():
                    p = target / name
                    p.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(SERVER / 'source-blobs' / (sha + '.txt'), p)
                deps = manifest['services'][role]['dependencies']
                (target / 'requirements.lock').write_text(''.join(x['name'] + '==' + x['version'] + '\n' for x in deps if x['name'].lower() not in ('pip', 'setuptools', 'wheel')))
                shutil.copyfile(SERVER / 'Dockerfile', target / 'Dockerfile')
                shutil.copytree(ROOT / 'backend/data/seeds', target / 'data/seeds')
                shutil.copytree(ROOT / 'backend/data/catalog', target / 'data/catalog')
                run(['docker', 'build', '-t', image, str(target)])

    def db(self):
        self.compose('up', '-d', '--wait', '--wait-timeout', '120', 'db')

    def sql(self, query):
        env = read_env(self.state / 'app.env')
        return self.compose('exec', '-T', 'db', 'psql', '-U', env['POSTGRES_USER'], '-d', env['POSTGRES_DB'], '-Atc', query,
                            capture_output=True, text=True).stdout.strip()

    def empty(self):
        count = self.sql("SELECT count(*) FROM information_schema.tables WHERE table_schema NOT IN ('pg_catalog','information_schema')")
        if count != '0':
            raise ValueError('Target database is not empty; restore/bootstrap refused. Choose a NEW --state-dir.')

    def isolated(self):
        env = self.check()
        if any(env.get(k, '').lower() == 'true' for k in ('TAPPAY_ENABLED', 'TRY_ON_ENABLED', 'MCP_ENABLED', 'TAPPAY_PRODUCTION_READY')) or env.get('SMTP_HOST'):
            raise ValueError('Bootstrap/restore requires disabled payment, AI, MCP and SMTP')
        return env

    def bootstrap(self):
        self.init()
        self.isolated()
        self.build()
        self.db()
        if not (self.state / 'initialized.json').exists():
            self.empty()
            self.compose('run', '--rm', '--no-deps', 'migrate')
            self.compose('run', '--rm', '--no-deps', 'migrate', 'python', '-m', 'app.seed_database')
            self.compose('run', '--rm', '--no-deps', 'migrate', 'python', '-m', 'app.import_outfit_catalog', '--manifest', '/app/data/catalog/outfit-preview-manifest.json', '--inventory', '/app/data/catalog/outfit-inventory-2026-10-22.json', '--actor', 'portable-bootstrap')
            self.compose('run', '--rm', '--no-deps', '-v', str(ROOT / 'react/public') + ':/seed-public:ro', 'migrate', 'python', '-m', 'app.import_belt_previews', '--manifest', '/app/data/catalog/female-belt-combinations-v1.json', '--inventory', '/app/data/catalog/female-belt-inventory-v1.json', '--public-root', '/seed-public', '--actor', 'portable-bootstrap')
            self.record('fresh')
        self.up()

    def record(self, kind):
        (self.state / 'initialized.json').write_text(json.dumps({'kind': kind, 'atUTC': datetime.now(timezone.utc).isoformat(), 'sourceManifestSha256': digest(SERVER / 'source-manifest.json')}))

    def up(self):
        self.check()
        if not (self.state / 'initialized.json').exists():
            raise ValueError('Run bootstrap or restore first')
        self.build()
        self.compose('up', '-d', '--wait', '--wait-timeout', '120', 'api', 'gateway')
        self.health()

    def health(self):
        self.compose('exec', '-T', 'api', 'python', '-c', "import json,urllib.request; x=json.load(urllib.request.urlopen('http://127.0.0.1:8000/api/health',timeout=10)); assert x['data']['schemaVersion']=='0019_image_edits',x; print(json.dumps(x))")

    def backup(self):
        self.check()
        # Stop only this private stack's writers; never the existing production stack.
        active = self.compose('ps', '--services', '--status', 'running', capture_output=True, text=True).stdout.split()
        writers = [s for s in active if s in ROLES or s == 'gateway']
        name = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        dest = self.state / 'backups' / name
        dest.mkdir(mode=0o700)
        env = read_env(self.state / 'app.env')
        try:
            if writers:
                self.compose('stop', *writers)
            with (dest / 'database.dump').open('wb') as f:
                self.compose('exec', '-T', 'db', 'pg_dump', '-U', env['POSTGRES_USER'], '-d', env['POSTGRES_DB'], '-Fc', '--no-owner', '--no-acl', stdout=f)
            with tarfile.open(dest / 'files.tar.gz', 'w:gz') as archive:
                for folder in ('media/media', 'retention'):
                    for p in sorted((self.state / folder).glob('*')):
                        if p.is_symlink():
                            raise ValueError('Symlink in runtime data; backup stopped')
                        if p.is_file():
                            if folder == 'media/media' and not re.fullmatch(r'[0-9a-f]{32}\.(upload|photo|result)', p.name):
                                raise ValueError('Unexpected media filename; not archiving private credentials or arbitrary files')
                            if folder == 'retention' and p.name not in ('deletions.ndjson', 'media-deletions.ndjson'):
                                continue
                            archive.add(p, arcname=str(p.relative_to(self.state)), recursive=False)
            manifest = {'atUTC': datetime.now(timezone.utc).isoformat(), 'sourceManifestSha256': digest(SERVER / 'source-manifest.json'),
                        'latestDeletionJournalsRequired': True, 'files': {p.name: digest(p) for p in dest.iterdir()}}
            (dest / 'manifest.json').write_text(json.dumps(manifest, indent=2))
            print('Private backup:', dest, '(copy encrypted to an independent location; secrets/assets separate)')
        finally:
            if writers:
                self.compose('start', *writers)

    def restore(self, backup, journals):
        self.init()
        self.isolated()
        if (self.state / 'initialized.json').exists():
            raise ValueError('Restore requires NEW private state')
        for folder in ('media', 'retention'):
            if any((self.state / folder).iterdir()):
                raise ValueError('Restore target runtime is not empty')
        backup, journals = Path(backup).resolve(), Path(journals).resolve()
        m = json.loads((backup / 'manifest.json').read_text())
        if m['sourceManifestSha256'] != digest(SERVER / 'source-manifest.json'):
            raise ValueError('Backup/source mismatch: checkout the matching source revision before restore')
        if set(m['files']) != {'database.dump', 'files.tar.gz'}:
            raise ValueError('Unexpected backup files')
        for name, sha in m['files'].items():
            if digest(backup / name) != sha:
                raise ValueError('Backup checksum mismatch')
        if not journals.is_dir():
            raise ValueError('Latest deletion-journal directory is required')
        with tarfile.open(backup / 'files.tar.gz') as archive:
            members = archive.getmembers()
            for member in members:
                p = Path(member.name)
                if not member.isfile() or p.is_absolute() or '..' in p.parts or not p.parts or p.parts[0] not in ('media', 'retention'):
                    raise ValueError('Unsafe restore archive')
        self.build()
        self.db()
        self.empty()
        env = read_env(self.state / 'app.env')
        with (backup / 'database.dump').open('rb') as f:
            self.compose('exec', '-T', 'db', 'pg_restore', '-U', env['POSTGRES_USER'], '-d', env['POSTGRES_DB'], '--exit-on-error', '--no-owner', '--no-acl', stdin=f)
        with tarfile.open(backup / 'files.tar.gz') as archive:
            for member in archive.getmembers():
                p = self.state / member.name
                p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with archive.extractfile(member) as source, p.open('xb') as target:
                    shutil.copyfileobj(source, target)
        # Preserve both snapshot and newer tombstones, never resurrect deleted people/photos.
        for name in ('deletions.ndjson', 'media-deletions.ndjson'):
            p = journals / name
            if p.exists():
                with (self.state / 'retention' / name).open('ab') as target:
                    target.write(b'\n' + p.read_bytes())
        self.compose('run', '--rm', '--no-deps', 'migrate', 'python', '-c', 'from app.database import get_engine; from app.retention import apply_deletions; print(apply_deletions(get_engine()))')
        self.record('restored-isolated')
        print('Restored with deletion replay. Services remain stopped. Review credentials and run up when ready.')


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', default=str(SERVER / '.runtime'))
    parser.add_argument('command', choices=['init', 'verify', 'check', 'build', 'bootstrap', 'up', 'health', 'stop', 'backup', 'restore'])
    parser.add_argument('--all-roles', action='store_true')
    parser.add_argument('--backup')
    parser.add_argument('--journals')
    a = parser.parse_args()
    if a.command == 'verify':
        verify_sources(); print('Source hashes verified'); return
    s = Server(a.state_dir)
    s.state.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = (s.state / '.operation.lock').open('a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise ValueError('Another operation is running for this private state') from None
    if a.command == 'build': s.build(a.all_roles)
    elif a.command == 'stop': s.compose('stop')
    elif a.command == 'restore':
        if not a.backup or not a.journals: parser.error('restore needs --backup and --journals')
        s.restore(a.backup, a.journals)
    else: getattr(s, a.command)()


if __name__ == '__main__':
    try:
        main()
    except (ValueError, FileNotFoundError, subprocess.CalledProcessError) as error:
        # Don't print command environment or database exception parameters.
        print('Stopped:', str(error) if not isinstance(error, subprocess.CalledProcessError) else 'command failed; no successful completion recorded', file=sys.stderr)
        sys.exit(1)
