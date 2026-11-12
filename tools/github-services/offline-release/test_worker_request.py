import copy
import json
import unittest
from unittest.mock import Mock
from common import Stop,digest
import worker_request as wr
from worker_bootstrap import compile_plan
from service_controller import validate
from provider_adapter import ProviderDriver
from test_worker_bootstrap import fixture


def batch_fixture(resume=False):
    _,plan=fixture();c=compile_plan(plan,200)
    op={'id':'worker-bootstrap','service':'worker-group','kind':'bootstrap',
        'candidate':{'images':{r:i['candidateImage'] for r,i in plan['services'].items()}},
        'previous':{'images':{r:i['previousImage'] for r,i in plan['services'].items()}},
        'configurationSha256':digest(c['services'])}
    last=dict(op,id='worker-resume',kind='resume')
    pub={'sourceCommit':'d'*40}
    batch={'version':1,'sourceCommit':plan['sourceCommit'],'baselineSha256':digest(pub),
        'createdAt':100,'expiresAt':300,'operations':[op,last],
        'evidence':{k:'a'*64 for k in ('ci','quota','archives','compatibility')}}
    ticket=digest(batch);selected=last if resume else op
    accepted={'ticket':digest(plan),'sourceCommit':plan['sourceCommit'],'passed':True,'reportSha256':'b'*64} if resume else None
    value=wr.context(selected,plan,ticket,accepted,200)
    active={'phase':'services-requested','ticket':ticket,'plan':batch,'publishedBefore':pub,
        'index':1 if resume else 0,'operation':selected,'hostContext':value,'requestSha256':digest(wr.request(value)),
        'requestedAt':195,'results':[{'operationId':op['id'],'evidence':'c'*64}] if resume else []}
    state={'authority':'github','enabled':True,'macPublisherEnabled':False,'published':pub,'active':active}
    return state,value,selected,plan


class WorkerRequestTests(unittest.TestCase):
    def test_exact_context_binds_same_global_lock_and_host_plan(self):
        state,value,_,_=batch_fixture()
        self.assertEqual(wr.verify(state,value,digest(value),200),value)
        state['active']['phase']='services-sent'
        self.assertEqual(wr.verify(state,value,digest(value),200),value)

    def test_wrong_ticket_plan_or_phase_blocks(self):
        for mutation in ('context','operation','phase','published','expired'):
            state,value,op,plan=batch_fixture()
            if mutation=='context':state['active']['hostContext']=dict(value,kind='resume')
            if mutation=='operation':state['active']['operation']=dict(op,id='other')
            if mutation=='phase':state['active']['phase']='services-next'
            if mutation=='published':state['published']={'sourceCommit':'c'*40}
            if mutation=='expired':state['active']['plan']['expiresAt']=190
            with self.subTest(mutation=mutation),self.assertRaises(Stop):wr.verify(state,value,digest(value),200)

    def test_resume_requires_preceding_operations_and_acceptance(self):
        state,value,_,_=batch_fixture(True)
        wr.verify(state,value,digest(value),200)
        state['active']['results']=[]
        with self.assertRaises(Stop):wr.verify(state,value,digest(value),200)

    def test_group_order_cannot_resume_first_or_mix_replacements(self):
        state,_,_,_=batch_fixture()
        batch=state['active']['plan'];batch['operations'].reverse()
        with self.assertRaises(Stop):validate(batch,200)

    def test_provider_uses_fixed_ssm_and_validates_saved_result(self):
        state,value,op,plan=batch_fixture()
        io=Mock();io.worker_context.return_value=value
        evidence=Mock();evidence.put.return_value='e'*64
        driver=ProviderDriver({op['id']:{'intentSha256':digest(op),'bootstrapPlan':plan}},io,evidence,plan['sourceCommit'],'f'*64)
        request=driver.prepare(op,200,state['active']['ticket'])
        self.assertEqual(request,wr.request(value))
        self.assertEqual(driver.host_context(op,request,state['active']['ticket']),value)
        cid='01234567-1234-1234-1234-123456789abc'
        host={'requestTicket':digest(value),'ticket':digest(plan),'kind':'bootstrap',
            'services':{r:{'imageId':i,'pausedClaims':True,'activeWork':0,'uncertainWork':0,
                'configurationVerified':True} for r,i in op['candidate']['images'].items()}}
        io.get_ssm.return_value={'CommandId':cid,'InstanceId':'i-0822339ee16c1a738','DocumentName':'KinuPublishApprovedService',
            'PluginName':'publishApproved','Status':'Success','ResponseCode':0,'StandardOutputContent':json.dumps(host)}
        self.assertEqual(driver.acceptance(op,cid,state['active']['ticket'],210),'e'*64)
        host['services']['hold-expiry']['pausedClaims']=False
        io.get_ssm.return_value['StandardOutputContent']=json.dumps(host)
        with self.assertRaises(Stop):driver.acceptance(op,cid,state['active']['ticket'],210)


if __name__=='__main__':unittest.main()
