import copy
import hashlib
import unittest
from common import Stop,digest
from legacy_idle import ROLES,source_boundary
from worker_bootstrap import compile_plan,stage,resume

SOURCE=b'import time\ndef main():\n    while True:\n        work()\n        time.sleep(30)\n'


class IO:
    def __init__(self):
        self.events=[];self.paused=set();self.business=False;self.fail_role=None
        self.before={r:{'containerId':str(i)*64,'imageId':'sha256:'+'a'*64,'running':True,'paused':False,
            'configurationSha256':'c'*64,'composeFiles':{'/opt/kinu/compose.yaml':'d'*64},'composeOrder':['/opt/kinu/compose.yaml']}
            for i,r in enumerate(ROLES,1)}
    def authority(self,*args):self.events.append('authority')
    def observe_all(self):return copy.deepcopy(self.before)
    def source(self,role):return SOURCE
    def verify_archive_and_images(self,*args):self.events.append('archive')
    def pause(self,cid):self.paused.add(cid);self.events.append('pause')
    def frozen_observation(self,role):
        item=self.before[role]
        return {'containerId':item['containerId'],'imageId':item['imageId'],'running':True,
            'paused':item['containerId'] in self.paused,'pid':100+list(ROLES).index(role),'startedAt':'fixed',
            'restarts':0,'taskCount':1,'childCount':0,'sourceSha256':hashlib.sha256(SOURCE).hexdigest()}
    def stack(self,pid):
        role=list(ROLES)[pid-100];b=source_boundary(role,SOURCE,hashlib.sha256(SOURCE).hexdigest())
        return [{'pid':pid,'owns_gil':False,'process_info':None,'frames':[
            {'name':'work' if self.business else 'main','filename':b['filename'],'line':b['line'],'locals':None}]}]
    def readonly_counts(self):return {'schema':'0019_image_edits','payments':0,'refunds':0,'mail':0,'try_on':0}
    def restore_unchanged_originals(self,baseline,attempts,ticket,journal):
        self.events.append('restore-originals');self.paused.clear()
    def initialize_paused(self,*args):self.events.append('initialize')
    def kill_frozen(self,cid):
        assert len(self.paused)==4
        self.events.append('kill')
    def verify_stopped(self,cid):self.events.append('stopped')
    def replace(self,role,*args):
        self.events.append('replace')
        if role==self.fail_role:raise RuntimeError('synthetic ambiguous replacement')
    def verify_paused_replacement(self,role,item,*args):
        return {'imageId':item['candidateImage'],'pausedClaims':True,'activeWork':0,'uncertainWork':0,
            'configurationVerified':True}
    def verify_api_unchanged(self,*args):self.events.append('api-check')
    def verify_cloud_acceptance(self,*args):self.events.append('cloud-acceptance')
    def resume_fence(self,*args):self.events.append('resume')
    def verify_resumed(self,*args):return {'running':True,'pausedClaims':False,'uncertainWork':0}


def fixture():
    io=IO();plan={'version':1,'kind':'install-worker-fences','sourceCommit':'e'*40,'createdAt':100,'expiresAt':300,
        'baselineSha256':digest(io.before),'services':{},'archive':{'sha256':'f'*64,'bytes':100,
            'sourceCommit':'e'*40,'reviewEvidence':'a'*64,'restoreEvidence':'b'*64},
        'ciEvidence':'c'*64,'approval':{'actor':'jessicaKY','installFences':True,'replaceWorkers':True,
            'briefWorkerPause':True,'automaticRollback':False,'restoreUnchangedOriginalsOnPrecheckFailure':True},'schema':'0019_image_edits','changesDatabase':False}
    for role,b in io.before.items():
        plan['services'][role]={k:b[k] for k in ('containerId','composeFiles','composeOrder','configurationSha256')}
        plan['services'][role].update(previousImage=b['imageId'],candidateImage='sha256:'+'b'*64,
            sourceSha256=hashlib.sha256(SOURCE).hexdigest(),candidateSourceSha256='f'*64,fenceSha256='e'*64)
    return io,plan


class BootstrapTests(unittest.TestCase):
    def test_stage_requires_all_frozen_and_leaves_candidates_paused(self):
        io,plan=fixture();events=[]
        result=stage(plan,io,lambda phase,data:events.append(phase),200)
        self.assertTrue(result['stagedPaused']);self.assertFalse(result['resumed'])
        self.assertLess(events.index('all-workers-frozen'),events.index('idle-termination-requested'))
        self.assertNotIn('resume',io.events)

    def test_work_in_progress_never_killed(self):
        io,plan=fixture();io.business=True
        with self.assertRaises(Stop):stage(plan,io,lambda *a:None,200)
        self.assertNotIn('kill',io.events);self.assertNotIn('replace',io.events)
        self.assertIn('restore-originals',io.events);self.assertFalse(io.paused)

    def test_unknown_outcome_blocks_all_replacements(self):
        io,plan=fixture();io.readonly_counts=lambda:{'schema':'0019_image_edits','payments':1,'refunds':0,'mail':0,'try_on':0}
        with self.assertRaises(Stop):stage(plan,io,lambda *a:None,200)
        self.assertNotIn('kill',io.events)

    def test_ambiguous_second_replacement_never_retried_or_resumed(self):
        io,plan=fixture();io.fail_role=list(ROLES)[1]
        with self.assertRaises(RuntimeError):stage(plan,io,lambda *a:None,200)
        self.assertEqual(io.events.count('replace'),2);self.assertNotIn('resume',io.events)
        self.assertNotIn('restore-originals',io.events)

    def test_configuration_change_is_explicit_and_mount_is_fixed(self):
        io,plan=fixture();c=compile_plan(plan,200)
        self.assertTrue(c['changesConfiguration'])
        mount=c['services']['hold-expiry']['override']['services']['hold-expiry']['volumes'][0]
        self.assertEqual(mount['source'],'/opt/kinu/cd/worker-fences/hold-expiry')
        plan['approval']['installFences']=False
        with self.assertRaises(Stop):compile_plan(plan,200)

    def test_resume_requires_exact_cloud_acceptance(self):
        io,plan=fixture();a={'ticket':digest(plan),'sourceCommit':plan['sourceCommit'],'passed':True,'reportSha256':'d'*64}
        result=resume(plan,io,lambda *a:None,a,200)
        self.assertTrue(result['resumeVerified']);self.assertEqual(io.events.count('resume'),4)
        io,plan=fixture();a['ticket']='a'*64
        with self.assertRaises(Stop):resume(plan,io,lambda *a:None,a,200)
        self.assertEqual(io.events,[])


if __name__=='__main__':unittest.main()
