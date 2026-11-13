import copy
import hashlib
import json
import unittest
from unittest.mock import patch
from common import Stop
from live_acceptance import facts_from_report
from final_acceptance import ORIGINS


class Tests(unittest.TestCase):
    def report(self):
        # Exercise the actual frontend adapter report, not an independently
        # invented service-report shape. Network remains mocked and disabled.
        from adapters import Adapters
        from core import DOMAINS
        raw=b'fixed frontend'
        manifest={'sourceCommit':'a'*40,'deployment':'dpl_'+'b'*24,
            'files':{'index.html':{'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}},
            'routes':['/looks'],'schema':'0019_image_edits'}
        adapter=Adapters('.',{},'.','.')
        def asset(origin,path,limit):
            return json.dumps({'data':{'schemaVersion':manifest['schema'],'database':'connected'}}).encode() if path=='api/health' else raw
        with patch.object(adapter,'asset',side_effect=asset) as calls,patch.object(adapter,'check_redirect') as redirects:
            report=adapter.check_four(manifest,{d:manifest['deployment'] for d in DOMAINS})
        self.assertFalse(any(c.args[0] in (ORIGINS[1],ORIGINS[3]) for c in calls.call_args_list))
        redirects.assert_called_once()
        return manifest,report

    def test_real_adapter_shape_retains_each_entry_evidence_mode(self):
        manifest,report=self.report()
        facts=facts_from_report(report,manifest,{'inherited':'prior-local-proof'})
        self.assertTrue(facts['passed'])
        self.assertFalse(facts['entries'][ORIGINS[1]]['testedThisRun'])
        self.assertFalse(facts['entries'][ORIGINS[3]]['testedThisRun'])

    def test_partial_old_or_wrong_deployment_reports_cannot_complete(self):
        manifest,original=self.report()
        for kind in ('version','alias','file','redirect','api','source'):
            report=copy.deepcopy(original)
            if kind=='version':report['verificationVersion']=1
            if kind=='alias':report['entries'][1]['deployment']='different'
            if kind=='file':report['entries'][0]['buildFilesMatched']=0
            if kind=='redirect':report['entries'][2]['redirectVerified']=False
            if kind=='api':report['entries'][2]['apiHealthy']=False
            if kind=='source':report['sourceCommit']='c'*40
            with self.subTest(kind=kind),self.assertRaises(Stop):facts_from_report(report,manifest,{})


if __name__=='__main__':unittest.main()

class PublishedManifestTests(__import__('unittest').TestCase):
    def fixture(self):
        from common import digest
        from test_integration import FakeGit
        from shared_store import SharedStore
        import json,hashlib
        manifest={'sourceCommit':'e'*40,'deployment':'dpl_new','files':{'index.html':{}}}
        raw=(json.dumps(manifest,sort_keys=True,separators=(',',':'))+'\n').encode()
        path='release-state/records/'+'a'*64+'/manifest.json'
        p={'sourceCommit':'e'*40,'deployment':'dpl_new','frontendDelivery':{'mode':'shared-canonical'},
           'cloudEvidence':{'manifest':path,'manifestSha256':hashlib.sha256(raw).hexdigest(),'reportSha256':'f'*64}}
        a={'publishedBefore':p,'plan':{'baselineSha256':digest(p)}}
        api=FakeGit({'published':p,'active':a});api.files[path]=raw;api.snapshots[api.head][path]=raw
        # The fixture's base transport only handles state; add the fixed manifest read.
        from shared_store import PREFIX,blob_sha
        import base64
        def read(method,url,body):
            if method=='GET' and url==PREFIX+'contents/'+path+'?ref='+api.head:
                return {'path':path,'type':'file','encoding':'base64','content':base64.b64encode(raw).decode(),'sha':blob_sha(raw)}
            return api(method,url,body)
        return SharedStore(read),p,a,manifest
    def test_latest_published_manifest_is_used(self):
        from live_acceptance import frontend_snapshot
        store,p,a,m=self.fixture();self.assertEqual(frontend_snapshot(store,p,a)['manifest'],m)
    def test_bad_path_or_changed_baseline_fails_before_read(self):
        from live_acceptance import frontend_snapshot
        for failure in ('path','baseline','hash'):
            store,p,a,m=self.fixture()
            if failure=='path':p['cloudEvidence']['manifest']='arbitrary/private.json'
            elif failure=='baseline':a['plan']['baselineSha256']='0'*64
            else:p['cloudEvidence']['manifestSha256']='0'*64
            with self.assertRaises(ValueError):frontend_snapshot(store,p,a)
