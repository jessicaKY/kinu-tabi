"""Save the first four-entry acceptance and correct all publication pointers.

One fast-forward-only Git ref update publishes evidence and state together.
This command never deploys or changes service settings.
"""
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess

from core import need, canonical

ROOT = Path(__file__).resolve().parents[2]
PREFIX = 'repos/jessicaKY/kinu-tabi/'
SOURCE = '868557cd0c63fd659dce318f413293cb6307dbe3'


def api(method, endpoint, body=None):
    args = ['gh', 'api', '--hostname', 'github.com', '--method', method, PREFIX + endpoint]
    if body is not None: args += ['--input', '-']
    p = subprocess.run(args, input=canonical(body) if body is not None else None, capture_output=True, timeout=30)
    need(p.returncode == 0, 'GitHub 證據保存未確認；先查狀態，不覆蓋重送')
    return json.loads(p.stdout)


def main():
    import base64
    ref = api('GET', 'git/ref/heads/cd/state')['object']['sha']
    commit = api('GET', 'git/commits/' + ref)
    content = api('GET', 'contents/release-state/frontend.json?ref=' + ref)
    state = json.loads(base64.b64decode(content['content']))
    need(state['active'] is None and state['published']['sourceCommit'] == SOURCE and
         state['published']['recoveryRequired'] is False, '發布尚未完成或版本已變')
    need(not state.get('initialAcceptance'), '已保存，請查核既有證據，不重寫')
    report_path = ROOT / 'output/cd-github-20261111/four-entry.json'
    manifest_path = ROOT / 'backups/releases/KT-CD-GITHUB-20261112/manifest.json'
    report = json.loads(report_path.read_text())
    need(report['passed'] is True and report['sourceCommit'] == SOURCE and len(report['entries']) == 4 and
         all(e['buildFilesMatched'] == 95 and e['looksRouteMatched'] is True and e['schema'] == '0019_image_edits' for e in report['entries']),
         '四入口驗收未通過')
    evidence = {'manifest': 'release-state/acceptance/20261112/manifest.json',
                'report': 'release-state/acceptance/20261112/four-entry.json'}
    state['initialAcceptance'] = dict(evidence, manifestSha256=hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
                                    reportSha256=hashlib.sha256(report_path.read_bytes()).hexdigest())
    pub = state['published']
    pub.update(manifest=str(manifest_path), acceptanceReport=str(report_path), cloudEvidence=evidence,
               completedAtUTC=datetime.fromtimestamp(pub['completedAt'], timezone.utc).isoformat(),
               publicationOwner='01a1caae-4350-7220-99a8-469ec90e5021',
               publicationExecutor=state['history'][-1]['publishRun'])
    pub['ciEvidence'].update(sourceCommit=SOURCE)
    files = {evidence['manifest']: manifest_path.read_text(), evidence['report']: report_path.read_text(),
             'release-state/frontend.json': canonical(state).decode(),
             'release-state/save_acceptance.py': Path(__file__).read_text()}
    tree = api('POST', 'git/trees', {'base_tree': commit['tree']['sha'], 'tree': [
        {'path': path, 'mode': '100644', 'type': 'blob', 'content': value} for path, value in files.items()]})
    new = api('POST', 'git/commits', {'message': 'cd: archive first four-entry acceptance and publication pointers',
                                    'tree': tree['sha'], 'parents': [ref]})
    # A concurrent state write makes this a divergent commit and is rejected.
    api('PATCH', 'git/refs/heads/cd/state', {'sha': new['sha'], 'force': False})
    result = {'evidenceCommit': new['sha'], 'sourceCommit': SOURCE, 'fourEntriesPassed': True}
    (ROOT / 'output/cd-github-20261111/acceptance-archive.json').write_bytes(canonical(result))
    print(json.dumps(result))


if __name__ == '__main__': main()
