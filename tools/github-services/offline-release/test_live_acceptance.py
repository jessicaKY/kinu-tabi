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
