import copy,json,unittest
from unittest.mock import Mock
from common import digest,Stop
from test_worker_bootstrap import fixture
from test_offline_release import mcp_fixture
from release_context import create,check
from provider_adapter import ProviderDriver
import mcp_plan

class Tests(unittest.TestCase):
    def fixture(self):
        _,workers=fixture();p,snapshot,_,_,_=mcp_fixture()
        baseline={'snapshotSha256':digest(snapshot),'protectedSha256':digest(mcp_plan.protected(snapshot)),
            'image':snapshot['template']['containers'][0]['image'],'revision':snapshot['template']['revision']}
        plan,contexts=create('a'*40,200,'b'*64,{'plan':workers},{'image':p['image'],'baseline':baseline},
            {k:('c'*64) for k in ('ci','quota','archives','compatibility')})
        return snapshot,plan,contexts

    def test_context_roundtrip_contains_no_template_or_credentials(self):
        _,p,c=self.fixture();check(c,p,200)
        raw=json.dumps(c,sort_keys=True);self.assertNotIn('stageRequest',raw);self.assertNotIn('serviceAccount',raw)
        check(json.loads(raw),p,201)

    def test_stage_reconstructs_exact_request_from_live_snapshot(self):
        snapshot,p,c=self.fixture();io=Mock();io.observe_mcp.return_value=snapshot
        driver=ProviderDriver(c,io,None,p['sourceCommit'],'d'*64)
        op=p['operations'][1];request=driver.prepare(op,201,digest(p))
        expected=mcp_plan.compile_candidate(c[op['id']]['plan'],snapshot,201)['stageRequest']
        self.assertEqual(request,expected)
        snapshot['template']['timeout']='999s'
        with self.assertRaises(Stop):driver.prepare(op,202,digest(p))

    def test_context_tampering_is_rejected(self):
        for change in ('revision','raw-template','compose-order'):
            _,p,c=self.fixture()
            if change=='revision':c['mcp-stage']['compiled']['candidateRevision']+='x'
            elif change=='raw-template':c['mcp-stage']['compiled']['stageRequest']={'secret':'synthetic'}
            else:c['workers-bootstrap']['bootstrapPlan']['services']['hold-expiry']['composeOrder']=[]
            with self.assertRaises(Stop):check(c,p,200)

if __name__=='__main__':unittest.main()
