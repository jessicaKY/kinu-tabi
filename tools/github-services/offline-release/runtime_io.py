"""Compose the fixed transports and verify durable receipts before worker resume.

No credentials are discovered here. A runner supplies short-lived issuers and
the same authoritative store used by the controller.
"""
import copy
from common import need, digest


class ServiceIO:
    def __init__(self, google, aws, store, evidence, operation_collector):
        self.google, self.aws, self.store = google, aws, store
        self.evidence, self.operation_collector = evidence, operation_collector

    def observe_mcp(self): return self.google.observe_mcp()
    def verify_registry_image(self,image):return self.google.verify_registry_image(image)
    def probe_mcp(self, compiled, now): return self.google.probe_mcp(compiled, now)
    def patch_mcp(self, request): return self.google.patch_mcp(request)
    def get_mcp_operation(self, result_id): return self.google.get_mcp_operation(result_id)
    def send_ssm(self, request): return self.aws.send_ssm(request)
    def get_ssm(self, result_id): return self.aws.get_ssm(result_id)

    def active(self):
        state, _ = self.store.read()
        a = state.get('active') or {}
        need(state.get('authority') == 'github' and state.get('enabled') is True and
             state.get('macPublisherEnabled') is False and not state['published'].get('recoveryRequired') and
             digest(a['plan']) == a['ticket'] and a['publishedBefore'] == state['published'],
             'Shared service transaction unavailable or changed')
        return a

    def worker_context(self, ticket, operation_id):
        a = self.active()
        need(a['ticket'] == ticket and a['operation']['id'] == operation_id and
             a['phase'] == 'services-sent', 'Worker receipt belongs to another operation')
        context = a['hostContext']
        need(context['batchTicket'] == ticket and context['operationId'] == operation_id,
             'Worker context changed')
        return copy.deepcopy(context)

    def bootstrap_acceptance(self, op, ctx, now):
        a = self.active()
        operations = a['plan']['operations']
        need(op['service'] == 'worker-group' and op['kind'] == 'resume' and
             a['phase'] == 'services-next' and a['index'] == len(operations) - 1 and
             operations[a['index']] == op and len(a['results']) == a['index'] and
             a['plan']['expiresAt'] > now, 'Cannot resume before all preceding operations pass')
        checked = []
        for prior, result in zip(operations[:-1], a['results']):
            need(prior['id'] == result['operationId'], 'Pre-resume operation order changed')
            key = result['evidence']
            record = self.evidence.get(key)
            need(record['collectorSha256'] == self.operation_collector,
                 'Pre-resume evidence collector not trusted')
            facts = self.evidence.verify(key, kind='operation', subject=digest(prior),
                source_commit=a['plan']['sourceCommit'], now=now,
                since=result['checkedAt'], max_age=3600)
            need(facts['passed'] is True and facts['ticket'] == a['ticket'] and
                 facts['identity'] == prior['candidate'] and
                 facts['configurationSha256'] == prior['configurationSha256'],
                 'Prior operation acceptance differs from this batch')
            checked.append({'operationId': prior['id'], 'evidence': key})
        # Every MCP promotion gets a fresh platform read immediately before resume.
        # It is a version/traffic check; unchanged business functions are not rerun.
        for prior in operations[:-1]:
            if prior['service'] == 'mcp' and prior['kind'] == 'promote':
                import mcp_plan
                snapshot = self.observe_mcp()
                mcp_plan.stable(snapshot)
                need(digest(mcp_plan.protected(snapshot)) == prior['configurationSha256'] and
                     snapshot['template']['containers'][0]['image'] == prior['candidate']['image'] and
                     snapshot['latestReadyRevision'].endswith('/' + prior['candidate']['revision']) and
                     not snapshot.get('reconciling') and
                     all(row.get('percent', 0) == 0 or row['revision'] == prior['candidate']['revision']
                         for row in snapshot['trafficStatuses']) and
                     sum(row.get('percent', 0) for row in snapshot['trafficStatuses']) == 100,
                     'MCP drifted after promotion acceptance')
        report = {'batchTicket': a['ticket'], 'operations': checked, 'checkedAt': now}
        return {'ticket': digest(ctx['bootstrapPlan']), 'sourceCommit': a['plan']['sourceCommit'],
                'passed': True, 'reportSha256': digest(report)}
