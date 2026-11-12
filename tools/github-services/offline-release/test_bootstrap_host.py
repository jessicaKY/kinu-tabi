import copy
import unittest
from unittest.mock import Mock,patch
from bootstrap_host import normalized_configuration,BootstrapHost
from common import digest,Stop


class BootstrapHostTests(unittest.TestCase):
    def raw(self):
        return {'Config':{'Image':'old','Hostname':'old-container','User':'',
            'Env':['PORT=8000','DATABASE_URL=synthetic-value'],'Labels':{'app':'kinu',
            'com.docker.compose.project.config_files':'/opt/kinu/compose.yaml',
            'com.docker.compose.config-hash':'old'}},
            'HostConfig':{'NetworkMode':'existing-network','RestartPolicy':{'Name':'unless-stopped'},'Binds':None},
            'Mounts':[{'Type':'bind','Source':'/opt/kinu/uploads','Destination':'/app/uploads','RW':True}]}

    def test_only_explicit_fence_configuration_is_normalized(self):
        original=self.raw();new=copy.deepcopy(original)
        new['Config'].update(Image='new',Hostname='new-container')
        new['Config']['Env']+=['KINU_CD_FENCE_DIR=/run/kinu-cd','KINU_CD_IMAGE_ID=sha256:'+'a'*64]
        new['Config']['Labels']['com.docker.compose.config-hash']='new'
        new['HostConfig']['Mounts']=[{'Type':'bind','Source':'/opt/kinu/cd/worker-fences/hold-expiry','Target':'/run/kinu-cd'}]
        new['Mounts']+=[{'Type':'bind','Source':'/opt/kinu/cd/worker-fences/hold-expiry','Destination':'/run/kinu-cd','RW':True}]
        self.assertEqual(normalized_configuration(original,'hold-expiry'),normalized_configuration(new,'hold-expiry'))
        for field in ('secret','network','upload','restart'):
            bad=copy.deepcopy(new)
            if field=='secret':bad['Config']['Env'][1]='DATABASE_URL=changed'
            if field=='network':bad['HostConfig']['NetworkMode']='host'
            if field=='upload':bad['Mounts'][0]['Source']='/other'
            if field=='restart':bad['HostConfig']['RestartPolicy']['Name']='always'
            self.assertNotEqual(digest(normalized_configuration(original,'hold-expiry')),
                                digest(normalized_configuration(bad,'hold-expiry')))

    def test_compose_order_survives_canonical_json_roundtrip(self):
        import json,tempfile,hashlib
        from pathlib import Path
        from test_worker_bootstrap import fixture
        from worker_bootstrap import compile_plan
        _,plan=fixture();role='hold-expiry'
        order=['/opt/kinu/z-base.yaml','/opt/kinu/a-overlay.yaml']
        item=plan['services'][role];item['composeOrder']=order
        item['composeFiles']={p:hashlib.sha256(b'original').hexdigest() for p in order}
        plan=json.loads(json.dumps(plan,sort_keys=True))
        host=object.__new__(BootstrapHost);host.plan=plan;host.compiled=compile_plan(plan,200)
        host.ticket=host.compiled['ticket'];host.authority=Mock();host.command=Mock()
        with tempfile.TemporaryDirectory() as root,patch('bootstrap_host.ROOT',root),patch('bootstrap_host.protected_file',return_value=b'original'):
            (Path(root)/'transactions'/host.ticket).mkdir(parents=True)
            host.replace(role,plan['services'][role],host.compiled['services'][role]['override'])
        args=host.command.call_args.args[0]
        self.assertEqual([args[i+1] for i,x in enumerate(args) if x=='--file'][:2],order)

    def test_frozen_termination_requires_pinned_paused_container(self):
        host=object.__new__(BootstrapHost);cid='a'*64
        host.plan={'services':{'hold-expiry':{'containerId':cid}}};host.ticket='b'*64
        import json
        host.command=Mock(return_value=json.dumps([{'State':{'Running':True,'Paused':False}}]).encode())
        host.authority=Mock()
        with self.assertRaises(Stop):host.kill_frozen(cid)
        self.assertEqual(host.command.call_count,1);host.authority.assert_not_called()

    def test_frozen_termination_checks_cloud_before_exact_kill(self):
        host=object.__new__(BootstrapHost);cid='a'*64
        host.plan={'services':{'hold-expiry':{'containerId':cid}}};host.ticket='b'*64
        import json
        events=[]
        def command(args,*rest):
            events.append(args)
            return json.dumps([{'State':{'Running':True,'Paused':True}}]).encode()
        host.command=command;host.authority=lambda *a:events.append('authority')
        host.kill_frozen(cid)
        self.assertEqual(events,[['docker','inspect',cid],'authority',['docker','kill','--signal','KILL',cid]])

    def test_resume_callback_does_not_reacquire_fence_lock(self):
        host=object.__new__(BootstrapHost);role='hold-expiry';image='sha256:'+'a'*64
        host.plan={'services':{role:{'candidateImage':image}}};host.compiled={'services':{role:{}}}
        host.verify_paused_replacement=Mock();host.verify_cloud_acceptance=Mock()
        with patch('bootstrap_host.FileFence') as fence:
            def resume(ticket,proof,verify):
                host.verify_paused_replacement.reset_mock()
                self.assertTrue(verify(ticket,role,image,proof))
                host.verify_paused_replacement.assert_not_called()
            fence.return_value.resume.side_effect=resume
            host.resume_fence(role,image,'b'*64,'c'*64)
        host.verify_cloud_acceptance.assert_called_once()

    def recovery_fixture(self):
        from legacy_idle import ROLES
        host=object.__new__(BootstrapHost);host.previous={};baseline={};current={}
        for i,role in enumerate(ROLES):
            v=self.raw();v.update(Id=str(i+1)*64,Image='sha256:'+'a'*64,RestartCount=0,
                State={'Running':True,'Paused':False,'Pid':i+100,'StartedAt':'original'})
            host.previous[role]=copy.deepcopy(v)
            baseline[role]={'containerId':v['Id'],'imageId':v['Image'],
                'configurationSha256':digest(normalized_configuration(v,role)),'composeFiles':{}}
            current[role]=copy.deepcopy(v)
        first=next(iter(ROLES));current[first]['State']['Paused']=True
        host.inspect=lambda r:copy.deepcopy(current[r]);host.authority=Mock()
        def command(args):
            self.assertEqual(args[:2],['docker','unpause'])
            for v in current.values():
                if v['Id']==args[2]:v['State']['Paused']=False
        host.command=Mock(side_effect=command)
        return host,baseline,current,first

    def test_precheck_failure_restores_only_unchanged_original_process(self):
        host,baseline,current,first=self.recovery_fixture()
        host.restore_unchanged_originals(baseline,[first],'t',Mock())
        host.command.assert_called_once_with(['docker','unpause',baseline[first]['containerId']])
        self.assertFalse(current[first]['State']['Paused'])

    def test_any_changed_process_blocks_all_automatic_unpause(self):
        host,baseline,current,first=self.recovery_fixture()
        last=list(current)[-1];current[last]['State']['Pid']+=1
        with self.assertRaises(Stop):host.restore_unchanged_originals(baseline,[first],'t',Mock())
        host.command.assert_not_called();self.assertTrue(current[first]['State']['Paused'])


if __name__=='__main__':unittest.main()
