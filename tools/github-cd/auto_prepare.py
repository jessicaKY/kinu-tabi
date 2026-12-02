"""Prepare one nominated frontend after CI; never promote or call service CD."""
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.parse import urlencode
from adapters import Adapters, request
from cloud import CloudPublisher, validate_quota
from core import need, canonical, decode, PROJECT, TEAM, Stop
from store import Store, REPO
import github_ci

WORKFLOW = '.github/workflows/frontend-auto-prepare.yml'
HERE = Path(__file__).resolve().parent


def context(env):
    need(env.get('GITHUB_ACTIONS') == 'true' and env.get('GITHUB_REPOSITORY') == REPO and
         env.get('GITHUB_REF') == 'refs/heads/main' and github_ci.sha(env.get('GITHUB_SHA')) and
         env.get('GITHUB_WORKFLOW_REF') == REPO + '/' + WORKFLOW + '@refs/heads/main',
         '自動準備只能由正式 main 的固定工作流程執行')
    need(env.get('GITHUB_EVENT_NAME') in ('workflow_run', 'workflow_dispatch') and
         env.get('GITHUB_ACTOR_ID') == '55948621' and
         env.get('GITHUB_TRIGGERING_ACTOR', '').lower() == 'jessicaky' and
         env.get('GITHUB_RUN_ATTEMPT') == '1' and
         re.fullmatch('[1-9][0-9]{0,19}', env.get('GITHUB_RUN_ID', '')), '來源或執行次數不符；不可重送')
    return {'id': int(env['GITHUB_RUN_ID']), 'attempt': 1, 'actor': env['GITHUB_ACTOR'],
            'url': 'https://github.com/' + REPO + '/actions/runs/' + env['GITHUB_RUN_ID'],
            'event': env['GITHUB_EVENT_NAME'], 'workflow': WORKFLOW,
            'controllerCommit': env['GITHUB_SHA']}


def validate_ci_run(value, source):
    need(value.get('event') == 'push' and value.get('status') == 'completed' and
         value.get('conclusion') == 'success' and value.get('run_attempt') == 1 and
         value.get('head_sha') == source and value.get('head_branch') == github_ci.BRANCH and
         value.get('path') == github_ci.WORKFLOW and
         (value.get('repository') or {}).get('id') == github_ci.REPO_ID and
         (value.get('repository') or {}).get('full_name') == REPO and
         (value.get('head_repository') or {}).get('id') == github_ci.REPO_ID and
         (value.get('actor') or {}).get('id') == 55948621 and
         (value.get('triggering_actor') or {}).get('id') == 55948621,
         '只接受本人在指定本庫測試分支、第一次全部成功的 CI')


class AutomaticAdapters(Adapters):
    def branch_head(self):
        url = 'https://api.github.com/repos/' + REPO + '/git/ref/heads/' + github_ci.BRANCH
        return decode(request(url, {'Authorization': 'Bearer ' + self.token('github-token'),
                                    'Accept': 'application/vnd.github+json'}))['object']['sha']

    def find_deployment(self, source):
        need(github_ci.sha(source), '來源版本不符')
        query = urlencode({'projectId': PROJECT, 'teamId': TEAM, 'branch': 'main',
                           'sha': source, 'target': 'production', 'limit': 20})
        value = decode(request('https://api.vercel.com/v7/deployments?' + query,
                              {'Authorization': 'Bearer ' + self.token('vercel-token')}))
        items = value.get('deployments')
        need(type(items) is list and len(items) <= 1, '同版成品不唯一；保留鎖，先查核')
        if not items:
            return None
        item = items[0]; identifier = item.get('uid') or item.get('id')
        need(re.fullmatch('dpl_[A-Za-z0-9]{10,80}', identifier or ''), '成品編號不符')
        details = self.vercel('/v13/deployments/' + identifier)
        need(details.get('id') == identifier and details.get('projectId', (details.get('project') or {}).get('id')) == PROJECT
             and details.get('target') == 'production' and details.get('meta', {}).get('githubCommitSha') == source
             and details.get('meta', {}).get('githubCommitRef') == 'main', '成品來源或環境不符')
        state = details.get('readyState')
        need(state in ('READY', 'QUEUED', 'BUILDING', 'INITIALIZING'), 'Vercel 建置未成功；不另建或重送')
        return identifier if state == 'READY' else None

    def frontend_only(self, base, source):
        def tree(commit):
            sha = self.github('repos/' + REPO + '/git/commits/' + commit)['tree']['sha']
            value = self.github('repos/' + REPO + '/git/trees/' + sha + '?recursive=1')
            need(value.get('truncated') is False and value.get('sha') == sha, '來源檔案清單不完整')
            return {x['path']: (x['sha'], x['mode'], x['type']) for x in value['tree'] if x['type'] != 'tree'}
        before, after = tree(base), tree(source)
        changed = {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}
        need(all(p.startswith('react/') and p != 'react/vercel.json' for p in changed),
             '本自動流程只接受前端產品差異；控制檔與其他服務須另審查')


def run(env, event, store, adapter, output, clock=time.time, sleep=time.sleep):
    executor = context(env)
    state, _ = store.read(); settings = state.get('frontendAutoPreparation', {})
    if settings.get('enabled') is not True:
        return {'skipped': True, 'reason': '自動準備尚未啟用', 'promoted': False}
    intent = settings.get('request')
    if intent is None:
        return {'skipped': True, 'reason': '沒有指定待發布候選', 'promoted': False}
    need(type(intent) is dict and set(intent) == {'sourceCommit', 'routes', 'summary'} and
         github_ci.sha(intent.get('sourceCommit')) and type(intent.get('summary')) is str and
         0 < len(intent['summary']) <= 300 and type(intent.get('routes')) is list and
         0 < len(intent['routes']) <= 39 and all(type(r) is str and re.fullmatch(r'/[A-Za-z0-9_/-]*', r)
             and '..' not in r and '//' not in r and not r.startswith('/api') for r in intent['routes']),
         '候選摘要或受影響路徑不完整')
    source = intent['sourceCommit']
    if env['GITHUB_EVENT_NAME'] == 'workflow_run':
        incoming = event.get('workflow_run', {})
        need(event.get('action') == 'completed', '不是 CI 完成事件')
        if incoming.get('head_sha') != source:
            return {'skipped': True, 'reason': '不是目前指定候選', 'promoted': False}
        ci_run = incoming.get('id'); need(github_ci.positive(ci_run), 'CI 編號不符')
    else:
        need(re.fullmatch('[1-9][0-9]{0,19}', env.get('INPUT_CI_RUN', '')), '啟用接續須提供同版 CI 編號')
        ci_run = int(env['INPUT_CI_RUN'])
    value = adapter.github('repos/' + REPO + '/actions/runs/' + str(ci_run))
    validate_ci_run(value, source)
    if state['published']['sourceCommit'] == source:
        return {'skipped': True, 'reason': '指定版本已上線', 'promoted': False}
    need(state.get('active') is None and not state['published'].get('recoveryRequired'), '已有共用鎖或恢復工作；不重送')
    need(adapter.branch_head() == source, '測試分支已有更新，停止舊版本')
    need(adapter.github('repos/' + REPO + '/git/ref/heads/main')['object']['sha'] == env['GITHUB_SHA'], 'main 已改動')
    validate_quota(state['quota'], int(clock()), storage_allowance=state.get('oneTimeStorageAllowance'), source=source)
    github_ci.collect(adapter.policy, source, ci_run, 1, api=adapter.github,
                      required_services=('frontend',))
    adapter.frontend_only(state.get('stagedMain', state['published']['sourceCommit']), source)
    executor.update(sourceCommit=source, ciRun=ci_run)
    controller = CloudPublisher(store, adapter, clock)
    controller.reserve_source(source, ci_run, executor)
    deployment = None
    for attempt in range(31):
        current, _ = store.read(); active = current.get('active') or {}
        need(active.get('phase') == 'source-reserved' and active.get('sourceCommit') == source and
             active.get('reserveRun') == executor and current.get('frontendAutoPreparation') == settings,
             '等待期間發布鎖或候選變更')
        validate_quota(current['quota'], int(clock()), storage_allowance=current.get('oneTimeStorageAllowance'), source=source)
        deployment = adapter.find_deployment(source)
        if deployment:
            break
        if attempt < 30:
            sleep(20)
    need(deployment is not None, '等待成品超時；保留已登記版本，不重新建置')
    req = {'owner': 'github-' + str(executor['id']), 'sourceCommit': source,
           'deployment': deployment, 'ciRun': ci_run, 'ciAttempt': 1,
           'files': {'index.html': {'bytes': 0, 'sha256': '0' * 64}},
           'routes': sorted(set(['/looks'] + intent['routes'])), 'schema': '0019_image_edits'}
    archive = output / 'served-artifact'; archive.mkdir()
    result = controller.prepare(req, executor, archive, discover=True)
    return dict(result, sourceCommit=source, ciRun=ci_run, summary=intent['summary'],
                routes=req['routes'], promoted=False, next='本人選「前端發布 → 正式上線」，貼上本批核對碼並確認一次')


def main():
    output = Path('cd-output'); output.mkdir(exist_ok=True)
    try:
        context(os.environ)  # Validate context before reading any credential.
        event = decode(Path(os.environ['GITHUB_EVENT_PATH']).read_bytes())
        with tempfile.TemporaryDirectory(prefix='kinu-auto-prepare-') as directory:
            private = Path(directory); os.chmod(private, 0o700)
            for name, variable in [('github-token', 'GH_TOKEN'), ('vercel-token', 'VERCEL_TOKEN'),
                                   ('vercel-bypass', 'VERCEL_AUTOMATION_BYPASS_SECRET'),
                                   ('archive-token', 'FRONTEND_ARCHIVE_TOKEN')]:
                if variable == 'FRONTEND_ARCHIVE_TOKEN' and not os.environ.get(variable):
                    continue  # Only the private archive operations require this credential.
                value = os.environ.get(variable, '').strip(); need(10 <= len(value) <= 4096, '缺少既有發布憑證')
                fd = os.open(private / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                with os.fdopen(fd, 'w') as f: f.write(value)
            adapter = AutomaticAdapters(private, github_ci.load_policy(HERE / 'ci-policy.json'), private / 'unused', private)
            result = run(os.environ, event, Store(os.environ['GH_TOKEN']), adapter, output)
    except (ValueError, OSError, KeyError, TypeError):
        result = {'ready': False, 'promoted': False, 'error': '自動準備停止；先查同一批狀態，不重送、不自動解鎖'}
    (output / 'result.json').write_bytes(canonical(result))
    print(json.dumps(result, ensure_ascii=False))
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as f:
            f.write('## 前端自動準備結果\n\n```json\n' + json.dumps(result, ensure_ascii=False, indent=2) + '\n```\n')
    return int('error' in result)


if __name__ == '__main__':
    raise SystemExit(main())
