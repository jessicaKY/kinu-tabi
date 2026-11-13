"""Bind bootstrap/resume host context to the existing multi-service shared lock."""
from common import need,exact,digest,sha
from worker_bootstrap import compile_plan
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'aws-preparation'))
import ssm_contract

DOC_SHA=ssm_contract.RUNTIME_DOCUMENT_SHA


def context(op,plan,batch_ticket,acceptance,now):
    compiled=compile_plan(plan,now)
    need(sha(batch_ticket) and op['service']=='worker-group' and op['kind'] in ('bootstrap','resume'),
         'Unexpected grouped worker operation')
    need(op['candidate']=={'images':{r:i['candidateImage'] for r,i in plan['services'].items()}} and
         op['previous']=={'images':{r:i['previousImage'] for r,i in plan['services'].items()}} and
         op['configurationSha256']==digest(compiled['services']),'Worker operation differs from reviewed plan')
    if op['kind']=='bootstrap':need(acceptance is None,'Bootstrap cannot carry premature acceptance')
    else:
        exact(acceptance,'ticket sourceCommit passed reportSha256')
        need(acceptance['ticket']==compiled['ticket'] and acceptance['sourceCommit']==plan['sourceCommit'] and
             acceptance['passed'] is True and sha(acceptance['reportSha256']),'Missing pre-resume acceptance')
    return {'version':1,'batchTicket':batch_ticket,'operationId':op['id'],'kind':op['kind'],
            'bootstrapPlan':plan,'acceptance':acceptance}


def request(value):return ssm_contract.runtime_request_preview(digest(value),DOC_SHA)


def verify(remote,value,ssm_ticket,now):
    if value.get('kind')=='update':
        import update_request
        return update_request.verify(remote,value,ssm_ticket,now)
    exact(value,'version batchTicket operationId kind bootstrapPlan acceptance')
    active=remote.get('active') or {}
    need(value['version']==1 and sha(ssm_ticket) and digest(value)==ssm_ticket and
         remote.get('authority')=='github' and remote.get('enabled') is True and remote.get('macPublisherEnabled') is False and
         not remote['published'].get('recoveryRequired') and active.get('phase') in ('services-requested','services-sent') and
         active.get('ticket')==value['batchTicket'] and digest(active['plan'])==active['ticket'] and
         active['publishedBefore']==remote['published'] and active.get('hostContext')==value and
         active['plan']['sourceCommit']==value['bootstrapPlan']['sourceCommit'] and
         active['plan']['expiresAt']>now,'Worker request lacks current shared batch authority')
    from service_controller import validate
    validate(active['plan'],now)
    op=active['plan']['operations'][active['index']]
    need(active['operation']==op and op['id']==value['operationId'] and op['kind']==value['kind'] and
         active['requestSha256']==digest(request(value)) and
         context(op,value['bootstrapPlan'],value['batchTicket'],value['acceptance'],now)==value,
         'Worker request context is not the exact active operation')
    if value['kind']=='resume':
        need(active['index']==len(active['plan']['operations'])-1 and len(active['results'])==active['index'],
             'Cannot resume before all preceding cloud operations pass')
    return value
