"""Credential-free controller candidate, wired to SharedStore and typed evidence.

Only injected transports can perform I/O. No CLI, workflow or production activation
is shipped here. Tests wire the complete path to local protocol fakes.
"""
import copy
from common import need, digest, sha, exact, fresh
from evidence_store import receipt
from drill import release_roles
import final_acceptance

PREFLIGHT = ('ci', 'quota', 'archives', 'compatibility')


def subject(plan):
    return digest({'sourceCommit': plan['sourceCommit'], 'operations': plan['operations']})


def validate(plan, now):
    exact(plan, 'version sourceCommit baselineSha256 createdAt expiresAt operations evidence')
    need(plan['version'] == 1 and sha(plan['sourceCommit'], 40) and sha(plan['baselineSha256']), '計畫識別不符')
    fresh(plan['createdAt'], now, 3600)
    need(type(plan['expiresAt']) is int and now < plan['expiresAt'] <= plan['createdAt'] + 3600, '計畫過期')
    need(set(plan['evidence']) == set(PREFLIGHT), '發布前證據不全')
    need(isinstance(plan['operations'], list) and 1 <= len(plan['operations']) <= 7, '操作清單不符')
    ids, seen, mcp, workers = set(), set(), [], []
    for op in plan['operations']:
        exact(op, 'id service kind candidate previous configurationSha256')
        need(isinstance(op['id'], str) and op['id'] and op['id'] not in ids, '操作ID重複')
        ids.add(op['id']); need(sha(op['configurationSha256']), '缺少設定指紋')
        need(op['service'] in ('mcp', 'worker-group', 'database-cohost', *release_roles()), '服務範圍不符')
        if op['service']=='database-cohost':
            from cohost_plan import validate_identity
            need(len(plan['operations'])==1 and op['id']=='cohost-migrate' and op['kind']=='cohost-migrate',
                 'Cohost migration must be the single fixed operation')
            validate_identity(op['previous'],True);validate_identity(op['candidate'])
            need(op['configurationSha256']==op['candidate']['configurationSha256'] and
                 all(op['previous']['images'][r]!=v for r,v in op['candidate']['images'].items()),
                 'Cohost must preserve fixed five-role target configuration')
        elif op['service'] == 'worker-group':
            from legacy_idle import ROLES
            need(op['kind'] in ('bootstrap','resume','update'),'Unknown worker-group operation')
            for identity in (op['candidate'],op['previous']):
                exact(identity,'images')
                need(((op['kind']=='update' and 1<=len(identity['images'])<=4 and set(identity['images'])<=set(ROLES)) or
                  (op['kind']!='update' and set(identity['images'])==set(ROLES))) and all(isinstance(v,str) and
                     v.startswith('sha256:') and sha(v[7:]) for v in identity['images'].values()),
                     'Worker group must contain exactly four fixed image IDs')
            need(set(op['candidate']['images'])==set(op['previous']['images']) and
                 all(op['candidate']['images'][r]!=op['previous']['images'][r] for r in op['candidate']['images']),
                 'Bootstrap must use all four reviewed fence candidates')
            workers.append(op)
        elif op['service'] == 'mcp':
            import mcp_plan
            for identity in (op['candidate'], op['previous']):
                exact(identity, 'image revision')
                need(mcp_plan.image(identity['image']) and mcp_plan.revision(identity['revision']), 'MCP成品不符')
            mcp.append(op)
        else:
            need(op['kind'] == 'replace' and op['service'] not in seen, 'AWS操作重複')
            seen.add(op['service'])
            for identity in (op['candidate'], op['previous']):
                exact(identity, 'imageId')
                value = identity['imageId']
                need(isinstance(value, str) and value.startswith('sha256:') and sha(value[7:]), 'AWS成品不符')
        need(op['candidate'] != op['previous'], '不能以相同成品冒充發布驗收')
    if mcp:
        need([op['kind'] for op in mcp] == ['stage', 'promote'] and
             all(mcp[0][k] == mcp[1][k] for k in ('candidate', 'previous', 'configurationSha256')),
             'MCP須依同版候選、切換流量的順序')
    if workers and workers[0]['kind']=='update':
        need(plan['operations']==workers and len(workers)==1,'Routine worker updates must be an isolated operation')
    elif workers:
        need([op['kind'] for op in workers]==['bootstrap','resume'] and not seen and
             plan['operations'][0]==workers[0] and plan['operations'][-1]==workers[1] and
             all(workers[0][k]==workers[1][k] for k in ('candidate','previous','configurationSha256')),
             'Bootstrap must precede MCP and resume must be last; no mixed independent AWS replacement')


class Controller:
    def __init__(self, store, evidence, driver, trusted_collectors):
        self.store, self.evidence, self.driver = store, evidence, driver
        self.trusted = dict(trusted_collectors)

    def proof(self, key, kind, subj, source, now, since=0):
        r = self.evidence.get(key)
        need(r['collectorSha256'] == self.trusted[kind], '未核准的證據收集器')
        return self.evidence.verify(key, kind=kind, subject=subj, source_commit=source,
                                    now=now, since=since, max_age=3600 if kind in PREFLIGHT else 300)

    def preflight(self, plan, now):
        facts = {kind: self.proof(plan['evidence'][kind], kind, subject(plan), plan['sourceCommit'], now)
                 for kind in PREFLIGHT}
        c = facts['ci']
        exact(c, 'sourceCommit conclusion runId attempt')
        need(c['sourceCommit'] == plan['sourceCommit'] and c['conclusion'] == 'success' and
             type(c['runId']) is int and c['runId'] > 0 and c['attempt'] == 1, 'CI不是同一版本')
        q = facts['quota']
        exact(q, 'withinBudget paidOverageAllowed')
        need(q['withinBudget'] is True and q['paidOverageAllowed'] is False, '額度未知或不足')
        a = facts['archives']
        exact(a, 'subject candidateSaved previousSaved restoreVerified sensitiveReviewPassed')
        need(a['subject'] == subject(plan) and a['candidateSaved'] is True and a['previousSaved'] is True and
             a['restoreVerified'] is True and a['sensitiveReviewPassed'] is True, '成品封存／復原證據不足')
        c = facts['compatibility']
        exact(c, 'schema changesDatabase backwardCompatible order')
        cohost=len(plan['operations'])==1 and plan['operations'][0]['service']=='database-cohost'
        need(c['schema']=='0019_image_edits' and c['changesDatabase'] is cohost and
             c['backwardCompatible'] is (not cohost) and c['order']==[x['id'] for x in plan['operations']],
             '資料／服務順序尚未相容')

    def prepare(self, plan, now, reservation=None):
        validate(plan, now); self.preflight(plan, now)
        state, rev = self.store.read()
        need(state.get('authority') == 'github' and state.get('enabled') is True and
             state.get('macPublisherEnabled') is False and
             ((reservation is None and state['active'] is None) or
              (reservation is not None and state['active']==reservation and
               reservation.get('phase')=='services-preparing' and
               reservation.get('sourceCommit')==plan['sourceCommit'] and
               reservation.get('publishedSha256')==plan['baselineSha256'])) and
             not state['published'].get('recoveryRequired'), '共用發布鎖使用中')
        need(digest(state['published']) == plan['baselineSha256'], '正式基準已變')
        ticket = digest(plan)
        state['active'] = {'phase': 'services-prepared', 'ticket': ticket, 'plan': copy.deepcopy(plan),
                           'publishedBefore': copy.deepcopy(state['published']), 'index': 0, 'results': []}
        self.store.write(rev, state)
        return ticket

    def active(self, ticket, recovery=False):
        state, rev = self.store.read(); a = state['active']
        need(a and a['ticket'] == ticket and digest(a['plan']) == ticket, '發布批次被修改')
        before, current = copy.deepcopy(a['publishedBefore']), copy.deepcopy(state['published'])
        if recovery:
            before.pop('recoveryRequired', None); current.pop('recoveryRequired', None)
        need(before == current, '正式版本已被其他工作改變')
        return state, rev, a

    def dispatch(self, ticket, approval, now):
        state, rev, a = self.active(ticket)
        need(a['phase'] in ('services-prepared', 'services-next'), '禁止重送或跳過驗收')
        exact(approval, 'ticket actor confirmed expiresAt')
        need(approval['ticket'] == ticket and approval['actor'] == 'jessicaKY' and approval['confirmed'] is True and
             type(approval['expiresAt']) is int and now < approval['expiresAt'] <= a['plan']['expiresAt'], '缺少本批上線確認')
        self.preflight(a['plan'], now)
        if a['results']:
            need(now >= a['results'][-1]['checkedAt'], '操作時間倒退')
        op = a['plan']['operations'][a['index']]
        # prepare verifies current provider state and produces the request in memory.
        # Raw templates/secret values never enter shared state or evidence archives.
        request = self.driver.prepare(op, now, ticket)
        a.update(phase='services-requested', requestedAt=now, operation=op, requestSha256=digest(request))
        if op['service'] in ('worker-group','database-cohost') or (op['service'] == 'api' and
                getattr(self.driver, 'requires_api_host_context', False)):
            # Immutable request context is bound by the Ticket sent through SSM.
            a['hostContext']=self.driver.host_context(op,request,ticket)
        self.store.write(rev, state)
        result_id = self.driver.send(op, request)
        need(isinstance(result_id, str) and 0 < len(result_id) <= 256, '發布回應不明，禁止重送')
        state, rev, a = self.active(ticket)
        need(a['phase'] == 'services-requested' and a['operation'] == op, '送出後發布鎖改變')
        a.update(phase='services-sent', resultId=result_id)
        self.store.write(rev, state)

    def inspect(self, ticket, now):
        state, rev, a = self.active(ticket)
        need(a['phase'] == 'services-sent', '缺少結果ID，先用平台查核原操作，不可重送')
        op = a['operation']
        result = self.driver.inspect(op, a['resultId'])
        need(result in ('pending', 'success', 'failed'), '未知結果')
        if result == 'pending': return result
        if result == 'failed':
            a['phase'] = 'services-recovery-required'; state['published']['recoveryRequired'] = True
            self.store.write(rev, state); return result
        key = self.driver.acceptance(op, a['resultId'], ticket, now)
        facts = self.proof(key, 'operation', digest(op), a['plan']['sourceCommit'], now, a['requestedAt'])
        exact(facts, 'ticket resultId identity configurationSha256 passed')
        need(facts['ticket'] == ticket and facts['resultId'] == a['resultId'] and
             facts['identity'] == op['candidate'] and facts['configurationSha256'] == op['configurationSha256'],
             '驗收成品／設定不符')
        if facts['passed'] is not True:
            a['phase'] = 'services-recovery-required'; state['published']['recoveryRequired'] = True
        else:
            a['results'].append({'operationId': op['id'], 'evidence': key, 'checkedAt': now})
            a['index'] += 1
            a['phase'] = 'services-awaiting-completion' if a['index'] == len(a['plan']['operations']) else 'services-next'
        self.store.write(rev, state)
        return a['phase']

    def complete(self, ticket, final_key, now):
        state, rev, a = self.active(ticket)
        need(a['phase'] in ('services-awaiting-completion','awaiting-cohost-final'), '尚未完成所有服務驗收')
        facts = self.proof(final_key, 'final', ticket, a['plan']['sourceCommit'], now,
                           max(x['checkedAt'] for x in a['results']))
        cohost=len(a['plan']['operations'])==1 and a['plan']['operations'][0]['service']=='database-cohost'
        if cohost:
            import cohost_plan
            cohost_plan.validate_final(facts)
            target=a['hostContext']['cohostPlan']['target']
            need(facts['ticket']==ticket and facts['requestTicket']==digest(a['hostContext']) and
                 facts['resultId']==a['resultId'] and facts['identity']==a['plan']['operations'][0]['candidate'] and
                 facts['configurationSha256']==digest(target) and
                 facts['appSecretVersionId']==target['appSecretVersionId'] and
                 facts['bindingSha256']==target['bindingSha256'], 'Cohost final proof belongs to another transition')
        else:
            need(a['phase']=='services-awaiting-completion','Non-cohost final phase differs')
            final_acceptance.validate(facts)
        keys = set(a['plan']['evidence'].values()) | {x['evidence'] for x in a['results']} | {final_key}
        receipts = {key: self.evidence.get(key) for key in keys}
        record = {'ticket': ticket, 'plan': a['plan'], 'results': a['results'], 'finalEvidence': final_key,
                  'completedAt': now, 'outcome': 'published'}
        p = state['published']
        for op in a['plan']['operations']:
            if op['service']=='database-cohost':
                target=a['hostContext']['cohostPlan']['target']
                p.update(databaseMode='local-unix',databaseBindingSha256=target['bindingSha256'],
                         databaseSourceCommit=a['plan']['sourceCommit'],appSecretVersionId=target['appSecretVersionId'],
                         backendImage=op['candidate']['images']['api'],backendSourceCommit=a['plan']['sourceCommit'])
                p.setdefault('backendWorkerImages',{}).update({r:i for r,i in op['candidate']['images'].items() if r!='api'})
                for role,image in op['candidate']['images'].items():
                    state.setdefault('serviceVersions',{})[role]={'imageId':image,'sourceCommit':a['plan']['sourceCommit'],
                       'configurationSha256':target['services'][role]['configurationSha256'],'ticket':ticket}
                continue
            if op['service']=='worker-group':
                if op['kind'] in ('resume','update'):
                    p.setdefault('backendWorkerImages',{}).update(op['candidate']['images'])
                    for role,image in op['candidate']['images'].items():
                        state.setdefault('serviceVersions',{})[role]={'imageId':image,
                            'sourceCommit':a['plan']['sourceCommit'],'ticket':ticket}
                continue
            if op['service'] == 'mcp' and op['kind'] == 'promote':
                p.setdefault('mcpDeployment', {}).update(op['candidate'], serviceSourceCommit=a['plan']['sourceCommit'])
            elif op['service'] == 'api':
                p.update(backendImage=op['candidate']['imageId'], backendSourceCommit=a['plan']['sourceCommit'])
            elif op['service'] in release_roles()[1:]:
                p.setdefault('backendWorkerImages', {})[op['service']] = op['candidate']['imageId']
            if op['kind'] != 'stage':
                state.setdefault('serviceVersions', {})[op['service']] = dict(op['candidate'],
                    sourceCommit=a['plan']['sourceCommit'], ticket=ticket)
        state.setdefault('serviceHistory', []).append({'ticket': ticket, 'completedAt': now,
                         'record': 'release-state/service-records/' + ticket + '/transaction.json'})
        state['active'] = None
        return self.store.archive(rev, state, record, receipts)


def rollback_candidate(active, observation, evidence, approval):
    """Pure recovery plan. Never sends, clears a lock or restores database data."""
    ticket = active['ticket']
    need(active['phase'] == 'services-recovery-required' and approval == {
        'ticket': ticket, 'actor': 'jessicaKY', 'softwareRollbackAllowed': True}, '缺少明確軟體回復批准')
    need(evidence['schemaUnchanged'] is True and evidence['previousCompatible'] is True and
         evidence['previousRestoreVerified'] is True and evidence['newWritesPreserved'] is True and
         evidence['externalOutcomesKnown'] is True, '不能安全回復，需人工處理')
    need(sha(evidence['reportSha256']), '缺少回復查核證據')
    need(not any(op['service']=='database-cohost' for op in active['plan']['operations']),
         'Database migration needs data-preserving recovery; software rollback cannot select old RDS')
    ops = active['plan']['operations'][:active['index'] + 1]
    result, seen = [], set()
    for op in reversed(ops):
        if op['service'] in seen: continue
        seen.add(op['service'])
        observed = observation[op['service']]
        if observed == op['previous']: continue
        need(observed == op['candidate'], '線上成品不明，不能猜測回復對象')
        result.append({'service': op['service'], 'from': op['candidate'], 'to': op['previous']})
    return {'originalTicket': ticket, 'operations': result, 'databaseRestore': False,
            'automaticExecutionEnabled': False, 'retainSharedLock': True,
            'evidenceSha256': evidence['reportSha256'], 'requiresNewAcceptance': True}
