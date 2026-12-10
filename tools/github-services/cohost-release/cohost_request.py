"""Bind exactly one cohost migration to the existing shared GitHub/SSM ticket."""
from common import need, exact, digest, sha
import cohost_plan
import ssm_contract


def context(op, p, ticket, now):
    need(sha(ticket) and op == cohost_plan.operation(p, now), 'Cohost intent mismatch')
    return {'version': 1, 'kind': cohost_plan.KIND, 'service': cohost_plan.SERVICE,
            'batchTicket': ticket, 'operationId': op['id'], 'cohostPlan': p}


def request(value):
    return ssm_contract.runtime_request_preview(digest(value), ssm_contract.RUNTIME_DOCUMENT_SHA)


def verify(state, value, ticket, now):
    exact(value, 'version kind service batchTicket operationId cohostPlan')
    active = state.get('active') or {}
    need(value['version'] == 1 and value['kind'] == cohost_plan.KIND and
         value['service'] == cohost_plan.SERVICE and sha(ticket) and digest(value) == ticket and
         state.get('authority') == 'github' and state.get('enabled') is True and
         state.get('macPublisherEnabled') is False and not state['published'].get('recoveryRequired') and
         active.get('phase') in ('services-requested', 'services-sent') and
         active.get('ticket') == value['batchTicket'] and digest(active['plan']) == active['ticket'] and
         active['publishedBefore'] == state['published'] and active.get('hostContext') == value and
         active['plan']['sourceCommit'] == value['cohostPlan']['sourceCommit'] and
         active['plan']['createdAt'] == value['cohostPlan']['createdAt'] and
         active['plan']['expiresAt'] == value['cohostPlan']['expiresAt'] > now,
         'Cohost request lacks current shared authority')
    from service_controller import validate
    validate(active['plan'], now)
    op = cohost_plan.operation(value['cohostPlan'], now)
    need(active['index'] == 0 and active['results'] == [] and active['plan']['operations'] == [op] and
         active['operation'] == op and active['requestSha256'] == digest(request(value)) and
         context(op, value['cohostPlan'], active['ticket'], now) == value,
         'Cohost migration is not the exact isolated current operation')
    return value
