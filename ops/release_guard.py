"""Local publication coordination, not a replacement for cloud IAM or CI."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


class GuardError(RuntimeError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix='.'+path.name+'-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w') as output:
            json.dump(value, output, ensure_ascii=False, indent=2)
            output.write('\n')
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


class ReleaseGuard:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.lock = self.directory / 'active'
        self.published = self.directory / 'published.json'

    def state(self):
        return json.loads(self.published.read_text())

    def validate_candidate(self, candidate):
        state = self.state()
        if not re.fullmatch('[0-9a-f]{40}', candidate):
            raise GuardError('Use the full candidate commit SHA')
        repository = state['repository']
        def git(*args):
            return subprocess.check_output(['git', *args], cwd=repository, text=True).strip()
        if git('rev-parse', 'HEAD') != candidate or git('branch','--show-current') != state['branch']:
            raise GuardError('Candidate/branch differs from the integration tree')
        if git('status', '--porcelain'):
            raise GuardError('Integration tree is not clean')
        if subprocess.run(['git','merge-base','--is-ancestor',state['sourceCommit'],candidate],
                          cwd=repository, capture_output=True).returncode:
            raise GuardError('Candidate does not contain the last published version')

    def owned(self, owner):
        try:
            value = json.loads((self.lock / 'owner.json').read_text())
        except (FileNotFoundError, ValueError):
            raise GuardError('No complete active lock; inspect state before recovery') from None
        if value['owner'] != owner:
            raise GuardError('Another conversation owns the publication lock')
        return value

    def acquire(self, owner, candidate, recovery=False):
        if not owner.strip() or len(owner) > 200:
            raise GuardError('A conversation owner is required')
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            self.lock.mkdir(mode=0o700)
        except FileExistsError:
            raise GuardError('Publication is already locked; do not steal or expire it') from None
        try:
            if self.state().get('recoveryRequired') and not recovery:
                raise GuardError('An incomplete release requires explicit recovery after inspecting live state')
            self.validate_candidate(candidate)
            value = {'owner': owner, 'candidate': candidate, 'acquiredAtUTC': now(),
                     'previousCommit': self.state()['sourceCommit'], 'publicationStarted': False}
            atomic_json(self.lock / 'owner.json', value)
            return value
        except Exception:
            self.lock.rmdir()
            raise

    def mark_started(self, owner):
        value = self.owned(owner)
        value['publicationStarted'] = True
        atomic_json(self.lock / 'owner.json', value)
        return value

    def drop_lock(self):
        (self.lock / 'owner.json').unlink()
        self.lock.rmdir()

    def release(self, owner):
        value = self.owned(owner)
        if value.get('publicationStarted'):
            atomic_json(self.published, {**self.state(), 'recoveryRequired': True,
                'incompleteCandidate': value['candidate'], 'incompleteOwner': owner})
        self.drop_lock()
        return {'released': True, 'recoveryRequired': value.get('publicationStarted',False)}

    def complete(self, owner, report_path, manifest_path):
        lock = self.owned(owner)
        self.validate_candidate(lock['candidate'])
        report = json.loads(Path(report_path).read_text())
        manifest = json.loads(Path(manifest_path).read_text())
        state = self.state()
        entries = report.get('entries', [])
        expected = set(state['origins'])
        correct = (report.get('passed') is True and report.get('sourceCommit') == lock['candidate']
                   and manifest.get('sourceCommit') == lock['candidate'] and bool(manifest.get('files'))
                   and len(entries) == len(expected) and {v.get('origin') for v in entries} == expected
                   and all(v.get('buildFilesMatched') == len(manifest['files'])
                           and v.get('looksRouteMatched') is True for v in entries))
        if not correct:
            raise GuardError('Candidate manifest and all four passing entries are required')
        if datetime.fromisoformat(report['checkedAtUTC']) < datetime.fromisoformat(lock['acquiredAtUTC']):
            raise GuardError('Report predates this publication lock')
        updated = {**state, 'sourceCommit': lock['candidate'], 'previousCommit': state['sourceCommit'],
                   'deployment': manifest.get('deployment'), 'manifest': str(Path(manifest_path).resolve()),
                   'acceptanceReport': str(Path(report_path).resolve()), 'completedAtUTC': now(),
                   'publicationOwner': owner, 'recoveryRequired': False}
        updated.pop('incompleteCandidate',None)
        updated.pop('incompleteOwner',None)
        history = self.directory / 'history' / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
        atomic_json(history, state)
        atomic_json(self.published, updated)
        self.drop_lock()
        return {'completed': True, 'sourceCommit': updated['sourceCommit'], 'lockReleased': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-directory', type=Path, default=ROOT/'.kinu-release')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('status')
    for name in ('acquire','mark-started','release','complete'):
        sub = commands.add_parser(name)
        sub.add_argument('--owner', required=True)
        if name == 'acquire':
            sub.add_argument('--candidate', required=True)
            sub.add_argument('--recovery',action='store_true',help='Only after inspecting an incomplete live release')
        if name == 'complete':
            sub.add_argument('--report', type=Path, required=True)
            sub.add_argument('--manifest', type=Path, required=True)
    options = parser.parse_args()
    guard = ReleaseGuard(options.state_directory)
    try:
        if options.command == 'status':
            value = {'published': guard.state(), 'publicationLocked': guard.lock.exists()}
        elif options.command == 'acquire':
            value = guard.acquire(options.owner, options.candidate, options.recovery)
        elif options.command == 'mark-started':
            value = guard.mark_started(options.owner)
        elif options.command == 'release':
            value = guard.release(options.owner)
        else:
            value = guard.complete(options.owner, options.report, options.manifest)
        print(json.dumps(value, ensure_ascii=False, indent=2))
    except (GuardError, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(json.dumps({'passed': False, 'error': str(error)}, ensure_ascii=False))
        raise SystemExit(1)


if __name__ == '__main__':
    main()
