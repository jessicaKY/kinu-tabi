import copy,json,subprocess,sys,time,unittest
from pathlib import Path
from unittest.mock import Mock
HERE=Path(__file__).resolve().parent
for p in (HERE,HERE.parent/'offline-release',HERE.parent/'aws-preparation',HERE.parent/'../github-cd'):
    sys.path.insert(0,str(p))
import api_plan,api_request,api_driver
from common import digest
from api_host import ApiHost

NOW=1000

def plan():
    paths={'/opt/kinu/compose.yaml':'a'*64}
    return {'version':1,'sourceCommit':'a'*40,'createdAt':NOW,'expiresAt':NOW+3600,
        'instance':api_plan.INSTANCE,'maintenanceApproved':True,
        'baseline':{'containerId':'b'*64,'imageId':'sha256:'+'c'*64,'configurationSha256':'d'*64,
          'composeFiles':paths,'composeOrder':list(paths),'others':{r:{'containerId':'e'*64,'imageId':'sha256:'+'f'*64,
          'configurationSha256':'1'*64,'startedAt':'2026-11-13','restarts':0} for r in api_plan.ROLES}},
        'candidate':{'imageId':'sha256:'+'2'*64,'sourceMapSha256':'3'*64,'markerSha256':'4'*64},
        'archive':{'sha256':'5'*64,'bytes':100}}

def state(p):
    op=api_plan.operation(p,NOW)
    release={'version':1,'sourceCommit':p['sourceCommit'],'baselineSha256':'a'*64,'createdAt':NOW,
        'expiresAt':NOW+3600,'operations':[op],'evidence':{k:'a'*64 for k in ('ci','quota','archives','compatibility')}}
    ticket=digest(release);value=api_request.context(op,p,ticket,NOW)
    s={'authority':'github','enabled':True,'macPublisherEnabled':False,'published':{},
       'active':{'phase':'services-requested','ticket':ticket,'plan':release,'publishedBefore':{},'index':0,'results':[],
         'operation':op,'hostContext':value,'requestedAt':NOW,'requestSha256':digest(api_request.request(value))}}
    return s,value,digest(value)

class ProtocolTests(unittest.TestCase):
    def test_drift_and_unreviewed_scope_rejected(self):
        for mutate in [lambda p:p.update(instance='other'),lambda p:p.update(maintenanceApproved=False),
                       lambda p:p['candidate'].update(imageId=p['baseline']['imageId']),
                       lambda p:p['baseline'].update(composeOrder=['/tmp/evil']),
                       lambda p:p.update(expiresAt=NOW)]:
            p=plan();mutate(p)
            with self.assertRaises(ValueError):api_plan.validate(p,NOW)
    def test_shared_context_bound_to_operation_and_lock(self):
        s,v,t=state(plan());api_request.verify(s,v,t,NOW)
        for mutate in [lambda s:s['active'].update(phase='services-prepared'),
                       lambda s:s['active'].update(index=1),lambda s:s['published'].update(recoveryRequired=True),
                       lambda s:s['active'].update(requestSha256='b'*64),lambda s:s['active'].update(results=[{}])]:
            changed=copy.deepcopy(s);mutate(changed)
            with self.assertRaises((ValueError,IndexError)):api_request.verify(changed,v,t,NOW)
    def test_drain_timeout_prevents_replacement(self):
        h=Mock();h.stop.side_effect=subprocess.TimeoutExpired('docker stop',180);events=[]
        with self.assertRaises(subprocess.TimeoutExpired):api_plan.replace(plan(),h,lambda *e:events.append(e),NOW)
        h.replace.assert_not_called();h.verify_candidate.assert_not_called()
        self.assertEqual([e[0] for e in events],['api-graceful-stop-requested'])
        self.assertEqual(h.stop.call_count,1)
    def test_failed_preflight_cannot_stop(self):
        h=Mock();h.preflight.side_effect=ValueError('drift')
        with self.assertRaises(ValueError):api_plan.replace(plan(),h,Mock(),NOW)
        h.stop.assert_not_called()
    def test_failed_drain_cannot_replace(self):
        h=Mock();h.verify_stopped.side_effect=ValueError('uncertain')
        with self.assertRaises(ValueError):api_plan.replace(plan(),h,Mock(),NOW)
        h.replace.assert_not_called()
    def test_unhealthy_candidate_cannot_complete(self):
        h=Mock();h.verify_candidate.return_value={}
        with self.assertRaises(ValueError):api_plan.replace(plan(),h,Mock(),NOW)
        self.assertEqual(h.replace.call_count,1)
    def test_expected_success_order(self):
        p=plan();h=Mock();events=[]
        h.verify_candidate.return_value={'imageId':p['candidate']['imageId'],'configurationSha256':p['baseline']['configurationSha256'],
            'schema':'0019_image_edits','healthy':True,'otherServicesUnchanged':True,'markerSha256':p['candidate']['markerSha256']}
        api_plan.replace(p,h,lambda *e:events.append(e),NOW)
        self.assertEqual([c[0] for c in h.method_calls],['preflight','authority','stop','verify_stopped','authority','replace','verify_candidate'])
        self.assertEqual(events[-1][0],'api-host-verified')
    def test_stop_never_adds_kill_timeout(self):
        p=plan();h=ApiHost(p,{},None,'/tmp/unused');h.command=Mock()
        # Model the binding established by preflight without executing a host read.
        current={'Id':p['baseline']['containerId']}
        h.database_binding=Mock();h.inspect=Mock(return_value=current)
        h.stop(p['baseline']['containerId'])
        h.database_binding.inspect.assert_called_once_with('api',current)
        h.command.assert_called_once_with(['docker','stop','--time','-1',p['baseline']['containerId']],180)
    def test_database_binding_rejection_prevents_api_stop(self):
        p=plan();h=ApiHost(p,{},None,'/tmp/unused');h.command=Mock()
        h.inspect=Mock(return_value={'Id':p['baseline']['containerId']})
        h.database_binding=Mock();h.database_binding.inspect.side_effect=ValueError('binding changed')
        with self.assertRaises(ValueError):h.stop(p['baseline']['containerId'])
        h.command.assert_not_called()
    def test_forged_receipt_rejected(self):
        p=plan();s,v,t=state(p);aws=Mock();store=Mock()
        d=api_driver.ApiDriver(p,aws,store,p['sourceCommit'],'a'*64);d.context=v
        with unittest.mock.patch.object(api_driver.ssm_contract,'invocation_status',return_value={'status':'success'}):
            aws.get_ssm.return_value={'StandardOutputContent':json.dumps({'healthy':True})}
            with self.assertRaises(ValueError):d.acceptance(s['active']['operation'],'command',v['batchTicket'],NOW)
        store.put.assert_not_called()

if __name__=='__main__':unittest.main()
