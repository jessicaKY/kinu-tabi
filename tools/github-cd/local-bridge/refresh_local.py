"""Read the GitHub authority before local work; never publish from this script."""
import base64
import json
import hashlib
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

FIXED = {'repository': 'jessicaKY/kinu-tabi', 'branch': 'cd/state', 'path': 'release-state/frontend.json'}


def refresh(directory, writer):
    directory = Path(directory)
    flag = directory / 'github-authority.json'
    if not flag.exists():
        return None
    config = json.loads(flag.read_text())
    if config != dict(FIXED, version=1):
        raise ValueError('GitHub發布來源設定不符；停止使用本機舊版')
    endpoint = 'repos/' + FIXED['repository'] + '/contents/' + FIXED['path'] + '?ref=cd%2Fstate'
    response = subprocess.run(['gh', 'api', '--hostname', 'github.com', '--method', 'GET', endpoint],
                              capture_output=True, text=True, timeout=30)
    if response.returncode:
        raise ValueError('無法讀取GitHub最新發布紀錄；不要沿用本機舊版發布')
    data = json.loads(response.stdout)
    if data.get('type') != 'file' or data.get('path') != FIXED['path'] or data.get('encoding') != 'base64':
        raise ValueError('GitHub發布紀錄格式不符')
    state = json.loads(base64.b64decode(data['content']))
    if state.get('authority') != 'github' or state.get('enabled') is not True or state.get('macPublisherEnabled') is not False:
        raise ValueError('唯一發布入口尚未確認')
    published = state['published']
    if not re.fullmatch('[0-9a-f]{40}', published.get('sourceCommit', '')) or type(state.get('history')) is not list:
        raise ValueError('GitHub正式版本紀錄不完整')
    # Keep local checkout path local; all online release fields come from GitHub.
    previous = json.loads((directory / 'published.json').read_text())
    published = dict(published, repository=previous['repository'],
                     cloudAuthority=dict(FIXED, revision=data['sha']), cloudPublicationLocked=bool(state.get('active')),
                     localSnapshotAtUTC=datetime.now(timezone.utc).isoformat())
    evidence = published.get('cloudEvidence', {})
    if evidence.get('manifestSha256') and evidence.get('reportSha256'):
        cache = directory.parent / 'output/cd-github-20261111/published-cache' / published['sourceCommit']
        cache.mkdir(parents=True, exist_ok=True)
        for label, field in [('manifest', 'manifest'), ('report', 'acceptanceReport')]:
            remote = evidence[label]
            if not re.fullmatch(r'release-state/records/[0-9a-f]{64}/(?:manifest|report)\.json', remote):
                raise ValueError('雲端驗收路徑不符')
            target = cache / (label + '.json')
            expected = evidence[label + 'Sha256']
            # Cache actual canonical bytes so stale or changed local files cannot be accepted.
            if not target.exists() or hashlib.sha256(target.read_bytes()).hexdigest() != expected:
                response = subprocess.run(['gh', 'api', '--hostname', 'github.com', '--method', 'GET',
                    'repos/' + FIXED['repository'] + '/contents/' + remote + '?ref=cd%2Fstate'],
                    capture_output=True, text=True, timeout=30)
                if response.returncode: raise ValueError('無法取得新版本驗收封存')
                obj = json.loads(response.stdout)
                if obj.get('path') != remote or obj.get('encoding') != 'base64': raise ValueError('封存回應格式不符')
                raw = base64.b64decode(obj['content'])
                if hashlib.sha256(raw).hexdigest() != expected: raise ValueError('驗收封存hash不符')
                json.loads(raw)
                target.write_bytes(raw)
            published[field] = str(target)
    writer(directory / 'published.json', published)
    return published
