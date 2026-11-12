"""Step 8 offline failure drill; accepts ONLY its in-memory store.

Uses the same active/published/CAS semantics as the shared GitHub state, but never
imports the live Store or a cloud adapter. This is not a second release authority.
"""
import copy
from common import need, digest, sha, exact, fresh, evidence


class MemoryStore:
    def __init__(self, state):
        self.state, self.version = copy.deepcopy(state), 0
        self.records = []

    def read(self):
        return copy.deepcopy(self.state), self.version

    def write(self, expected, state, record=None):
        need(expected == self.version, 'CAS conflict')
        self.state = copy.deepcopy(state)
        if record is not None:
            self.records.append(copy.deepcopy(record))
        self.version += 1


def validate_plan(plan):
    exact(plan, 'version baselineSha256 sourceCommit createdAt expiresAt operations')
    need(plan['version'] == 1 and sha(plan['baselineSha256']) and sha(plan['sourceCommit'], 40), '批次識別不符')
    need(type(plan['createdAt']) is int and type(plan['expiresAt']) is int and
         plan['createdAt'] < plan['expiresAt'] <= plan['createdAt'] + 3600, '批次有效期不符')
    need(isinstance(plan['operations'], list) and 1 <= len(plan['operations']) <= 7, '操作清單不符')
    ids, stages, seen_services = set(), set(), set()
    for op in plan['operations']:
        exact(op, 'id service kind requestSha256')
        need(isinstance(op['id'], str) and op['id'] not in ids and 1 <= len(op['id']) <= 64, '操作ID不符')
        ids.add(op['id']); evidence(op['requestSha256'])
        need(op['service'] in ('mcp', *release_roles()), '服務範圍不符')
        if op['service'] == 'mcp':
            need(op['kind'] in ('stage', 'promote') and op['kind'] not in stages, 'MCP操作重複或不符')
            if op['kind'] == 'promote':
                need('stage' in stages, '未建立並驗收候選不能切流量')
            stages.add(op['kind'])
        else:
            need(op['kind'] == 'replace' and op['service'] not in seen_services, 'AWS操作重複或不符')
            seen_services.add(op['service'])
    need(not stages or stages == {'stage', 'promote'}, 'MCP批次必須包含候選與上線，不能稱半批完成')


def release_roles():
    return ('api', 'hold-expiry', 'payment-reconcile', 'lifecycle-worker', 'try-on-worker')


class Drill:
    def __init__(self, store):
        need(type(store) is MemoryStore, '只接受離線記憶體沙盒；禁止接雲端Store')
        self.store = store

    def prepare(self, plan, now):
        validate_plan(plan)
        fresh(plan['createdAt'], now)
        need(now < plan['expiresAt'], '批次過期')
        state, rev = self.store.read()
        need(state.get('authority') == 'github' and state.get('enabled') is True and
             state.get('macPublisherEnabled') is False and state['active'] is None and
             not state['published'].get('recoveryRequired'), '已有發布或恢復工作')
        need(digest(state['published']) == plan['baselineSha256'], '正式基準改變')
        ticket = digest(plan)
        state['active'] = {'phase': 'offline-services-prepared', 'ticket': ticket,
                           'plan': copy.deepcopy(plan), 'publishedBefore': copy.deepcopy(state['published']),
                           'index': 0, 'results': []}
        self.store.write(rev, state)
        return ticket

    def active(self, ticket):
        state, rev = self.store.read()
        a = state['active']
        need(a and a['ticket'] == ticket and digest(a['plan']) == ticket, '批次不符或被修改')
        need(state['published'] == a['publishedBefore'], '正式紀錄已變')
        return state, rev, a

    def request_once(self, ticket, approval, request, now, send):
        state, rev, a = self.active(ticket)
        need(a['phase'] in ('offline-services-prepared', 'offline-next-operation'), '禁止重送或跳過驗收')
        need(now < a['plan']['expiresAt'], '批次過期')
        # Tests provide an explicit simulated user approval; this is NOT real auth.
        exact(approval, 'ticket actor expiresAt confirmed')
        need(approval['ticket'] == ticket and approval['actor'] == 'jessicaKY' and
             approval['confirmed'] is True and type(approval['expiresAt']) is int and
             now < approval['expiresAt'] <= a['plan']['expiresAt'], '缺少確切批次批准')
        op = a['plan']['operations'][a['index']]
        need(digest(request) == op['requestSha256'], '批准後成品或操作被換掉')
        a['phase'] = 'offline-operation-requested'
        a['requestedAt'] = now
        a['operation'] = copy.deepcopy(op)
        self.store.write(rev, state)  # Persist intent first; CAS failure means no call.
        result_id = send(copy.deepcopy(request))  # injected fake, tests only
        need(isinstance(result_id, str) and 0 < len(result_id) <= 256, '操作ID不明；不可重送')
        state, rev, a = self.active(ticket)
        need(a['phase'] == 'offline-operation-requested' and a['operation'] == op, '送出後鎖改變')
        a.update(phase='offline-operation-sent', resultId=result_id)
        self.store.write(rev, state)

    def observe(self, ticket, result_id, status):
        state, rev, a = self.active(ticket)
        need(a['phase'] == 'offline-operation-sent' and a['resultId'] == result_id, '結果ID不符')
        need(status in ('pending', 'success', 'failed'), '未知操作結果')
        if status == 'pending':
            return
        a['phase'] = 'offline-awaiting-evidence' if status == 'success' else 'offline-recovery-required'
        if status == 'failed':
            state['published']['recoveryRequired'] = True
        self.store.write(rev, state)

    def accept(self, ticket, proof, now):
        state, rev, a = self.active(ticket)
        need(a['phase'] == 'offline-awaiting-evidence', '操作未完成')
        exact(proof, 'ticket operationId resultId requestSha256 checkedAt passed reportSha256')
        op = a['operation']
        need(proof['ticket'] == ticket and proof['operationId'] == op['id'] and
             proof['resultId'] == a['resultId'] and proof['requestSha256'] == op['requestSha256'],
             '驗收證據版本不符')
        fresh(proof['checkedAt'], now)
        need(proof['checkedAt'] >= a['requestedAt'], '不得沿用本次操作之前的部署驗收')
        evidence(proof['reportSha256'])
        need(type(proof['passed']) is bool, '驗收結果不符')
        if not proof['passed']:
            a['phase'] = 'offline-recovery-required'
            state['published']['recoveryRequired'] = True
        else:
            a['results'].append(copy.deepcopy(proof))
            a['index'] += 1
            a['phase'] = ('offline-awaiting-completion' if a['index'] == len(a['plan']['operations'])
                          else 'offline-next-operation')
        self.store.write(rev, state)

    def complete(self, ticket, acceptance, now):
        state, rev, a = self.active(ticket)
        need(a['phase'] == 'offline-awaiting-completion', '尚未完成全部必要驗收')
        exact(acceptance, 'ticket checkedAt entries sourceArchive artifactArchive compatibilityEvidence '
                          'unchangedBusinessEvidence resumeEvidence')
        need(acceptance['ticket'] == ticket, '總驗收批次不符')
        fresh(acceptance['checkedAt'], now)
        need(acceptance['checkedAt'] >= max(p['checkedAt'] for p in a['results']), '總驗收早於服務驗收')
        for key in ('sourceArchive', 'artifactArchive', 'compatibilityEvidence',
                    'unchangedBusinessEvidence', 'resumeEvidence'):
            evidence(acceptance[key])
        origins = ('https://www.jessicakylin.com', 'https://kinu-tabi.vercel.app',
                   'https://43.213.13.28', 'http://127.0.0.1:5173')
        need(set(acceptance['entries']) == set(origins), '入口證據不全')
        for origin, item in acceptance['entries'].items():
            exact(item, 'passed testedThisRun reportSha256')
            evidence(item['reportSha256'])
            need(item['passed'] is True and type(item['testedThisRun']) is bool and
                 (item['testedThisRun'] or origin == origins[-1]), '入口未驗收或沿用範圍不符')
        record = {'mode': 'offline-drill-not-production', 'ticket': ticket, 'plan': a['plan'],
                  'results': a['results'], 'acceptance': copy.deepcopy(acceptance), 'completedAt': now}
        state.setdefault('offlineServiceHistory', []).append(record)
        state['active'] = None
        # The real implementation must atomically archive records and update the
        # actual per-service published identity. This drill never edits production IDs.
        self.store.write(rev, state, record)
        return record
