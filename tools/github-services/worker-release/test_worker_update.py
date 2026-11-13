import copy,tempfile,unittest,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
for p in (HERE,HERE.parent/'offline-release',HERE.parent/'aws-preparation',HERE.parent/'api-release'):
 sys.path.insert(0,str(p))
import update_plan as u
from common import digest
from worker_fence import FileFence
from update_host import UpdateHost
from unittest.mock import patch
NOW=1800000000

def plan(selected=None):
 baseline={}
 for n,role in enumerate(('api',*u.ROLES)):
  baseline[role]={'containerId':str(n+1)*64,'imageId':'sha256:'+str(n+1)*64,'configurationSha256':'c'*64,
   'composeFiles':{'/opt/kinu/compose.yaml':'d'*64},'composeOrder':['/opt/kinu/compose.yaml'],'startedAt':'2026-11-13','restarts':0}
 selected=selected or list(u.ROLES)
 return {'version':1,'sourceCommit':'a'*40,'createdAt':NOW-1,'expiresAt':NOW+1000,'instance':u.INSTANCE,
  'baseline':baseline,'candidates':{r:{'imageId':'sha256:'+str(n+6)*64,'sourceSha256':'e'*64,'fenceSha256':'f'*64,
      'markerSha256':'a'*64,'sourceMapSha256':'b'*64,'previousSourceSha256':'e'*64} for n,r in enumerate(selected)},
  'archive':{'sha256':'a'*64,'bytes':100},'maintenanceApproved':True}

class Host:
 def __init__(self,p,fail=None):self.p=p;self.calls=[];self.fail=fail
 def __getattr__(self,name):
  def call(*args):
   self.calls.append((name,args))
   if self.fail==name:raise ValueError('injected failure')
   if name=='acceptance':return {'passed':True}
   if name=='verify_resumed':return u.expected(self.p)
  return call

class Tests(unittest.TestCase):
 def test_drained_python_shutdown_and_reject_forced_or_unknown_exit(self):
  p=plan(['hold-expiry']);h=object.__new__(UpdateHost);h.plan=p;calls=[]
  h.verify_drained=lambda r:calls.append(('drained',r))
  h.command=lambda args,timeout:calls.append((args,timeout))
  h.stop('hold-expiry')
  self.assertEqual(calls[0],('drained','hold-expiry'))
  self.assertEqual(calls[1],(['docker','stop','--signal','SIGINT','--time','-1',p['baseline']['hold-expiry']['containerId']],30))
  b=p['baseline']['hold-expiry'];v={'Id':b['containerId'],'Image':b['imageId'],'RestartCount':0,
   'State':{'Running':False,'Status':'exited','OOMKilled':False,'ExitCode':130}}
  h.inspect=lambda r:v;h.fence=lambda r:type('F',(),{'snapshot':lambda *_:{'activeWork':0,'uncertainWork':0}})()
  h.context={}
  with patch('update_host.normalized_configuration',return_value={}),patch('update_host.digest',return_value=b['configurationSha256']):
   h.verify_stopped('hold-expiry')
   for code in (137,143,1):
    v['State']['ExitCode']=code
    with self.assertRaises(ValueError):h.verify_stopped('hold-expiry')
 def test_subset_and_four_workers(self):
  for roles in [['hold-expiry'],list(u.ROLES)]:
   p=plan(roles);op=u.operation(p,NOW);self.assertEqual(set(op['candidate']['images']),set(roles))
   h=Host(p);u.replace(p,h,lambda *_:None,NOW)
   names=[n for n,a in h.calls]
   self.assertLess(names.index('drain'),names.index('stop'));self.assertLess(names.index('acceptance'),names.index('resume'))
 def test_identity_expiry_and_configuration_changes_fail(self):
  for key,value in [('instance','other'),('expiresAt',NOW),('maintenanceApproved',False)]:
   p=plan();p[key]=value
   with self.assertRaises(ValueError):u.validate(p,NOW)
  p=plan();p['candidates']['hold-expiry']['imageId']=p['baseline']['hold-expiry']['imageId']
  with self.assertRaises(ValueError):u.validate(p,NOW)
  p=plan();p['baseline']['api']['composeOrder']=['/tmp/other']
  with self.assertRaises(ValueError):u.validate(p,NOW)
 def test_failures_never_resume_or_continue_to_replace(self):
  for fail in ['preflight','freeze','drain','verify_drained','stop','verify_stopped','switch','replace','verify_candidate','verify_unchanged','acceptance']:
   p=plan();h=Host(p,fail)
   with self.assertRaises(ValueError):u.replace(p,h,lambda *_:None,NOW)
   self.assertNotIn('resume',[n for n,a in h.calls])
   if fail in ['preflight','freeze','drain','verify_drained','stop','verify_stopped']:
    self.assertNotIn('replace',[n for n,a in h.calls])
 def test_existing_fence_drains_without_erasing_active_or_uncertainty(self):
  with tempfile.TemporaryDirectory() as d:
   Path(d).chmod(0o700);old='sha256:'+'1'*64;new='sha256:'+'2'*64;f=FileFence(d,'hold-expiry',old)
   f.initialize('a'*64);f.resume('a'*64,'b'*64,lambda *_:True)
   with f.cycle() as allowed:
    self.assertTrue(allowed);f.freeze('c'*64)
    self.assertEqual(f.snapshot('c'*64)['activeWork'],1)
    with self.assertRaises(ValueError):f.switch_image('c'*64,new,'d'*64,lambda *_:True)
   f.switch_image('c'*64,new,'d'*64,lambda *_:True)
   nf=FileFence(d,'hold-expiry',new);self.assertTrue(nf.snapshot('c'*64)['paused'])
   nf.resume('c'*64,'d'*64,lambda *_:True)
   with self.assertRaises(RuntimeError):
    with nf.cycle():raise RuntimeError('uncertain outcome')
   self.assertEqual(nf.snapshot('c'*64)['uncertainWork'],1)
   with self.assertRaises(ValueError):nf.resume('c'*64,'d'*64,lambda *_:True)
 def test_resume_callback_is_pure_and_works_sequentially(self):
  p=plan(['hold-expiry']);host=object.__new__(UpdateHost);host.plan=p;host.context={'test':True};host.acceptance_hash='e'*64
  with tempfile.TemporaryDirectory() as d:
   Path(d).chmod(0o700);f=FileFence(d,'hold-expiry',p['candidates']['hold-expiry']['imageId']);f.initialize(host.ticket)
   host.fence=lambda *args:f
   host.resume('hold-expiry','e'*64)
   with f.locked():self.assertFalse(f.read()['paused'])

if __name__=='__main__':unittest.main()
