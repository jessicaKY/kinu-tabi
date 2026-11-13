"""One API operation; receipt identity and provider command ID are independently checked."""
import json
from common import need,digest
from evidence_store import receipt
import api_plan,api_request,ssm_contract

class ApiDriver:
    requires_api_host_context = True
    def __init__(self,plan,aws,evidence,source,collector):
        self.plan,self.aws,self.evidence,self.source,self.collector=plan,aws,evidence,source,collector
    def prepare(self,op,now,ticket):
        self.context=api_request.context(op,self.plan,ticket,now)
        return api_request.request(self.context)
    def host_context(self,op,request,ticket):
        need(self.context['batchTicket']==ticket and self.context['operationId']==op['id'] and
             request==api_request.request(self.context),'API context changed')
        return self.context
    def send(self,op,request):return self.aws.send_ssm(request)['Command']['CommandId']
    def inspect(self,op,result_id):return ssm_contract.invocation_status(self.aws.get_ssm(result_id),result_id)['status']
    def acceptance(self,op,result_id,ticket,now):
        invocation=self.aws.get_ssm(result_id)
        need(ssm_contract.invocation_status(invocation,result_id)['status']=='success','API command incomplete')
        raw=invocation.get('StandardOutputContent','');need(isinstance(raw,str) and len(raw)<20000,'Invalid API receipt')
        r=json.loads(raw)
        expected={'requestTicket':digest(self.context),'batchTicket':ticket,'imageId':self.plan['candidate']['imageId'],
            'configurationSha256':op['configurationSha256'],'schema':'0019_image_edits','healthy':True,
            'otherServicesUnchanged':True,'markerSha256':self.plan['candidate']['markerSha256']}
        need(set(r)==set(expected)|{'checkedAt'} and all(r[k]==v for k,v in expected.items()) and
             type(r['checkedAt']) is int and self.plan['createdAt']<=r['checkedAt']<=now and now-r['checkedAt']<=300,
             'API host receipt does not match this operation')
        return self.evidence.put(receipt('operation',digest(op),self.source,now,self.collector,
            {'ticket':ticket,'resultId':result_id,'identity':op['candidate'],
             'configurationSha256':op['configurationSha256'],'passed':True}))
