"""GitHub-hosted release transaction; no dependency on a personal computer.

The repository's Contents API conditional SHA is the durable publication lock.
This is an operational guard, not protection against repository administrators.
"""
import copy
import time
from datetime import datetime, timezone
from adapters import ARCHIVE_REPO
from core import need, digest, validate_request, match, PROJECT, TEAM, DOMAINS, ORIGINS


def validate_quota(quota, now, *, storage_allowance=None, source=None):
    need(type(quota) is dict and set(quota) == {'checkedAt', 'storageUsedGB', 'storageLimitGB',
         'transferUsedGB', 'transferLimitGB', 'githubComputeUsedUSD', 'githubComputeLimitUSD',
         'githubStorageUsedGB', 'githubStorageLimitGB', 'noPaidOverage'}, '先確認額度')
    need(type(quota['checkedAt']) is int and 0 <= now - quota['checkedAt'] <= 3600, '額度資料超過一小時，請先更新')
    for field in set(quota) - {'checkedAt', 'noPaidOverage'}:
        need(type(quota[field]) in (int, float) and 0 <= quota[field] < 1000000, '額度格式錯誤')
    need(quota['noPaidOverage'] is True, '不能新增付費用量')
    need(quota['storageLimitGB'] == 10 and quota['githubComputeLimitUSD'] == 12 and
         quota['githubStorageLimitGB'] == .5 and quota['transferLimitGB'] == 100, '方案額度有變，先停止')
    storage_ok = quota['storageUsedGB'] + 1 < .8 * quota['storageLimitGB']
    if storage_allowance is not None:
        a = storage_allowance
        need(type(a) is dict and set(a) == {'sourceCommit', 'maxTotalGB', 'approvedAt', 'expiresAt',
             'approvedBy', 'approvalQuote'}, '本批儲存例外格式不符')
        need(match(source, '[0-9a-f]{40}') and a['sourceCommit'] == source and
             type(a['maxTotalGB']) in (int, float) and a['maxTotalGB'] == 9 and
             type(a['approvedAt']) is int and type(a['expiresAt']) is int and
             a['approvedAt'] <= now < a['expiresAt'] <= a['approvedAt'] + 86400 and
             a['approvedBy'] == 'jessicaKY' and type(a['approvalQuote']) is str and
             0 < len(a['approvalQuote']) <= 400, '儲存例外版本、本人核准或期限不符')
        storage_ok = quota['storageUsedGB'] + 1 <= a['maxTotalGB']
    # Conservative reservations: <=1GB storage, 2GB transfer, $1 compute, 10MB Actions receipts; full artifact goes to private GitHub Release.
    need(storage_ok and
         quota['transferUsedGB'] + 2 < .8 * quota['transferLimitGB'] and
         quota['githubComputeUsedUSD'] + 1 < .8 * quota['githubComputeLimitUSD'] and
         quota['githubStorageUsedGB'] + .01 < .8 * quota['githubStorageLimitGB'], '本次預留用量會超過額度門檻，先停止')


def validate_release_report(report, request):
    need(type(report) is dict and report.get('verificationVersion') == 2 and report.get('passed') is True
         and report.get('sourceCommit') == request['sourceCommit'] and report.get('failures') == [],
         '發布驗收尚未通過')
    entries = report.get('entries')
    need(type(entries) is list and len(entries) == 3 and all(type(e) is dict for e in entries)
         and {e.get('origin') for e in entries} == set(ORIGINS), '入口驗收清單不完整')
    by_origin = {e['origin']: e for e in entries}
    primary, alias, aws = (by_origin[o] for o in ORIGINS)
    need(primary.get('mode') == 'full-artifact' and type(primary.get('buildFilesMatched')) is int
         and primary['buildFilesMatched'] == len(request['files'])
         and primary.get('routesVerified') == sorted(set(['/looks'] + request['routes']))
         and primary.get('apiHealthy') is True and primary.get('schema') == request['schema'],
         '正式官網成品、路由或API驗收未通過')
    need(alias.get('mode') == 'deployment-alias' and alias.get('deploymentMatched') is True
         and alias.get('deployment') == request['deployment'], 'Vercel備用網址部署不符')
    need(aws.get('mode') == 'redirect-and-api' and aws.get('redirectVerified') is True
         and aws.get('redirectPath') == '/looks?cd-check=redirect' and aws.get('apiHealthy') is True
         and aws.get('schema') == request['schema'], 'AWS轉址或API驗收未通過')


class CloudPublisher:
    def __init__(self, store, adapter, clock=time.time):
        self.store, self.adapter, self.clock = store, adapter, clock

    def read(self):
        state, revision = self.store.read()
        need(state.get('version') == 1 and state.get('enabled') is True, 'GitHub 發布尚未啟用')
        need(state.get('authority') == 'github' and state.get('macPublisherEnabled') is False, '只能有一個發布入口')
        return state, revision

    def live(self, request, expected):
        value = self.adapter.observe(request)
        need(value['project'] == PROJECT and value['team'] == TEAM and value['autoAssignCustomDomains'] is False,
             'Vercel 自動上線設定有變，停止發布')
        need(value['aliases'] == {d: expected for d in DOMAINS}, '正式站版本有變，先確認')
        need(value['candidateReady'] is True and value['candidateTarget'] == 'production' and
             value['candidateSha'] == request['sourceCommit'] and value['candidateBranch'] == 'main' and
             value['candidateDeployment'] == request['deployment'] and value['mainSha'] == request['sourceCommit'] and
             value['ciPassed'] is True, '測試結果或待上線版本不符')
        return value

    def reserve_source(self, source, ci_run, run, quota=None):
        need(match(source, '[0-9a-f]{40}') and type(ci_run) is int and ci_run > 0, '版本／測試編號格式錯誤')
        state, rev = self.read()
        need(not state['active'] and not state['published'].get('recoveryRequired'), '已有發布工作，請先完成或恢復')
        if quota is not None:
            validate_quota(quota, int(self.clock()), storage_allowance=state.get('oneTimeStorageAllowance'), source=source); state['quota'] = quota
        validate_quota(state['quota'], int(self.clock()), storage_allowance=state.get('oneTimeStorageAllowance'), source=source)
        previous = state['published']['sourceCommit']
        base_main = state.get('stagedMain', previous)
        need(source != previous, '這個來源已經上線')
        deployment = state['published']['deployment']
        self.adapter.verify_archive_repository()
        state['active'] = {'phase': 'source-checking', 'sourceCommit': source, 'ciRun': ci_run,
            'previousCommit': previous, 'previousDeployment': deployment, 'baseMain': base_main, 'reserveRun': run}
        rev = self.store.write(rev, state, 'Reserve shared lock before main fast-forward')
        current = self.adapter.stage_source(source, ci_run, 1, base_main, deployment)
        state['active']['phase'] = 'main-update-requested'
        self.store.write(rev, state, 'Record main update intent; do not resend after interruption')
        if current != source:
            self.adapter.advance_main(source)
        return self.inspect_staging()

    def inspect_staging(self):
        state, rev = self.read(); a = state['active']
        need(a and a['phase'] in ('main-update-requested', 'source-reserved'), '沒有相符的新版本登記')
        current = self.adapter.stage_source(a['sourceCommit'], a['ciRun'], 1, a['baseMain'], a['previousDeployment'])
        need(current == a['sourceCommit'], 'main尚未快轉；保留鎖，請查GitHub結果，不自動重送')
        a['phase'] = 'source-reserved'
        state['stagedMain'] = a['sourceCommit']
        self.store.write(rev, state, 'Confirm staged main; wait for existing Vercel build')
        return {'sourceReserved': True, 'sourceCommit': a['sourceCommit'], 'next': '等待Vercel建置成功，再選準備上線'}

    def prepare(self, request, run, archive, discover=False, quota=None):
        validate_request(request)
        state, rev = self.read()
        reservation = state['active']
        if discover:
            need(reservation and reservation['phase'] == 'source-reserved' and
                 reservation['sourceCommit'] == request['sourceCommit'] and reservation['ciRun'] == request['ciRun'],
                 '請先登記這個新版本，不能跳過共用鎖直接推送')
        else:
            need(not reservation, '已有發布工作')
        need(not state['published'].get('recoveryRequired'), '已有未處理的異常')
        if quota is not None:
            validate_quota(quota, int(self.clock()), storage_allowance=state.get('oneTimeStorageAllowance'), source=request['sourceCommit']); state['quota'] = quota
        validate_quota(state['quota'], int(self.clock()), storage_allowance=state.get('oneTimeStorageAllowance'), source=request['sourceCommit'])
        previous = state['published']['deployment']
        previous = previous if previous.startswith('dpl_') else 'dpl_' + previous
        need(request['deployment'] != previous, '這個版本已經在線上')
        state['active'] = {'phase': 'checking', 'request': copy.deepcopy(request), 'prepareRun': run,
                           'previousDeployment': previous, 'previousCommit': state['published']['sourceCommit'],
                           'startedAt': int(self.clock())}
        # Store first. Cancellation or runner loss leaves a visible lock.
        rev = self.store.write(rev, state, 'Reserve frontend publication')
        observed = self.live(request, previous)
        if discover:
            request = copy.deepcopy(request)
            request['files'] = self.adapter.discover_files(observed['origin'], request['sourceCommit'])
            validate_request(request)
            state['active']['request'] = copy.deepcopy(request)
        state['active']['archiveIntent'] = {'backend': 'github-release', 'repository': ARCHIVE_REPO, 'tag': 'cd-frontend-' + str(run['id']) + '-1'}
        rev = self.store.write(rev, state, 'Record fixed archive intent before upload')
        archive = self.adapter.archive_location(archive)
        self.adapter.check_assets(observed['origin'], request, archive)
        archived = self.adapter.archive_release(run, request, archive)
        after = self.live(request, previous)
        need(after['fingerprint'] == observed['fingerprint'], '檢查期間待上線版本有變')
        ticket = {'request': copy.deepcopy(request), 'previousDeployment': previous,
                  'previousCommit': state['published']['sourceCommit'], 'fingerprint': after['fingerprint'],
                  'prepareRun': run, 'issuedAt': int(self.clock()), 'expiresAt': int(self.clock()) + 3600}
        if state.get('oneTimeStorageAllowance') is not None:
            ticket['storageAllowance'] = copy.deepcopy(state['oneTimeStorageAllowance'])
        state['active'].update(phase='prepared', ticket=ticket, ticketDigest=digest(ticket), preparedArchive=archived)
        self.store.write(rev, state, 'Frontend ready for manual publication')
        return {'ready': True, 'ticketDigest': digest(ticket), 'deployment': request['deployment']}

    def publish(self, ticket_digest, run):
        state, rev = self.read()
        a = state['active']
        need(a and a['phase'] == 'prepared' and ticket_digest == a['ticketDigest'] == digest(a['ticket']), '請選擇已準備好的這一批版本')
        t = a['ticket']; request = t['request']
        need(t['issuedAt'] <= self.clock() < t['expiresAt'], '這批準備資料已過期，先核對再重新準備')
        validate_quota(state['quota'], int(self.clock()), storage_allowance=state.get('oneTimeStorageAllowance'), source=request['sourceCommit'])
        need(t.get('storageAllowance') == state.get('oneTimeStorageAllowance'), '本批儲存例外已變更，停止上線')
        archive = self.adapter.archive_ready(a['prepareRun'], request)
        need(archive == a['preparedArchive'], '已驗證封存被替換，停止上線')
        observed = self.live(request, a['previousDeployment'])
        need(observed['fingerprint'] == t['fingerprint'], '待上線版本設定有變')
        self.adapter.check_assets(observed['origin'], request, None)
        after = self.live(request, a['previousDeployment'])
        need(after['fingerprint'] == t['fingerprint'] and self.clock() < t['expiresAt'], '最後檢查未通過')
        # Durable intent must be committed before the one remote write. No automatic resend.
        a.update(phase='promotion-requested', publishRun=run, requestedAt=int(self.clock()), artifact=archive)
        state['published']['recoveryRequired'] = True
        self.store.write(rev, state, 'Record promotion intent before sending it once')
        self.adapter.promote(request['deployment'])
        return {'requestSent': True, 'completed': False, 'next': '檢查上線結果；不要再按正式上線'}

    def finish(self, ticket_digest):
        state, rev = self.read(); a = state['active']
        if a is None and state['history']:
            last = state['history'][-1]
            if last.get('ticketDigest') == ticket_digest and not state['published'].get('recoveryRequired'):
                return {'completed': True, 'alreadyCompleted': True, 'deployment': state['published']['deployment']}
        need(a and a['phase'] == 'promotion-requested' and a['ticketDigest'] == ticket_digest == digest(a['ticket']), '沒有相符的已送出發布')
        t = a['ticket']; request = t['request']
        self.adapter.keep_manual_publication()
        observed = self.live(request, request['deployment'])
        need(observed['fingerprint'] == t['fingerprint'], '上線的版本設定不同')
        report = self.adapter.check_four(request, observed['aliases'])
        validate_release_report(report, request)
        after = self.live(request, request['deployment'])
        need(after['fingerprint'] == t['fingerprint'], '檢查期間正式版本有變')
        inherited = state.get('localRedirectEvidence', {})
        need(inherited.get('verified') is True and inherited.get('mode') == '307-to-canonical-preserve-uri' and
             inherited.get('report') and inherited.get('reportSha256'), '缺少既有5173轉址證據')
        report['local5173'] = dict(inherited, testedThisRun=False, reason='GitHub cannot access the personal Mac; unchanged redirect evidence inherited')
        completed = {'ticket': t, 'ticketDigest': ticket_digest, 'report': report, 'prepareRun': a['prepareRun'],
                     'publishRun': a['publishRun'], 'artifact': a['artifact'], 'completedAt': int(self.clock())}
        state['published'].update(sourceCommit=request['sourceCommit'], deployment=request['deployment'],
             previousCommit=t['previousCommit'], previousDeployment=t['previousDeployment'], recoveryRequired=False,
             completedAt=int(self.clock()), ciEvidence={'runId': request['ciRun'], 'attempt': request['ciAttempt']})
        state['published'].update(completedAtUTC=datetime.fromtimestamp(int(self.clock()), timezone.utc).isoformat(),
            publicationOwner=a['publishRun'].get('actor', request['owner']), publicationExecutor=a['publishRun'],
            manifest={'authority': 'cd/state', 'ticketDigest': ticket_digest, 'files': request['files']},
            acceptanceReport={'authority': 'cd/state', 'ticketDigest': ticket_digest, 'report': report})
        state['published']['ciEvidence']['sourceCommit'] = request['sourceCommit']
        if state.get('oneTimeStorageAllowance') == t.get('storageAllowance'):
            state.pop('oneTimeStorageAllowance', None)
        state['history'].append(completed)
        state['active'] = None
        self.store.complete(rev, state, completed)
        return {'completed': True, 'deployment': request['deployment'], 'onlineEntriesVerified': len(ORIGINS),
                'local5173EvidenceInherited': True}

    def cancel_before_publish(self):
        state, rev = self.read(); a = state['active']
        if a and a['phase'] in ('source-checking', 'main-update-requested', 'source-reserved'):
            need(not state['published'].get('recoveryRequired'), '已有正式變更，不能取消')
            current = self.adapter.inspect_cancelled_source(a)
            state['stagedMain'] = current
            state['history'].append({'cancelledSource': a, 'at': int(self.clock())})
            state['active'] = None
            self.store.write(rev, state, 'Cancel source reservation; keep staged commit and existing deployment')
            return {'cancelledBeforePublication': True, 'cloudDeploymentDeleted': False, 'mainReverted': False}
        need(a and a['phase'] in ('checking', 'prepared') and not state['published'].get('recoveryRequired'), '已開始上線，不能取消紀錄')
        self.live(a['request'], a['previousDeployment'])
        state['history'].append({'cancelled': a, 'at': int(self.clock())})
        state['active'] = None
        self.store.write(rev, state, 'Cancel before promotion; keep deployment and evidence')
        return {'cancelledBeforePublication': True, 'cloudDeploymentDeleted': False}
