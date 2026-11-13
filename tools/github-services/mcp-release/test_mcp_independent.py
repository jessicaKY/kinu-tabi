import copy,sys,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
for p in (HERE,HERE.parent,HERE.parent/'offline-release',HERE.parent/'aws-preparation',HERE.parent/'worker-release',HERE.parent/'api-release',HERE.parent.parent/'github-cd'):
 sys.path.insert(0,str(p))
import mcp_runner,mcp_plan
from common import digest
from test_service_release import API
from shared_store import SharedStore
from remote_evidence import RemoteEvidenceStore
from test_integration import FakeProviders
from test_offline_release import mcp_fixture
import test_update_integration as update_integration
NOW=1800000000

class Tests(unittest.TestCase):
 finish=update_integration.IntegrationTests.finish
 def setUp(self):
  self.api=API({'authority':'github','enabled':True,'macPublisherEnabled':False,'published':{'sourceCommit':'b'*40,
    'recoveryRequired':False,'backendImage':'sha256:'+'f'*64},'active':None})
  self.store=SharedStore(self.api);self.evidence=RemoteEvidenceStore(self.api)
  _,before,*_=mcp_fixture();self.google=FakeProviders(before,None,None)
  self.google.verify_registry_image=lambda image:{'image':image,'present':True}
  self.config={'releaseType':'mcp','mcp':{'image':mcp_plan.IMAGE_PREFIX+'b'*64,'baseline':{
    'snapshotSha256':digest(before),'protectedSha256':digest(mcp_plan.protected(before)),
    'image':before['template']['containers'][0]['image'],'revision':before['latestReadyRevision'].split('/')[-1]}}}
  self.run={'sourceCommit':'a'*40,'id':1,'quota':{}};self.final_calls=0
  for p in [patch.object(mcp_runner,'archives',return_value={'candidateSaved':True,'previousSaved':True,
    'restoreVerified':True,'sensitiveReviewPassed':True}),patch.object(mcp_runner.collectors,'collect_ci',return_value={
      'sourceCommit':'a'*40,'conclusion':'success','runId':1,'attempt':1}),patch.object(mcp_runner.collectors,'collect_quota',
      return_value={'withinBudget':True,'paidOverageAllowed':False})]:p.start();self.addCleanup(p.stop)
 def call(self,action='準備整套發布',ticket=''):
  return mcp_runner.run({'INPUT_ACTION':action,'INPUT_TICKET':ticket,'INPUT_CI_RUN':'1','INPUT_CAPACITY':'{}'},
    self.run,self.api,self.store,self.evidence,self.config,{},clock=lambda:NOW,sleep=lambda _:self.fail('wait'),
    make_google=lambda _:self.google,final_collect=self.finish)
 def test_mcp_only_stage_probe_promote_complete(self):
  ready=self.call();self.assertFalse(self.google.sends)
  result=self.call('執行已核准批次',ready['ticket']);self.assertTrue(result['completed']);self.assertEqual(len(self.google.sends),2)
  self.assertEqual(self.google.sends[0][1]['body']['traffic'][0]['percent'],100)
  self.assertEqual(self.google.sends[0][1]['body']['traffic'][1]['percent'],0)
  s,_=self.store.read();self.assertIsNone(s['active']);self.assertEqual(set(s['serviceVersions']),{'mcp'})
  self.assertEqual(s['published']['backendImage'],'sha256:'+'f'*64);self.assertEqual(self.final_calls,1)
 def tagged_baseline(self):
  old=mcp_plan.SERVICE_ID+'-cd-'+'1'*20;tag='cd-'+'1'*12
  snapshot=self.google.mcp;snapshot['template']['revision']=old
  snapshot['latestReadyRevision']=snapshot['latestCreatedRevision']=mcp_plan.SERVICE+'/revisions/'+old
  snapshot['traffic']=[mcp_plan.target(old,100,tag)];snapshot['trafficStatuses']=copy.deepcopy(snapshot['traffic'])
  self.config['mcp']['baseline'].update(snapshotSha256=digest(snapshot),revision=old,trafficTag=tag)
  return tag
 def test_next_release_preserves_previous_publisher_tag_until_promotion(self):
  tag=self.tagged_baseline();ready=self.call();result=self.call('執行已核准批次',ready['ticket'])
  self.assertTrue(result['completed']);self.assertEqual(len(self.google.sends),2)
  self.assertEqual(self.google.sends[0][1]['body']['traffic'][0]['tag'],tag)
  self.assertEqual(self.google.sends[0][1]['body']['traffic'][0]['percent'],100)
  self.assertNotEqual(self.google.sends[1][1]['body']['traffic'][0]['tag'],tag)
 def test_unreviewed_tag_is_rejected_without_cloud_write(self):
  self.tagged_baseline();self.google.mcp['traffic'][0]['tag']='foreign-tag'
  self.google.mcp['trafficStatuses']=copy.deepcopy(self.google.mcp['traffic'])
  self.config['mcp']['baseline']['snapshotSha256']=digest(self.google.mcp)
  ready=self.call()
  with self.assertRaises(ValueError):self.call('執行已核准批次',ready['ticket'])
  self.assertFalse(self.google.sends)
 def test_missing_tag_metadata_stops_before_write(self):
  self.tagged_baseline();self.config['mcp']['baseline'].pop('trafficTag');ready=self.call()
  with self.assertRaises(ValueError):self.call('執行已核准批次',ready['ticket'])
  self.assertFalse(self.google.sends)
 def test_failed_candidate_never_promotes(self):
  ready=self.call();self.google.status='failed'
  with self.assertRaises(ValueError):self.call('執行已核准批次',ready['ticket'])
  self.assertEqual(len(self.google.sends),1);self.assertEqual(self.final_calls,0)
  self.assertTrue(self.store.read()[0]['published']['recoveryRequired'])
 def test_lost_stage_is_not_resent(self):
  ready=self.call();self.google.fail_send=True
  for _ in range(2):
   with self.assertRaises((ValueError,TimeoutError)):self.call('執行已核准批次',ready['ticket'])
  self.assertEqual(len(self.google.sends),1)
 def test_probe_failure_prevents_promotion(self):
  ready=self.call();self.google.probe_mcp=lambda *_:{'passed':False}
  with self.assertRaises((ValueError,KeyError)):self.call('執行已核准批次',ready['ticket'])
  self.assertEqual(len(self.google.sends),1)

if __name__=='__main__':unittest.main()
