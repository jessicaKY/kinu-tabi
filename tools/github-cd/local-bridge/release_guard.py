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


def verify_release_ci(candidate, run_id):
    if not re.fullmatch(r'[1-9][0-9]{0,19}', str(run_id)):
        raise GuardError('Provide the Independent CI run ID for the release candidate')
    repo = 'jessicaKY/kinu-tabi'
    path = f'repos/{repo}/actions/runs/{run_id}'
    def read(endpoint):
        return json.loads(subprocess.check_output(['gh', 'api', '--hostname', 'github.com', endpoint],
                                                  text=True, timeout=30))
    run = read(path)
    if not (str(run['id']) == str(run_id) and run['repository']['full_name'] == repo
            and run['head_repository'] and run['head_repository']['full_name'] == repo
            and run['path'] == '.github/workflows/ci.yml' and run['head_sha'] == candidate
            and run['event'] == 'push' and run['head_branch'] == 'ci/independent-services-20261030'
            and run['status'] == 'completed' and run['conclusion'] == 'success'):
        raise GuardError('Independent CI did not pass for this repository, branch and exact candidate')
    attempt = int(run['run_attempt'])
    jobs = read(f'{path}/attempts/{attempt}/jobs?per_page=100')
    core = {'changes', 'ci-policy', 'ci-gate'}
    services = {'frontend-ci', 'backend-ci', 'mcp-ci'}
    items = jobs['jobs']
    if jobs['total_count'] != 6 or len(items) != 6 or {j['name'] for j in items} != core | services:
        raise GuardError('Incomplete Independent CI jobs')
    for job in items:
        allowed = ('success', 'skipped') if job['name'] in services else ('success',)
        if (job['head_sha'] != candidate or job['run_id'] != run['id'] or job['status'] != 'completed'
                or job['conclusion'] not in allowed):
            raise GuardError('Independent CI job does not satisfy the release gate')
    return {'runId': run['id'], 'attempt': attempt, 'sourceCommit': candidate, 'checkedAtUTC': now()}


class ReleaseGuard:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.lock = self.directory / 'active'
        self.published = self.directory / 'published.json'

    def state(self):
        if (ROOT / '.kinu-release/github-authority.json').exists():
            import importlib.util
            spec = importlib.util.spec_from_file_location('kinu_cloud_refresh', ROOT / 'ops/cd-github/refresh_local.py')
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module.refresh(ROOT / '.kinu-release', atomic_json)
        return json.loads(self.published.read_text())

    def require_local_authority(self):
        if (ROOT / '.kinu-release/github-authority.json').exists():
            raise GuardError('已改用GitHub發布；本機發布入口停用。請使用Actions，不要另建發布鎖。')

    def validate_candidate(self, candidate, branch=None):
        state = self.state()
        if not re.fullmatch('[0-9a-f]{40}', candidate):
            raise GuardError('Use the full candidate commit SHA')
        repository = state['repository']
        def git(*args):
            return subprocess.check_output(['git', *args], cwd=repository, text=True).strip()
        if git('rev-parse', 'HEAD') != candidate or git('branch','--show-current') != (branch or state['branch']):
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

    def acquire(self, owner, candidate, recovery=False, to_main=False):
        self.require_local_authority()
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
            state = self.state()
            if to_main and state['branch'] != 'deploy/react-20261023':
                raise GuardError('Only migrate the legacy production branch to main')
            branch = 'main' if to_main else state['branch']
            self.validate_candidate(candidate, branch)
            value = {'owner': owner, 'candidate': candidate, 'acquiredAtUTC': now(),
                     'previousCommit': state['sourceCommit'], 'branch': branch, 'publicationStarted': False}
            atomic_json(self.lock / 'owner.json', value)
            return value
        except Exception:
            self.lock.rmdir()
            raise

    def mark_started(self, owner, ci_run=None):
        self.require_local_authority()
        value = self.owned(owner)
        self.validate_candidate(value['candidate'], value.get('branch'))
        if value['candidate'] != value['previousCommit'] or ci_run is not None:
            value['ciEvidence'] = verify_release_ci(value['candidate'], ci_run)
        value['publicationStarted'] = True
        atomic_json(self.lock / 'owner.json', value)
        return value

    def drop_lock(self):
        (self.lock / 'owner.json').unlink()
        self.lock.rmdir()

    def release(self, owner):
        self.require_local_authority()
        value = self.owned(owner)
        if value.get('publicationStarted'):
            atomic_json(self.published, {**self.state(), 'recoveryRequired': True,
                'incompleteCandidate': value['candidate'], 'incompleteOwner': owner})
        self.drop_lock()
        return {'released': True, 'recoveryRequired': value.get('publicationStarted',False)}

    def complete(self, owner, report_path, manifest_path):
        self.require_local_authority()
        lock = self.owned(owner)
        self.validate_candidate(lock['candidate'], lock.get('branch'))
        report = json.loads(Path(report_path).read_text())
        manifest = json.loads(Path(manifest_path).read_text())
        state = self.state()
        if lock['candidate'] != lock['previousCommit']:
            if not lock.get('publicationStarted') or lock.get('ciEvidence', {}).get('sourceCommit') != lock['candidate']:
                raise GuardError('Candidate requires CI verification at mark-started before completion')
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
        updated = {**state, 'branch': lock.get('branch', state['branch']), 'sourceCommit': lock['candidate'], 'previousCommit': state['sourceCommit'],
                   'deployment': manifest.get('deployment'), 'previousDeployment': state.get('deployment'), 'manifest': str(Path(manifest_path).resolve()),
                   'acceptanceReport': str(Path(report_path).resolve()), 'completedAtUTC': now(),
                   'publicationOwner': owner, 'recoveryRequired': False}
        if 'ciEvidence' in lock:
            updated['ciEvidence'] = lock['ciEvidence']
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
            sub.add_argument('--to-main', action='store_true', help='Migrate the legacy production branch to main on successful acceptance')
            sub.add_argument('--recovery',action='store_true',help='Only after inspecting an incomplete live release')
        if name == 'mark-started':
            sub.add_argument('--ci-run', help='Successful GitHub Independent CI run for a new candidate')
        if name == 'complete':
            sub.add_argument('--report', type=Path, required=True)
            sub.add_argument('--manifest', type=Path, required=True)
    options = parser.parse_args()
    guard = ReleaseGuard(options.state_directory)
    try:
        if options.command == 'status':
            published = guard.state()
            value = {'published': published, 'publicationLocked': published.get('cloudPublicationLocked', guard.lock.exists())}
        elif options.command == 'acquire':
            value = guard.acquire(options.owner, options.candidate, options.recovery, options.to_main)
        elif options.command == 'mark-started':
            value = guard.mark_started(options.owner, options.ci_run)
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
