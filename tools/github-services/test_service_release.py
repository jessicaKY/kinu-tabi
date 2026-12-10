import base64,copy,json
from pathlib import Path
import sys,unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).parent/'offline-release'))
import service_release as runner
from common import digest,Stop
from shared_store import PREFIX,STATE,blob_sha
from remote_evidence import MissingEvidence
from evidence_store import receipt
from test_integration import FakeGit,FakeProviders
from test_grouped_runtime import Host
from test_worker_bootstrap import fixture
from test_offline_release import mcp_fixture
from runtime_io import ServiceIO
from live_acceptance import facts_from_report
import mcp_plan

class API(FakeGit):
    def __call__(self,method,path,body):
        if method=='GET' and path==PREFIX+'git/ref/heads/main':return {'object':{'sha':'a'*40}}
        prefix=PREFIX+'contents/release-state/service-evidence/'
        if path.startswith(prefix):
            name=path.removeprefix(PREFIX+'contents/').split('?')[0]
            if method=='GET':
                ref=path.split('?ref=')[1]
                files=self.files if ref=='cd%2Fstate' else self.snapshots[ref]
                if name not in files:raise MissingEvidence()
                raw=files[name]
                return {'type':'file','path':name,'sha':blob_sha(raw),'encoding':'base64','content':base64.b64encode(raw).decode()}
            assert method=='PUT' and name not in self.files and 'sha' not in body
            raw=base64.b64decode(body['content']);self.advance(dict(self.files,**{name:raw}))
            return {'content':{'path':name,'sha':blob_sha(raw)},'commit':{'sha':self.head}}
        return super().__call__(method,path,body)

class Tests(unittest.TestCase):
    def setUp(self):
        _,b=fixture();p,s,_,_,_=mcp_fixture();self.snapshot=s
        self.config={'workers':{'plan':b},'mcp':{'image':p['image'],'baseline':{
            'snapshotSha256':digest(s),'protectedSha256':digest(mcp_plan.protected(s)),
            'image':s['template']['containers'][0]['image'],'revision':s['template']['revision']}},
            'compatibility':{'schema':'0019_image_edits','changesDatabase':False,'backwardCompatible':True,
            'order':['workers-bootstrap','mcp-stage','mcp-promote','workers-resume']}}
        self.api=API({'authority':'github','enabled':True,'macPublisherEnabled':False,
            'published':{'sourceCommit':'b'*40,'recoveryRequired':False},'active':None})
        self.run={'sourceCommit':'a'*40,'id':1,'quota':{}}
        self.env={'INPUT_CONFIRM':'true','INPUT_ACTION':'準備整套發布','INPUT_CI_RUN':'123','INPUT_CAPACITY':'{}'}
        self.patches=[patch.object(runner.collectors,'collect_installation',return_value=True),patch.object(runner.service_identity,'context',return_value=self.run),
            patch.object(runner.collectors,'collect_ci',return_value={'sourceCommit':'a'*40,'conclusion':'success','runId':123,'attempt':1}),
            patch.object(runner.collectors,'collect_quota',return_value={'withinBudget':True,'paidOverageAllowed':False}),
            patch.object(runner.collectors,'collect_archives',return_value={'candidateSaved':True,'previousSaved':True,'restoreVerified':True,'sensitiveReviewPassed':True})]
        for p in self.patches:p.start();self.addCleanup(p.stop)
        self.host=None;self.google=FakeProviders(s,None,None);self.final_calls=0
        self.google.verify_registry_image=lambda image: {'image':image,'present':True}

    def io(self,store,evidence,collector):
        if self.host is None:self.host=Host(store)
        return ServiceIO(self.google,self.host,store,evidence,collector)

    def finish(self,store,evidence,controller,ticket,config,env,clock):
        self.final_calls+=1
        manifest={'sourceCommit':'b'*40,'deployment':'dpl_synthetic','files':{'index.html':{}}}
        origins=['https://www.jessicakylin.com','https://kinu-tabi.vercel.app','https://43.213.13.28']
        report={'verificationVersion':2,'passed':True,'failures':[],'sourceCommit':'b'*40,'entries':[
            {'origin':origins[0],'mode':'full-artifact','buildFilesMatched':1,'apiHealthy':True,'routesVerified':['/looks']},
            {'origin':origins[1],'mode':'deployment-alias','deploymentMatched':True,'deployment':'dpl_synthetic'},
            {'origin':origins[2],'mode':'redirect-and-api','redirectVerified':True,'apiHealthy':True,'redirectPath':'/looks?cd-check=redirect'}]}
        facts=facts_from_report(report,manifest,{'synthetic':True})
        return evidence.put(receipt('final',ticket,'a'*40,int(clock()),controller.trusted['final'],facts)),report

    def call(self,**env):
        return runner.run(dict(self.env,**env),clock=lambda:200,api=self.api,config=self.config,
            policy={'synthetic':True},make_io=self.io,final_collect=self.finish,sleep=lambda s:self.fail('Unexpected pending'))

    def test_prepare_then_fresh_runner_executes_four_operations_and_one_final_acceptance(self):
        prepared=self.call();self.assertFalse(prepared['deployed']);self.assertIsNone(self.host)
        result=self.call(INPUT_ACTION='執行已核准批次',INPUT_TICKET=prepared['ticket'])
        self.assertTrue(result['completed']);self.assertFalse(result['humanAcceptanceConfirmed'])
        self.assertEqual(self.final_calls,1);self.assertEqual(len(self.host.calls),2);self.assertEqual(len(self.google.sends),2)
        self.assertIsNone(json.loads(self.api.files[STATE])['active'])

    def test_unavailable_registry_candidate_stops_before_any_worker_command(self):
        prepared=self.call()
        def unavailable(image):raise Stop('Synthetic missing registry image')
        self.google.verify_registry_image=unavailable
        with self.assertRaises(Stop):self.call(INPUT_ACTION='執行已核准批次',INPUT_TICKET=prepared['ticket'])
        self.assertEqual(self.host.calls,[]);self.assertEqual(self.google.sends,[])

    def test_second_prepare_cannot_take_existing_lock(self):
        self.call()
        with self.assertRaises(Stop):self.call()
        self.assertIsNone(self.host);self.assertEqual(self.google.sends,[])

    def test_lost_host_response_retains_lock_and_never_repeats_command(self):
        prepared=self.call()
        original=self.io
        def losing(*a):
            io=original(*a);self.host.lose=True;return io
        self.io=losing
        with self.assertRaises(TimeoutError):self.call(INPUT_ACTION='執行已核准批次',INPUT_TICKET=prepared['ticket'])
        with self.assertRaises(ValueError):self.call(INPUT_ACTION='執行已核准批次',INPUT_TICKET=prepared['ticket'])
        self.assertEqual(len(self.host.calls),1);self.assertEqual(self.final_calls,0)

    def test_inspect_prepared_batch_sends_nothing(self):
        prepared=self.call();result=self.call(INPUT_ACTION='查核既有批次',INPUT_TICKET=prepared['ticket'])
        self.assertEqual(result['commandsSent'],0);self.assertEqual(self.host.calls,[]);self.assertEqual(self.google.sends,[])

class ProfileTests(unittest.TestCase):
    def test_prepare_selects_profile_and_execution_uses_ticket(self):
        import update_runner,mcp_runner
        cfg={'releaseType':'selectable','releases':{k:{'releaseType':k,'frontendSource':'published-before'} for k in ('workers','mcp')}}
        run={'sourceCommit':'a'*40,'id':1,'quota':{}}
        api=API({'published':{},'active':None})
        with patch.object(runner.service_identity,'context',return_value=run),patch.object(mcp_runner,'run',return_value={'selected':'mcp'}) as m,patch.object(update_runner,'run',return_value={'selected':'workers'}) as w:
            result=runner.run({'INPUT_CONFIRM':'true','INPUT_ACTION':'準備整套發布','INPUT_TARGET':'mcp'},api=api,config=cfg,policy={'test':True})
            self.assertEqual(result,{'selected':'mcp'});w.assert_not_called()
            api=API({'published':{},'active':{'ticket':'f'*64,'plan':{'operations':[{'service':'mcp'}]}}})
            result=runner.run({'INPUT_CONFIRM':'true','INPUT_ACTION':'執行已核准批次','INPUT_TARGET':'workers','INPUT_TICKET':'f'*64},api=api,config=cfg,policy={'test':True})
            self.assertEqual(result,{'selected':'mcp'});w.assert_not_called()
            with self.assertRaises(ValueError):runner.run({'INPUT_CONFIRM':'true','INPUT_ACTION':'執行已核准批次','INPUT_TICKET':'e'*64},api=api,config=cfg,policy={'test':True})


def load_tests(loader,suite,pattern):
    sys.path.insert(0,str(Path(__file__).parent/'api-release'))
    suite.addTests(loader.loadTestsFromName('test_api_release'))
    suite.addTests(loader.loadTestsFromName('test_api_integration'))
    sys.path.insert(0,str(Path(__file__).parent/'worker-release'))
    suite.addTests(loader.loadTestsFromName('test_worker_update'))
    suite.addTests(loader.loadTestsFromName('test_update_integration'))
    sys.path.insert(0,str(Path(__file__).parent/'mcp-release'))
    suite.addTests(loader.loadTestsFromName('test_mcp_independent'))
    return suite

if __name__=='__main__':unittest.main()
