"""AWS identity setup using the existing cd/state CAS authority, never a new lock."""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from archive_current import read_state, write_state, OUT, SOURCE
from apply_identity import APPROVED_SHA, OWNER
from review_identity import need, readback

INTENT = OUT / 'aws-identity-setup-reservation.json'
PROOF = OUT / 'aws-identity-setup-verified.json'

def main():
    p = argparse.ArgumentParser(); p.add_argument('action', choices=['acquire', 'check', 'complete'])
    args = p.parse_args()
    state, revision = read_state()
    need(state.get('authority') == 'github' and state.get('enabled') is True
         and state.get('macPublisherEnabled') is False, '權威模式不符')
    need(state['published']['sourceCommit'] == SOURCE and not state['published']['recoveryRequired'],
         '正式基準或恢復狀態已變')
    if args.action == 'acquire':
        need(state['active'] is None, '共用鎖使用中')
        lock = {'phase': 'service-identity-setup', 'owner': OWNER, 'plan': 'AWS-CD-01',
                'planSha256': APPROVED_SHA, 'approved': True,
                'startedAtUTC': datetime.now(timezone.utc).isoformat()}
        with INTENT.open('x') as f:
            json.dump({'lock': lock, 'published': state['published']}, f, indent=2)
        state['active'] = lock
        write_state(state, revision, 'Reserve shared lock for user-approved AWS-CD-01 identity setup')
        current, _ = read_state()
        need(current['active'] == lock, '共用鎖讀回不符，保留意圖')
        print(json.dumps({'reserved': True, 'lock': lock})); return
    intent = json.loads(INTENT.read_text()); lock = intent['lock']
    need(state['active'] == lock and state['published'] == intent['published'], '共用狀態已變，保留鎖')
    if args.action == 'check':
        print(json.dumps({'lockVerified': True, 'lock': lock})); return
    proof = json.loads(PROOF.read_text())
    base = Path(__file__).resolve().parent.parent / 'aws-preparation'
    c = json.loads((base / 'AWS-CD-01.json').read_text())
    d = json.loads((base / 'ssm-document.json').read_text())
    expected = readback(proof['observed'], c, d)
    need(proof['reservation'] == lock and all(proof['result'].get(k) == v for k, v in expected.items()),
         '讀回證據不符，保留鎖')
    need(proof['result']['setupRequestsAcknowledged'] == 4
         and datetime.fromisoformat(proof['observedAtUTC']) >= datetime.fromisoformat(lock['startedAtUTC']),
         '設定回應或時間不符')
    summary = dict(expected, observedAtUTC=proof['observedAtUTC'],
                   setupRequestsAcknowledged=4, owner=OWNER)
    state.setdefault('serviceIdentities', {})['AWS-CD-01'] = summary
    state['active'] = None
    write_state(state, revision, 'Record verified AWS-CD-01 identity; no service deployment')
    final, _ = read_state()
    need(final['active'] is None and final['serviceIdentities']['AWS-CD-01'] == summary,
         '完成讀回不符，不重送設定')
    print(json.dumps({'completed': True, 'sharedLockReleased': True, 'proof': summary}))

if __name__ == '__main__': main()
