"""Prepare and activate the one GitHub authority, preserving the old lock.

Remote cd/state is created separately from the reviewed source, with this file
and an initially disabled frontend.json. Activation never deploys the website.
"""
import argparse
import base64
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from core import need, canonical, atomic
from cloud import validate_quota
from refresh_local import FIXED

ROOT = Path(__file__).resolve().parents[2]
OWNER = '01a1caae-4350-7220-99a8-469ec90e5021'
ENDPOINT = 'repos/jessicaKY/kinu-tabi/contents/release-state/frontend.json'


def api(endpoint, body=None):
    args = ['gh', 'api', '--hostname', 'github.com', '--method', 'GET' if body is None else 'PUT', endpoint]
    if body is not None: args += ['--input', '-']
    process = subprocess.run(args, input=canonical(body) if body is not None else None,
                             capture_output=True, timeout=30)
    need(process.returncode == 0, 'GitHub 操作未確認；保留鎖，先查狀態，不重送')
    return json.loads(process.stdout)


def make_state(root, candidate, quota):
    root = Path(root)
    published = json.loads((root / '.kinu-release/published.json').read_text())
    lock = json.loads((root / '.kinu-release/active/owner.json').read_text())
    need(lock['owner'] == OWNER and lock['candidate'] == candidate and lock['publicationStarted'] is True,
         '原發布鎖尚未確認')
    need(not published.get('recoveryRequired') and lock['previousCommit'] == published['sourceCommit'], '前版狀態已變')
    proof = Path(published['acceptanceReport'])
    report = json.loads(proof.read_text())
    need(report['passed'] is True and report['sourceCommit'] == published['sourceCommit'] and
         any(e['origin'] == 'http://127.0.0.1:5173' and e['looksRouteMatched'] is True for e in report['entries']),
         '本機入口既有證據不完整')
    validate_quota(quota, int(time.time()))
    return dict(version=1, enabled=False, authority='github', macPublisherEnabled=False,
                initialValidationSource=candidate, active=None, history=[], published=published,
                quota=quota, legacyLock=lock, migrationStatus='prepared-not-enabled',
                localRedirectEvidence=dict(verified=True, mode='307-to-canonical-preserve-uri',
                    report=published['acceptanceReport'], reportSha256=hashlib.sha256(proof.read_bytes()).hexdigest()))


def activate(root, state):
    root = Path(root)
    lock = json.loads((root / '.kinu-release/active/owner.json').read_text())
    need(lock == state['legacyLock'] and lock['owner'] == OWNER, '原發布鎖已變')
    published = json.loads((root / '.kinu-release/published.json').read_text())
    need(published == state['published'] and state['enabled'] is False and state['active'] is None, '轉換前狀態不符')
    remote = api(ENDPOINT + '?ref=cd%2Fstate')
    need(remote.get('type') == 'file' and remote.get('path') == FIXED['path'], '遠端狀態路徑不符')
    need(json.loads(base64.b64decode(remote['content'])) == state, '遠端準備內容不符')
    ref = api('repos/jessicaKY/kinu-tabi/git/ref/heads/main')
    need(ref['object']['sha'] == state['initialValidationSource'], 'main版本不符')
    flag = root / '.kinu-release/github-authority.json'
    need(not flag.exists(), '已開始轉換，請先查狀態，不重跑')
    # Fail closed: disable local writes FIRST. Keep the old lock in place as
    # evidence. If the remote write fails, neither normal publisher can proceed.
    atomic(flag, dict(FIXED, version=1))
    enabled = copy.deepcopy(state)
    enabled.update(enabled=True, migrationStatus='github-authority-local-writes-disabled', activatedAt=int(time.time()))
    api(ENDPOINT, {'branch': 'cd/state', 'sha': remote['sha'], 'message': 'Activate sole GitHub publication authority',
                  'content': base64.b64encode(canonical(enabled)).decode()})
    verified = api(ENDPOINT + '?ref=cd%2Fstate')
    need(json.loads(base64.b64decode(verified['content'])) == enabled, '遠端啟用結果未確認')
    # The workflow enable variable is deliberately a separate last operation.
    return {'activated': True, 'workflowEnabled': False, 'legacyLockPreserved': True, 'revision': verified['sha']}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['prepare', 'activate'])
    p.add_argument('--candidate')
    p.add_argument('--quota')
    p.add_argument('--state', required=True)
    a = p.parse_args()
    target = Path(a.state)
    if a.action == 'prepare':
        need(not target.exists(), '不覆蓋既有轉換證據')
        state = make_state(ROOT, a.candidate, json.loads(Path(a.quota).read_text()))
        atomic(target, state)
        print(json.dumps({'prepared': True, 'enabled': False, 'candidate': a.candidate}))
    else:
        print(json.dumps(activate(ROOT, json.loads(target.read_text()))))


if __name__ == '__main__': main()
