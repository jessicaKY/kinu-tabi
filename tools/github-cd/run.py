"""Entry point for the manually triggered GitHub workflow."""
import json
import os
from pathlib import Path
import re
import tempfile
import time

from core import need, read, canonical, Stop, digest
from store import Store, REPO
from cloud import CloudPublisher
from adapters import Adapters
import github_ci

HERE = Path(__file__).resolve().parent


def context(env):
    need(env.get('GITHUB_ACTIONS') == 'true' and env.get('GITHUB_EVENT_NAME') == 'workflow_dispatch' and
         env.get('GITHUB_REPOSITORY') == REPO and env.get('GITHUB_REF') == 'refs/heads/main', '請在正式main分支手動執行')
    need(env.get('GITHUB_ACTOR', '').lower() == 'jessicaky' and
         env.get('GITHUB_TRIGGERING_ACTOR', '').lower() == 'jessicaky', '只接受網站擁有者發起的發布')
    need(env.get('GITHUB_RUN_ATTEMPT') == '1', '不能直接重跑；請另開「檢查上線結果」')
    need(re.fullmatch('[1-9][0-9]{0,19}', env.get('GITHUB_RUN_ID', '')) is not None, '執行編號不符')
    need(env.get('INPUT_CONFIRM') == 'true', '請先勾選確認')
    return {'id': int(env['GITHUB_RUN_ID']), 'attempt': 1, 'actor': env['GITHUB_ACTOR'],
            'url': 'https://github.com/' + REPO + '/actions/runs/' + env['GITHUB_RUN_ID']}


def main():
    result = {'completed': False}
    output = Path('cd-output'); output.mkdir(exist_ok=True)
    try:
        run = context(os.environ)
        action = os.environ.get('INPUT_ACTION')
        need(action in ('登記新版本', '檢查新版本登記', '準備上線', '正式上線', '檢查上線結果', '取消尚未上線的準備'), '操作不符')
        store = Store(os.environ['GH_TOKEN'])
        policy = github_ci.load_policy(HERE / 'ci-policy.json')
        with tempfile.TemporaryDirectory(prefix='kinu-cd-') as directory:
            private = Path(directory)
            os.chmod(private, 0o700)
            for name, variable in [('github-token', 'GH_TOKEN'), ('vercel-token', 'VERCEL_TOKEN'),
                                   ('vercel-bypass', 'VERCEL_AUTOMATION_BYPASS_SECRET'),
                                   ('archive-token', 'FRONTEND_ARCHIVE_TOKEN')]:
                if variable == 'FRONTEND_ARCHIVE_TOKEN' and not os.environ.get(variable):
                    continue  # Only the private archive operations require this credential.
                value = os.environ.get(variable, '').strip()
                need(len(value) >= 10, '尚未設定 ' + variable + '；不要貼到聊天')
                fd = os.open(str(private / name), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                with os.fdopen(fd, 'w') as f: f.write(value)
            adapter = Adapters(private, policy, private / 'unused-signers', private)
            controller = CloudPublisher(store, adapter)
            quota_raw = os.environ.get('INPUT_QUOTA', '').strip()
            quota = json.loads(quota_raw) if quota_raw else None
            if action == '登記新版本':
                ci_run = os.environ.get('INPUT_CI_RUN', '')
                need(re.fullmatch('[1-9][0-9]{0,19}', ci_run) is not None, '請填入測試成功的執行編號')
                result = controller.reserve_source(os.environ.get('INPUT_SOURCE', ''), int(ci_run), run, quota)
            elif action == '檢查新版本登記':
                result = controller.inspect_staging()
            elif action == '準備上線':
                source = os.environ.get('INPUT_SOURCE', '')
                ci_run = os.environ.get('INPUT_CI_RUN', '')
                need(re.fullmatch('[1-9][0-9]{0,19}', ci_run) is not None, '請填入測試成功的執行編號')
                req = {'owner': 'github-' + str(run['id']), 'sourceCommit': source,
                       'deployment': os.environ.get('INPUT_DEPLOYMENT', ''), 'ciRun': int(ci_run), 'ciAttempt': 1,
                       'files': {'index.html': {'bytes': 0, 'sha256': '0' * 64}},
                       'routes': ['/looks'] + os.environ.get('INPUT_ROUTES', '').split(), 'schema': '0019_image_edits'}
                archive = output / 'served-artifact'; archive.mkdir()
                result = controller.prepare(req, run, archive, discover=True, quota=quota)
            elif action == '正式上線':
                ticket = os.environ.get('INPUT_TICKET', '')
                result = controller.publish(ticket, run)
                # Promotion is asynchronous. Only bounded read checks follow; never POST again.
                pending, _ = store.read()
                candidate = pending['active']['request']
                for attempt in range(6):
                    observed = adapter.observe(candidate)
                    if all(v == candidate['deployment'] for v in observed['aliases'].values()):
                        break
                    need(attempt < 5, '正式站尚未切換；稍後選「檢查上線結果」，不要重送發布')
                    time.sleep(10)
                result = controller.finish(ticket)
            elif action == '檢查上線結果':
                result = controller.finish(os.environ.get('INPUT_TICKET', ''))
            else:
                result = controller.cancel_before_publish()
            state, revision = store.read()
            (output / 'release-state.json').write_bytes(canonical({'state': state, 'revision': revision}))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        result = {'completed': False, 'error': str(exc) if isinstance(exc, Stop) else '操作停止，請先查看發布紀錄'}
    (output / 'result.json').write_bytes(canonical(result))
    # Deliberately only structured non-secret fields; no environment or HTTP response dump.
    print(json.dumps(result, ensure_ascii=False, indent=2))
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary, 'a') as f:
            f.write('## KINU TABI 發布結果\n\n```json\n' + json.dumps(result, ensure_ascii=False, indent=2) + '\n```\n')
    return 1 if 'error' in result else 0


if __name__ == '__main__':
    raise SystemExit(main())
