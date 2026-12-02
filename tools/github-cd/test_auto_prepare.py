import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import auto_prepare as auto
from adapters import Adapters
from core import Stop, PROJECT
from test_cloud import quota, storage_allowance

SOURCE = 'b' * 40
CONTROL = 'a' * 40


def ci_run():
    return {'id': 101, 'event': 'push', 'status': 'completed', 'conclusion': 'success', 'run_attempt': 1,
            'head_sha': SOURCE, 'head_branch': auto.github_ci.BRANCH, 'path': auto.github_ci.WORKFLOW,
            'repository': {'id': auto.github_ci.REPO_ID, 'full_name': auto.REPO},
            'head_repository': {'id': auto.github_ci.REPO_ID},
            'actor': {'id': 55948621}, 'triggering_actor': {'id': 55948621}}


def env():
    return {'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': auto.REPO, 'GITHUB_REF': 'refs/heads/main',
            'GITHUB_SHA': CONTROL, 'GITHUB_WORKFLOW_REF': auto.REPO + '/' + auto.WORKFLOW + '@refs/heads/main',
            'GITHUB_EVENT_NAME': 'workflow_run', 'GITHUB_ACTOR_ID': '55948621', 'GITHUB_ACTOR': 'jessicaKY',
            'GITHUB_TRIGGERING_ACTOR': 'jessicaKY', 'GITHUB_RUN_ATTEMPT': '1', 'GITHUB_RUN_ID': '202'}


class AutomaticPreparation(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.state = {'active': None, 'published': {'sourceCommit': 'c'*40, 'recoveryRequired': False},
                      'stagedMain': CONTROL, 'quota': dict(quota(), checkedAt=self.now),
                      'frontendAutoPreparation': {'enabled': True,
                          'request': {'sourceCommit': SOURCE, 'routes': ['/booking'], 'summary': '預約頁小修'}}}
        self.store = Mock(); self.store.read.side_effect = lambda: (copy.deepcopy(self.state), 'revision')
        self.adapter = Mock(policy={}); self.adapter.branch_head.return_value = SOURCE
        self.adapter.github.side_effect = lambda path: ci_run() if '/actions/runs/' in path else {'object': {'sha': CONTROL}}
        self.adapter.find_deployment.side_effect = [None, 'dpl_'+'D'*24]
        self.controller = Mock()
        def reserve(source, run_id, executor):
            self.state['active'] = {'phase': 'source-reserved', 'sourceCommit': source, 'reserveRun': executor}
        self.controller.reserve_source.side_effect = reserve
        self.controller.prepare.return_value = {'ready': True, 'ticketDigest': 'd'*64}
        self.event = {'action': 'completed', 'workflow_run': ci_run()}
        self.environment = env(); self.sleep = Mock()

    def execute(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(auto, 'CloudPublisher', return_value=self.controller), \
             patch.object(auto.github_ci, 'collect', return_value={'passed': True}):
            return auto.run(self.environment, self.event, self.store, self.adapter, Path(directory),
                            clock=lambda: self.now, sleep=self.sleep)

    def test_success_prepares_once_and_never_promotes(self):
        result = self.execute()
        self.assertTrue(result['ready']); self.assertFalse(result['promoted'])
        self.controller.reserve_source.assert_called_once(); self.controller.prepare.assert_called_once()
        self.controller.publish.assert_not_called(); self.adapter.promote.assert_not_called()
        self.sleep.assert_called_once_with(20)
        self.assertEqual(self.controller.prepare.call_args.args[0]['routes'], ['/booking', '/looks'])
        self.assertEqual(self.controller.prepare.call_args.args[1]['event'], 'workflow_run')

    def test_matching_storage_exception_prepares_and_never_promotes(self):
        self.state['quota']['storageUsedGB']=7.1
        self.state['oneTimeStorageAllowance']=storage_allowance()
        self.assertTrue(self.execute()['ready'])
        self.controller.publish.assert_not_called()

    def test_wrong_storage_exception_stops_before_reservation(self):
        self.state['quota']['storageUsedGB']=7.1
        self.state['oneTimeStorageAllowance']=dict(storage_allowance(),sourceCommit='f'*40)
        with self.assertRaises(Stop):self.execute()
        self.controller.reserve_source.assert_not_called()

    def test_expiring_storage_exception_during_build_keeps_lock(self):
        self.state['quota']['storageUsedGB']=7.1
        self.state['oneTimeStorageAllowance']=storage_allowance()
        def expire(_):self.now=2000
        self.sleep.side_effect=expire
        with self.assertRaises(Stop):self.execute()
        self.assertEqual(self.state['active']['phase'],'source-reserved')
        self.controller.prepare.assert_not_called()

    def test_failed_foreign_pr_retried_and_wrong_sha_ci_rejected_before_writes(self):
        for changes in ({'conclusion':'failure'}, {'event':'pull_request'}, {'run_attempt':2},
                        {'head_sha':'f'*40}, {'head_branch':'other'}, {'path':'other.yml'},
                        {'head_repository':{'id':0}}, {'actor':{'id':1}}, {'triggering_actor':{'id':1}}):
            row=ci_run();row.update(changes)
            with self.subTest(changes=changes), self.assertRaises(Stop): auto.validate_ci_run(row,SOURCE)

    def test_rejects_wrong_context(self):
        for key,value in [('GITHUB_REF','refs/heads/other'),('GITHUB_EVENT_NAME','pull_request'),
                          ('GITHUB_ACTOR_ID','1'),('GITHUB_RUN_ATTEMPT','2'),
                          ('GITHUB_WORKFLOW_REF',auto.REPO+'/other.yml@refs/heads/main')]:
            e=env();e[key]=value
            with self.subTest(key=key),self.assertRaises(Stop): auto.context(e)

    def test_unknown_unselected_or_disabled_candidate_is_skipped(self):
        self.event['workflow_run']['head_sha']='e'*40
        self.assertTrue(self.execute()['skipped']); self.controller.reserve_source.assert_not_called()
        self.state['frontendAutoPreparation']['enabled']=False
        self.assertTrue(self.execute()['skipped'])

    def test_stale_quota_lock_or_branch_change_stops_before_reservation(self):
        for kind in ('quota','lock','recovery','branch','main'):
            self.setUp()
            if kind=='quota':self.state['quota']['checkedAt']=-4000
            if kind=='lock':self.state['active']={'phase':'services-sent'}
            if kind=='recovery':self.state['published']['recoveryRequired']=True
            if kind=='branch':self.adapter.branch_head.return_value='f'*40
            if kind=='main':self.adapter.github.side_effect=lambda p:ci_run() if '/actions/' in p else {'object':{'sha':'f'*40}}
            with self.subTest(kind=kind),self.assertRaises(Stop):self.execute()
            self.controller.reserve_source.assert_not_called()

    def test_failed_or_timed_out_build_keeps_reservation_and_no_prepare(self):
        for mode in ('failed','timeout'):
            self.setUp()
            self.adapter.find_deployment.side_effect=Stop('build failed') if mode=='failed' else None
            self.adapter.find_deployment.return_value=None
            with self.subTest(mode=mode),self.assertRaises(Stop):self.execute()
            self.assertEqual(self.state['active']['phase'],'source-reserved')
            self.controller.reserve_source.assert_called_once();self.controller.prepare.assert_not_called()

    def test_archive_failure_is_not_retried(self):
        self.controller.prepare.side_effect=Stop('archive response unknown')
        with self.assertRaises(Stop):self.execute()
        self.controller.prepare.assert_called_once();self.adapter.promote.assert_not_called()

    def test_activation_backfill_still_requires_same_successful_ci(self):
        self.environment.update(GITHUB_EVENT_NAME='workflow_dispatch',INPUT_CI_RUN='101')
        self.assertTrue(self.execute()['ready'])
        self.assertEqual(self.controller.prepare.call_args.args[1]['event'],'workflow_dispatch')


class AutoArchiveIdentity(unittest.TestCase):
    def setUp(self):
        self.a=Adapters('.',{},'.','.')
        self.run=auto.context(env());self.run.update(sourceCommit=SOURCE,ciRun=101)
        self.candidate={'sourceCommit':SOURCE,'ciRun':101}
        self.actual={'event':'workflow_run','path':auto.WORKFLOW,'head_sha':CONTROL,'head_branch':'main',
                     'actor':{'id':55948621},'triggering_actor':{'id':55948621},'status':'completed',
                     'conclusion':'success','run_attempt':1,'repository':{'full_name':auto.REPO}}
        self.a.github=Mock(side_effect=lambda p:ci_run() if p.endswith('/101') else self.actual)
        from adapters import ARCHIVE_ANCHOR, archive_description
        self.a.verify_archive_repository=Mock()
        self.a.release_api=Mock(side_effect=[{'id':1,'tag_name':'cd-frontend-202-1','draft':False,
                                             'target_commitish':ARCHIVE_ANCHOR, 'body':archive_description(self.candidate)},
                                            [{'id':2,'state':'uploaded','name':'frontend-'+'d'*64+'.zip',
                                              'digest':'sha256:'+'d'*64,'size':10}]])

    def test_prepared_archive_binds_controller_and_exact_candidate_ci(self):
        self.assertEqual(self.a.archive_ready(self.run,self.candidate)['sourceCommit'],SOURCE)

    def test_archive_with_different_manifest_blocks_promotion(self):
        self.candidate['routes'] = ['/another-route']
        with self.assertRaises(Stop):
            self.a.archive_ready(self.run, self.candidate)

    def test_foreign_failed_or_changed_controller_is_rejected(self):
        for key,value in [('head_sha','e'*40),('event','push'),('path','other.yml'),('conclusion','failure'),
                          ('head_branch','other'),('run_attempt',2),('actor',{'id':0})]:
            self.setUp();self.actual[key]=value
            with self.subTest(key=key),self.assertRaises(Stop):self.a.archive_ready(self.run,self.candidate)
            self.a.release_api.assert_not_called()


class AutomaticDeploymentIdentity(unittest.TestCase):
    def test_wrong_source_or_failed_build_stops_and_no_new_deploy(self):
        a=auto.AutomaticAdapters('.',{},'.','.');a.token=Mock(return_value='unused-token')
        for sha,state in [('f'*40,'READY'),(SOURCE,'ERROR')]:
            with patch.object(auto,'request',return_value=json.dumps({'deployments':[{'uid':'dpl_'+'D'*24}]}).encode()), \
                 patch.object(a,'vercel',return_value={'id':'dpl_'+'D'*24,'projectId':PROJECT,'target':'production',
                 'meta':{'githubCommitSha':sha,'githubCommitRef':'main'},'readyState':state}),self.assertRaises(Stop):
                a.find_deployment(SOURCE)

    def test_workflow_checks_out_main_and_shares_lock_without_oidc(self):
        workflow=Path(__file__).resolve().parents[2]/'.github/workflows/frontend-auto-prepare.yml'
        text=workflow.read_text()
        for required in ['ref: ${{ github.sha }}','group: kinu-single-publication','cancel-in-progress: false',
                         'workflows: [Independent CI]','branches: [ci/independent-services-20261030]']:
            self.assertIn(required,text)
        self.assertNotIn('id-token:',text);self.assertNotIn('service_release.py',text)
        self.assertNotIn('head_sha }}',text)

if __name__=='__main__':unittest.main()
