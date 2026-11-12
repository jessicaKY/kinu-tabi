"""Controller -> fixed provider adapter -> durable context/receipts, local only."""
import copy
import json
import tempfile
import unittest
from common import Stop, digest
from evidence_store import EvidenceStore, receipt
from service_controller import Controller, subject
from provider_adapter import ProviderDriver
from runtime_io import ServiceIO
from shared_store import SharedStore
from test_integration import FakeGit
from test_worker_bootstrap import fixture
from worker_bootstrap import compile_plan
import worker_request
import ssm_contract


class Host:
    def __init__(self, store):
        self.store=store;self.calls=[];self.responses={};self.corrupt=False;self.lose=False
    def send_ssm(self, request):
        a=self.store.read()[0]['active'];v=a['hostContext']
        worker_request.verify(self.store.read()[0],v,request['Parameters']['Ticket'][0],200)
        command='00000000-1111-2222-3333-'+str(len(self.calls)+1).zfill(12)
        self.calls.append(copy.deepcopy(request))
        result={'ticket':digest(v['bootstrapPlan']),'requestTicket':digest(v),'kind':v['kind'],
                'services':{r:{'imageId':i['candidateImage'],'running':True,'pausedClaims':v['kind']=='bootstrap',
                    'activeWork':0,'uncertainWork':0,'configurationVerified':True}
                    for r,i in v['bootstrapPlan']['services'].items()}}
        if self.corrupt: result['requestTicket']='f'*64
        self.responses[command]={'CommandId':command,'InstanceId':ssm_contract.INSTANCE,
            'DocumentName':ssm_contract.DOCUMENT,'PluginName':'publishApproved','Status':'Success',
            'ResponseCode':0,'StandardOutputContent':json.dumps(result)}
        if self.lose:raise TimeoutError('Synthetic response loss')
        return {'Command':{'CommandId':command}}
    def get_ssm(self, command):return self.responses[command]


class Tests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory();self.addCleanup(self.directory.cleanup)
        self.e=EvidenceStore(self.directory.name);self.collector='a'*64
        _,b=fixture();self.bootstrap=b;c=compile_plan(b,150)
        ops=[{'id':kind,'service':'worker-group','kind':kind,
            'candidate':{'images':{r:i['candidateImage'] for r,i in b['services'].items()}},
            'previous':{'images':{r:i['previousImage'] for r,i in b['services'].items()}},
            'configurationSha256':digest(c['services'])} for kind in ('bootstrap','resume')]
        published={'sourceCommit':'c'*40,'recoveryRequired':False}
        self.store=SharedStore(FakeGit({'authority':'github','enabled':True,'macPublisherEnabled':False,
                                     'published':published,'active':None}))
        p={'version':1,'sourceCommit':b['sourceCommit'],'baselineSha256':digest(published),
           'createdAt':100,'expiresAt':300,'operations':ops,'evidence':{}}
        facts={'ci':{'sourceCommit':p['sourceCommit'],'conclusion':'success','runId':123,'attempt':1},
            'quota':{'withinBudget':True,'paidOverageAllowed':False},
            'archives':{'subject':subject(p),'candidateSaved':True,'previousSaved':True,
                        'restoreVerified':True,'sensitiveReviewPassed':True},
            'compatibility':{'schema':'0019_image_edits','changesDatabase':False,
                             'backwardCompatible':True,'order':[x['id'] for x in ops]}}
        p['evidence']={k:self.e.put(receipt(k,subject(p),p['sourceCommit'],150,self.collector,v)) for k,v in facts.items()}
        self.host=Host(self.store);self.io=ServiceIO(None,self.host,self.store,self.e,self.collector)
        self.contexts={op['id']:{'intentSha256':digest(op),'bootstrapPlan':b} for op in ops}
        self.driver=ProviderDriver(self.contexts,self.io,self.e,p['sourceCommit'],self.collector)
        self.controller=Controller(self.store,self.e,self.driver,{k:self.collector for k in (*facts,'operation','final')})
        self.ticket=self.controller.prepare(p,150)
        self.approval={'ticket':self.ticket,'actor':'jessicaKY','confirmed':True,'expiresAt':290}

    def stage(self):
        self.controller.dispatch(self.ticket,self.approval,200)
        self.assertEqual(self.controller.inspect(self.ticket,210),'services-next')

    def test_both_commands_use_same_global_lock_and_persisted_context(self):
        self.stage()
        # The next adapter is a fresh instance, not the one that sent bootstrap.
        self.controller.driver=ProviderDriver(self.contexts,self.io,self.e,self.bootstrap['sourceCommit'],self.collector)
        self.controller.dispatch(self.ticket,self.approval,220)
        self.assertEqual(self.controller.inspect(self.ticket,230),'services-awaiting-completion')
        self.assertEqual(len(self.host.calls),2)
        state=self.store.read()[0]
        self.assertEqual(state['active']['ticket'],self.ticket)
        self.assertEqual(state['published']['sourceCommit'],'c'*40)
        self.assertIsNotNone(state['active'])  # no completion without final acceptance

    def test_wrong_host_result_cannot_advance_or_resume(self):
        self.host.corrupt=True
        self.controller.dispatch(self.ticket,self.approval,200)
        with self.assertRaises(Stop):self.controller.inspect(self.ticket,210)
        self.assertEqual(self.store.read()[0]['active']['index'],0)
        self.assertEqual(len(self.host.calls),1)

    def test_missing_prior_receipt_blocks_resume(self):
        self.stage();state,rev=self.store.read()
        state['active']['results'][0]['evidence']='f'*64;self.store.write(rev,state)
        with self.assertRaises(FileNotFoundError):self.controller.dispatch(self.ticket,self.approval,220)
        self.assertEqual(len(self.host.calls),1)

    def test_stale_or_wrong_collector_blocks_resume(self):
        self.stage();self.io.operation_collector='f'*64
        with self.assertRaises(Stop):self.controller.dispatch(self.ticket,self.approval,220)
        self.assertEqual(len(self.host.calls),1)

    def test_lost_send_response_never_retries(self):
        self.host.lose=True
        with self.assertRaises(TimeoutError):self.controller.dispatch(self.ticket,self.approval,200)
        with self.assertRaises(Stop):self.controller.dispatch(self.ticket,self.approval,201)
        self.assertEqual(len(self.host.calls),1)
        self.assertEqual(self.store.read()[0]['active']['phase'],'services-requested')

if __name__=='__main__':unittest.main()
