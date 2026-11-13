import ast
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import service_release
sys.path.insert(0,str(Path(__file__).parent/'worker-release'))
import receipt_recovery as recovery
from common import digest, Stop


class ReceiptRecoveryTests(unittest.TestCase):
    def fixture(self):
        plan={'baseline':{'synthetic':'configuration'},'candidates':{
            'lifecycle-worker':{'imageId':'sha256:'+'a'*64,'markerSha256':'b'*64}}}
        result=dict(recovery.update_plan.expected(plan),requestTicket=recovery.HOST_TICKET,
                    batchTicket=recovery.TICKET,checkedAt=200)
        active={'hostContext':{'updatePlan':plan},'requestedAt':150,'plan':{'expiresAt':300}}
        original={'CommandId':recovery.COMMAND,'InstanceId':recovery.INSTANCE,
                  'DocumentName':'KinuPublishApprovedService','DocumentVersion':'2','PluginName':'publishApproved',
                  'Status':'Success','ResponseCode':0,'StandardErrorContent':'','StandardOutputContent':json.dumps(result)}
        audit={'ticket':recovery.TICKET,'requestTicket':recovery.HOST_TICKET,'checkedAt':2000,
               'originalResultSha256':digest(result),'images':result['images'],
               'configurationSha256':result['configurationSha256'],'auditProgramSha256':'c'*64,
               'journalSha256':'d'*64,**dict.fromkeys(('apiHealthy','otherServicesUnchanged','resumeVerified',
                   'sourcesVerified','configurationVerified','journalVerified'),True)}
        r={'auditCommandId':'12345678-1234-1234-1234-123456789abc','auditSha256':digest(audit),'auditProgramSha256':'c'*64}
        invocation={'CommandId':r['auditCommandId'],'InstanceId':recovery.INSTANCE,'DocumentName':'AWS-RunShellScript',
                    'PluginName':'aws:runShellScript','Status':'Success','ResponseCode':0,'StandardErrorContent':'',
                    'StandardOutputContent':json.dumps(audit)}
        return original,invocation,active,r,audit

    def test_old_success_and_fresh_audit_preserve_original_observation(self):
        original,v,a,r,audit=self.fixture();before=copy.deepcopy(original)
        self.assertEqual(recovery.verify_receipts(original,v,a,r,2010),audit)
        self.assertEqual(original,before)
        self.assertEqual(json.loads(original['StandardOutputContent'])['checkedAt'],200)

    def test_stale_or_future_audit_cannot_refresh_itself(self):
        original,v,a,r,_=self.fixture()
        for now in (1999,2301):
            with self.assertRaises(Stop):recovery.verify_receipts(original,v,a,r,now)

    def test_changed_command_or_failure_rejected(self):
        for field,value in [('CommandId','wrong'),('DocumentName','Other'),('Status','Failed'),('ResponseCode',1)]:
            original,v,a,r,_=self.fixture();v[field]=value
            with self.assertRaises(Stop):recovery.verify_receipts(original,v,a,r,2010)

    def test_audit_hash_and_semantic_failures_rejected(self):
        for field,value in [('apiHealthy',False),('resumeVerified',False),('sourcesVerified',False),
                            ('originalResultSha256','f'*64),('images',{}),('requestTicket','f'*64)]:
            original,v,a,r,audit=self.fixture();audit[field]=value
            v['StandardOutputContent']=json.dumps(audit);r['auditSha256']=digest(audit)
            with self.assertRaises(Stop):recovery.verify_receipts(original,v,a,r,2010)
        original,v,a,r,_=self.fixture();r['auditSha256']='e'*64
        with self.assertRaises(Stop):recovery.verify_receipts(original,v,a,r,2010)

    def test_original_failed_command_cannot_be_accepted_by_current_audit(self):
        original,v,a,r,_=self.fixture();original['Status']='Failed'
        with self.assertRaises(Stop):recovery.verify_receipts(original,v,a,r,2010)

    def test_unknown_authorization_rejected(self):
        for state in ({},{'adminWorkerReceiptRecovery':{'controllerSource':'e'*40}}):
            with self.assertRaises(Stop):recovery.authorization(state,'e'*40,2000)

    def test_recovery_contains_no_deployment_calls(self):
        tree=ast.parse(Path(recovery.__file__).read_text())
        names={n.func.attr for n in ast.walk(tree) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute)}
        self.assertFalse(names & {'dispatch','send_ssm','send_command','freeze','resume','replace','stop'})

    def test_historical_preflight_uses_real_dispatch_time_and_fresh_quota(self):
        controller=recovery.CompletionController(None,None,None,{})
        controller.original_requested_at=180;controller.current_quota={
            'checkedAt':2000,'computeUsedUSD':1.5,'computeLimitUSD':12,'noPaidOverage':True}
        with patch.object(recovery,'digest',return_value=recovery.TICKET),patch.object(recovery.Controller,'preflight') as old:
            controller.preflight({},2010);old.assert_called_once_with({},180)
            with self.assertRaises(Stop):controller.preflight({},5601)


if __name__=='__main__':unittest.main()
