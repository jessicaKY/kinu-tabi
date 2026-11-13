import copy,json,sys,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
for p in (HERE,HERE.parent,HERE.parent/'offline-release',HERE.parent/'aws-preparation',HERE.parent.parent/'github-cd'):
 sys.path.insert(0,str(p))
import api_runner,api_request,ssm_contract
from test_api_release import plan,NOW
from test_service_release import API
from shared_store import SharedStore,STATE
from remote_evidence import RemoteEvidenceStore
from evidence_store import receipt
from common import digest
from final_acceptance import ORIGINS

class AWS:
 def __init__(self,store):self.store=store;self.sends=0;self.lose=False;self.failed=False
 def send_ssm(self,req):
  s,_=self.store.read();v=s['active']['hostContext'];api_request.verify(s,v,digest(v),NOW)
  self.value=v;self.sends+=1
  if self.lose:raise TimeoutError('lost response')
  return {'Command':{'CommandId':'00000000-1111-2222-3333-444444444444'}}
 def get_ssm(self,rid):
  p=self.value['apiPlan'];r={'requestTicket':digest(self.value),'batchTicket':self.value['batchTicket'],
    'imageId':p['candidate']['imageId'],'configurationSha256':p['baseline']['configurationSha256'],
    'schema':'0019_image_edits','healthy':True,'otherServicesUnchanged':True,'markerSha256':p['candidate']['markerSha256'],
    'checkedAt':NOW}
  return {'CommandId':rid,'InstanceId':ssm_contract.INSTANCE,'DocumentName':ssm_contract.DOCUMENT,'PluginName':'publishApproved',
     'Status':'Failed' if self.failed else 'Success','ResponseCode':1 if self.failed else 0,'StandardOutputContent':json.dumps(r)}

class IntegrationTests(unittest.TestCase):
 def setUp(self):
  self.api=API({'authority':'github','enabled':True,'macPublisherEnabled':False,
    'published':{'sourceCommit':'b'*40,'recoveryRequired':False},'active':None})
  self.store=SharedStore(self.api);self.evidence=RemoteEvidenceStore(self.api);self.aws=AWS(self.store)
  self.config={'releaseType':'api','apiPlan':plan()};self.run={'sourceCommit':'a'*40,'id':1,'quota':{}}
  self.patches=[patch.object(api_runner,'installation'),patch.object(api_runner,'archives',return_value={
    'candidateSaved':True,'previousSaved':True,'restoreVerified':True,'sensitiveReviewPassed':True}),
    patch.object(api_runner.collectors,'collect_ci',return_value={'sourceCommit':'a'*40,'conclusion':'success','runId':1,'attempt':1}),
    patch.object(api_runner.collectors,'collect_quota',return_value={'withinBudget':True,'paidOverageAllowed':False})]
  for p in self.patches:p.start();self.addCleanup(p.stop)
  self.final_calls=0
 def finish(self,store,evidence,controller,ticket,config,env,clock):
  self.final_calls+=1
  from live_acceptance import facts_from_report
  manifest={'sourceCommit':'b'*40,'deployment':'dpl_synthetic','files':{'index.html':{}}}
  report={'verificationVersion':2,'passed':True,'failures':[],'sourceCommit':'b'*40,'entries':[
    {'origin':ORIGINS[0],'mode':'full-artifact','buildFilesMatched':1,'apiHealthy':True,'routesVerified':['/looks']},
    {'origin':ORIGINS[1],'mode':'deployment-alias','deploymentMatched':True,'deployment':'dpl_synthetic'},
    {'origin':ORIGINS[2],'mode':'redirect-and-api','redirectVerified':True,'apiHealthy':True,'redirectPath':'/looks?cd-check=redirect'}]}
  facts=facts_from_report(report,manifest,{'synthetic':True})
  return evidence.put(receipt('final',ticket,'a'*40,NOW,controller.trusted['final'],facts)),report
 def call(self,action='準備整套發布',ticket=''):
  env={'INPUT_ACTION':action,'INPUT_TICKET':ticket,'INPUT_CI_RUN':'1','INPUT_CAPACITY':'{}'}
  return api_runner.run(env,self.run,self.api,self.store,self.evidence,self.config,{},clock=lambda:NOW,
    sleep=lambda _:self.fail('unexpected wait'),make_aws=lambda _:self.aws,final_collect=self.finish)
 def test_api_publishes_once_and_preserves_frontend(self):
  ready=self.call();self.assertEqual(self.aws.sends,0)
  result=self.call('執行已核准批次',ready['ticket'])
  self.assertTrue(result['completed']);self.assertEqual(self.aws.sends,1);self.assertEqual(self.final_calls,1)
  s,_=self.store.read();self.assertIsNone(s['active']);self.assertEqual(s['published']['sourceCommit'],'b'*40)
  self.assertEqual(s['serviceVersions']['api']['imageId'],plan()['candidate']['imageId'])
 def test_lost_send_never_repeats(self):
  ready=self.call();self.aws.lose=True
  with self.assertRaises(TimeoutError):self.call('執行已核准批次',ready['ticket'])
  with self.assertRaises(ValueError):self.call('執行已核准批次',ready['ticket'])
  self.assertEqual(self.aws.sends,1);self.assertEqual(self.final_calls,0)
  s,_=self.store.read();self.assertEqual(s['active']['phase'],'services-requested')
 def test_failure_holds_lock_and_marks_recovery(self):
  ready=self.call();self.aws.failed=True
  with self.assertRaises(ValueError):self.call('執行已核准批次',ready['ticket'])
  s,_=self.store.read();self.assertTrue(s['published']['recoveryRequired']);self.assertIsNotNone(s['active'])
  self.assertEqual(self.final_calls,0)
 def test_second_prepare_cannot_replace_ticket(self):
  ready=self.call()
  with self.assertRaises(ValueError):self.call()
  s,_=self.store.read();self.assertEqual(s['active']['ticket'],ready['ticket'])

if __name__=='__main__':unittest.main()
