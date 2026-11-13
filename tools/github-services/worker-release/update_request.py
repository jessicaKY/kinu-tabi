"""Bind routine worker updates to the existing shared GitHub/SSM authority."""
from common import need,exact,digest,sha
import update_plan,ssm_contract

def context(op,p,ticket,now):
    need(sha(ticket) and op==update_plan.operation(p,now),'Worker update intent mismatch')
    return {'version':1,'kind':'update','batchTicket':ticket,'operationId':op['id'],'updatePlan':p}
def request(v):return ssm_contract.runtime_request_preview(digest(v),ssm_contract.RUNTIME_DOCUMENT_SHA)
def verify(state,v,ticket,now):
    exact(v,'version kind batchTicket operationId updatePlan');a=state.get('active') or {}
    need(v['version']==1 and v['kind']=='update' and sha(ticket) and digest(v)==ticket and
         state.get('authority')=='github' and state.get('enabled') is True and state.get('macPublisherEnabled') is False and
         not state['published'].get('recoveryRequired') and a.get('phase') in ('services-requested','services-sent') and
         a.get('ticket')==v['batchTicket'] and digest(a['plan'])==a['ticket'] and
         a['publishedBefore']==state['published'] and a.get('hostContext')==v and
         a['plan']['sourceCommit']==v['updatePlan']['sourceCommit'] and
         a['plan']['expiresAt']==v['updatePlan']['expiresAt']>now,'Worker update lacks current authority')
    from service_controller import validate
    validate(a['plan'],now);op=update_plan.operation(v['updatePlan'],now)
    need(a['index']==0 and a['results']==[] and a['plan']['operations']==[op] and a['operation']==op and
         a['requestSha256']==digest(request(v)) and context(op,v['updatePlan'],a['ticket'],now)==v,
         'Worker update is not the exact active operation')
    return v
