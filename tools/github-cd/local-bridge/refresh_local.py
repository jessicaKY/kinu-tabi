"""Read the GitHub authority before local work; never publish from this script."""
import base64
import json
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
    writer(directory / 'published.json', published)
    return published
