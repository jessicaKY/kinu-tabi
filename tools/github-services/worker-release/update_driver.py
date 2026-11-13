"""One Worker update operation; receipt identity and provider command ID are independently checked."""
import json
from common import need,digest
from evidence_store import receipt
import update_plan,update_request,ssm_contract

class UpdateDriver:
    requires_worker_update_context = True
    def __init__(self,plan,aws,evidence,source,collector):
        self.plan,self.aws,self.evidence,self.source,self.collector=plan,aws,evidence,source,collector
    def prepare(self,op,now,ticket):
        self.context=update_request.context(op,self.plan,ticket,now)
        return update_request.request(self.context)
    def host_context(self,op,request,ticket):
        need(self.context['batchTicket']==ticket and self.context['operationId']==op['id'] and
             request==update_request.request(self.context),'Worker update context changed')
        return self.context
    def send(self,op,request):return self.aws.send_ssm(request)['Command']['CommandId']
    def inspect(self,op,result_id):return ssm_contract.invocation_status(self.aws.get_ssm(result_id),result_id)['status']
    def acceptance(self,op,result_id,ticket,now):
        invocation=self.aws.get_ssm(result_id)
        need(ssm_contract.invocation_status(invocation,result_id)['status']=='success','Worker update command incomplete')
        raw=invocation.get('StandardOutputContent','');need(isinstance(raw,str) and len(raw)<20000,'Invalid Worker update receipt')
        r=json.loads(raw)
        expected=dict(update_plan.expected(self.plan),requestTicket=digest(self.context),batchTicket=ticket)
        need(set(r)==set(expected)|{'checkedAt'} and all(r[k]==v for k,v in expected.items()) and
             type(r['checkedAt']) is int and self.plan['createdAt']<=r['checkedAt']<=now and now-r['checkedAt']<=300,
             'Worker update host receipt does not match this operation')
        return self.evidence.put(receipt('operation',digest(op),self.source,now,self.collector,
            {'ticket':ticket,'resultId':result_id,'identity':op['candidate'],
             'configurationSha256':op['configurationSha256'],'passed':True}))
