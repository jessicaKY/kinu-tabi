from pathlib import Path
import json
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import service_ci as ci

class ServiceCiTests(unittest.TestCase):
    def test_reviewed_ci_verifier_reuse_does_not_include_product_changes(self):
        paths=['tools/github-cd/github_ci.py','tools/github-cd/test_github_ci.py']
        for reviewed in [[paths[0]],[paths[1]],paths]:
            self.assertTrue(ci.eligible(reviewed))
        for unreviewed in ['react/src/main.tsx','backend/app/orders.py','mcp-preview/production_server.py',
                           'tools/github-cd/github_ci_other.py','tools/github-cd/test_unreviewed.py']:
            with self.subTest(path=unreviewed):
                self.assertFalse(ci.eligible(paths+[unreviewed]))

    def test_frontend_automatic_preparation_reuses_only_unchanged_products(self):
        paths=['.github/workflows/frontend-auto-prepare.yml','tools/github-cd/auto_prepare.py',
               'tools/github-cd/test_auto_prepare.py']
        self.assertTrue(ci.eligible(paths))
        for added in ['react/src/pages/Home.tsx','backend/app.py','tools/github-cd/unreviewed.py']:
            self.assertFalse(ci.eligible(paths+[added]))

    def test_baseline_policy_comes_from_published_commit(self):
        policy={'schemaVersion':1,'purpose':'review-only','repository':'jessicaKY/kinu-tabi',
            'repositoryId':1410039264,'baselineCommit':'c'*40,'controlRoots':['.github/','tools/ci/'],
            'controlFiles':{p:{'mode':'100644','type':'blob','sha':'d'*40} for p in
                ['.github/workflows/ci.yml','tools/ci/gate.py']}}
        with patch.object(ci,'git',return_value=json.dumps(policy)) as git:
            self.assertEqual(ci.baseline_policy('a'*40),policy)
            git.assert_called_once_with('show','a'*40+':tools/github-cd/ci-policy.json')

    def test_missing_invalid_or_duplicate_baseline_policy_stops(self):
        with patch.object(ci,'git') as git:
            with self.assertRaises(ValueError):ci.baseline_policy('--wrong')
            git.assert_not_called()
        for raw in ['not json','{}','{"schemaVersion":1,"schemaVersion":1}']:
            with patch.object(ci,'git',return_value=raw),self.assertRaises(ValueError):
                ci.baseline_policy('a'*40)
        with patch.object(ci,'git',side_effect=subprocess.CalledProcessError(128,'git')),self.assertRaises(subprocess.CalledProcessError):
            ci.baseline_policy('a'*40)

    def test_published_identity_is_checked_before_baseline_use(self):
        self.assertEqual(ci.published_baseline(self.state()),'a'*40)
        for mode in ('missing','bad-sha','wrong-ci','bad-run','recovery'):
            state=self.state()
            if mode=='missing':state.pop('published')
            if mode=='bad-sha':state['published']['sourceCommit']='--other'
            if mode=='wrong-ci':state['published']['ciEvidence']['sourceCommit']='b'*40
            if mode=='bad-run':state['published']['ciEvidence']['runId']=True
            if mode=='recovery':state['published']['recoveryRequired']=True
            with self.assertRaises(ValueError):ci.published_baseline(state)

    def test_api_refuses_unrelated_endpoints_before_network(self):
        with patch.object(ci,'request') as request:
            for path in ['repos/other/repo/actions/runs/1',
                         'repos/jessicaKY/kinu-tabi/actions/secrets',
                         'repos/jessicaKY/kinu-tabi/actions/runs/1/rerun',
                         'repos/jessicaKY/kinu-tabi/git/commits/'+'a'*40+'?extra=1']:
                with self.assertRaises(ValueError):ci.api(path)
            request.assert_not_called()

    def test_only_reviewed_cd_paths_can_reuse(self):
        self.assertTrue(ci.eligible(['tools/github-services/offline-release/service_controller.py','.github/workflows/aws-services-cd.yml']))
        self.assertTrue(ci.eligible(['tools/github-cd/ci-policy.json']))
        self.assertTrue(ci.eligible(['tools/github-cd/'+p for p in
            ('adapters.py','cloud.py','test_cloud.py','test_acceptance.py','README.md')]))
        for path in ['react/src/main.tsx','backend/app/orders.py','mcp-preview/production_server.py',
                     'tools/ci/run_python.py','tools/github-cd/core.py','.github/workflows/unknown.yml','unknown/file']:
            self.assertFalse(ci.eligible(['tools/github-services/file.py',path]))
        self.assertFalse(ci.eligible([]))

    def test_publisher_tests_run_without_tokens_or_network(self):
        with patch.object(ci.subprocess,'run') as run, patch.dict(ci.os.environ,{'GH_TOKEN':'must-not-leak','VERCEL_TOKEN':'must-not-leak'}):
            ci.tool_tests()
        first=run.call_args_list[0]
        self.assertEqual(first.args[0][-1],'tools/github-cd')
        for call in run.call_args_list:
            self.assertNotIn('GH_TOKEN',call.kwargs['env'])
            self.assertNotIn('VERCEL_TOKEN',call.kwargs['env'])
            self.assertIn('socket.socket.connect=blocked',call.args[0][3])
            self.assertTrue(call.kwargs['check'])

    def state(self):return {'authority':'github','enabled':True,'macPublisherEnabled':False,
        'published':{'sourceCommit':'a'*40,'recoveryRequired':False,
                     'ciEvidence':{'sourceCommit':'a'*40,'runId':123,'attempt':1}}}

    def test_verified_baseline_is_explicit_inherited_evidence(self):
        verify=Mock(return_value={'passed':True,'sourceCommit':'a'*40})
        r=ci.reuse_receipt(self.state(),'b'*40,['tools/github-services/file.py'],verify)
        verify.assert_called_once_with('a'*40,123,1)
        self.assertFalse(r['productTestsRerun']);self.assertEqual(r['baselineCiRun'],123)

    def test_bad_baseline_or_failed_evidence_stops(self):
        for mode in ['recovery','local','wrong-base','failed-proof']:
            s=self.state();proof={'passed':True,'sourceCommit':'a'*40}
            if mode=='recovery':s['published']['recoveryRequired']=True
            if mode=='local':s['authority']='local'
            if mode=='wrong-base':s['published']['ciEvidence']['sourceCommit']='c'*40
            if mode=='failed-proof':proof['passed']=False
            with self.assertRaises(ValueError):ci.reuse_receipt(s,'b'*40,['tools/github-services/file.py'],lambda *a:proof)

    def test_each_product_job_rechecks_same_diff(self):
        for service in ['frontend','backend','mcp']:
            r=ci.product_unchanged(service,'a'*40,'b'*40,lambda *a:['tools/github-services/file.py'])
            self.assertEqual(r['result'],'inherited-CI-evidence')
            with self.assertRaises(ValueError):ci.product_unchanged(service,'a'*40,'b'*40,lambda *a:['react/changed'])

if __name__=='__main__':unittest.main()
