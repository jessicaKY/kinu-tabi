"""API request bound to the same GitHub transaction and fixed SSM document."""
from common import need,exact,digest,sha
import api_plan
import ssm_contract

def context(op,plan,batch_ticket,now):
    need(sha(batch_ticket) and op==api_plan.operation(plan,now),'API operation mismatch')
    return {'version':1,'service':'api','batchTicket':batch_ticket,'operationId':op['id'],'apiPlan':plan}

def request(value):return ssm_contract.runtime_request_preview(digest(value),ssm_contract.RUNTIME_DOCUMENT_SHA)

def verify(state,value,ticket,now):
    exact(value,'version service batchTicket operationId apiPlan')
    a=state.get('active') or {}
    need(value['version']==1 and value['service']=='api' and sha(ticket) and digest(value)==ticket and
         state.get('authority')=='github' and state.get('enabled') is True and state.get('macPublisherEnabled') is False and
         not state['published'].get('recoveryRequired') and a.get('phase') in ('services-requested','services-sent') and
         a.get('ticket')==value['batchTicket'] and digest(a['plan'])==a['ticket'] and
         a['publishedBefore']==state['published'] and a.get('hostContext')==value and
         a['plan']['sourceCommit']==value['apiPlan']['sourceCommit'] and a['plan']['expiresAt']>now and
         a['plan']['expiresAt']==value['apiPlan']['expiresAt'],'API request lacks current shared authority')
    from service_controller import validate
    validate(a['plan'],now)
    op=api_plan.operation(value['apiPlan'],now)
    need(a['index']==0 and a['results']==[] and a['plan']['operations']==[op] and a['operation']==op and
         a['requestSha256']==digest(request(value)) and context(op,value['apiPlan'],a['ticket'],now)==value,
         'API request is not the exact current operation')
    return value
