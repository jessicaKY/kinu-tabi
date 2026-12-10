"""Single fixed SSM migration with exact typed receipt and no automatic retries."""
import json
from common import need, digest
from evidence_store import receipt
import cohost_plan
import cohost_request
import ssm_contract


class CohostDriver:
    requires_cohost_context = True

    def __init__(self, plan, aws, evidence, source, collector):
        self.plan, self.aws, self.evidence = plan, aws, evidence
        self.source, self.collector = source, collector

    def prepare(self, op, now, ticket):
        self.context = cohost_request.context(op, self.plan, ticket, now)
        return cohost_request.request(self.context)

    def host_context(self, op, request, ticket):
        need(self.context['batchTicket'] == ticket and self.context['operationId'] == op['id'] and
             request == cohost_request.request(self.context), 'Cohost context changed')
        return self.context

    def send(self, op, request):
        return self.aws.send_ssm(request)['Command']['CommandId']

    def inspect(self, op, result_id):
        return ssm_contract.invocation_status(self.aws.get_ssm(result_id), result_id)['status']

    def acceptance(self, op, result_id, ticket, now):
        invocation = self.aws.get_ssm(result_id)
        need(ssm_contract.invocation_status(invocation, result_id)['status'] == 'success',
             'Cohost command incomplete')
        raw = invocation.get('StandardOutputContent', '')
        need(isinstance(raw, str) and len(raw) < 20000, 'Invalid cohost receipt')
        result = json.loads(raw)
        need(isinstance(result, dict) and result.get('requestTicket') == digest(self.context) and
             result.get('batchTicket') == ticket and type(result.get('checkedAt')) is int and
             self.plan['createdAt'] <= result['checkedAt'] <= now and now - result['checkedAt'] <= 300,
             'Cohost receipt is stale or belongs to another operation')
        proof = {k: v for k, v in result.items() if k not in ('requestTicket', 'batchTicket', 'checkedAt')}
        cohost_plan.validate_result(self.plan, proof)
        need(proof['identity'] == op['candidate'] and
             proof['configurationSha256'] == op['configurationSha256'], 'Cohost target receipt changed')
        # The owner/off-host encrypted backup restoration belongs to final evidence.
        return self.evidence.put(receipt('operation', digest(op), self.source, now, self.collector,
            {'ticket': ticket, 'resultId': result_id, 'identity': op['candidate'],
             'configurationSha256': op['configurationSha256'], 'passed': True}))
