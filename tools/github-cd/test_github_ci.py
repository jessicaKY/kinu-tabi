"""Trusted gate reuse and frontend requirements, without network or publication."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import github_ci as ci
import auto_prepare
from adapters import Adapters
import test_auto_prepare as fixture


class IndependentJobs(unittest.TestCase):
    def setUp(self):
        self.source = fixture.SOURCE
        self.run = fixture.ci_run()
        self.run['head_repository']['full_name'] = ci.REPO
        self.tree_sha = 'c' * 40
        self.files = {
            ci.WORKFLOW: {'mode': '100644', 'type': 'blob', 'sha': 'd' * 40},
            'tools/ci/gate.py': {'mode': '100644', 'type': 'blob', 'sha': 'e' * 40},
        }
        self.policy = dict(schemaVersion=1, purpose='review-only', repository=ci.REPO,
                           repositoryId=ci.REPO_ID, baselineCommit=fixture.CONTROL,
                           controlRoots=list(ci.CONTROL_ROOTS), controlFiles=copy.deepcopy(self.files))
        self.jobs = {'total_count': 6, 'jobs': [
            dict(id=i + 1, name=name, run_id=101, run_attempt=1, head_sha=self.source,
                 status='completed', conclusion='skipped' if name in ('backend-ci', 'mcp-ci') else 'success')
            for i, name in enumerate(sorted(ci.JOBS))]}
        self.tree = dict(sha=self.tree_sha, truncated=False,
                         tree=[dict(path=p, **v) for p, v in self.files.items()])
        self.run_reads = 0
        self.change_attempt = False

    def api(self, path):
        path = path.removeprefix('repos/' + ci.REPO + '/')
        if path == 'actions/runs/101':
            self.run_reads += 1
            row = copy.deepcopy(self.run)
            if self.change_attempt and self.run_reads > 1:
                row['run_attempt'] = 2
            return row
        if path == 'actions/runs/101/attempts/1/jobs?per_page=100':
            return copy.deepcopy(self.jobs)
        if path == 'git/commits/' + self.source:
            return {'sha': self.source, 'tree': {'sha': self.tree_sha}}
        if path == 'git/trees/' + self.tree_sha + '?recursive=1':
            return copy.deepcopy(self.tree)
        if path == 'git/ref/heads/main':
            return {'object': {'sha': fixture.CONTROL}}
        raise AssertionError('Unexpected API: ' + path)

    def collect(self, required=('frontend',)):
        return ci.collect(self.policy, self.source, 101, 1, api=self.api, required_services=required)

    def job(self, name):
        return next(j for j in self.jobs['jobs'] if j['name'] == name)

    def test_normal_split_and_all_success_preserve_actual_results(self):
        proof = self.collect()
        self.assertTrue(proof['passed'])
        self.assertEqual({j['name'] for j in proof['jobs'] if j['conclusion'] == 'skipped'},
                         {'backend-ci', 'mcp-ci'})
        for row in self.jobs['jobs']:
            row['conclusion'] = 'success'
        self.assertTrue(self.collect()['passed'])

    def test_required_jobs_and_all_failure_states_rejected(self):
        original = copy.deepcopy(self.jobs)
        for name in ci.JOBS:
            for conclusion in ('failure', 'cancelled', 'timed_out', 'action_required', 'neutral', 'unknown'):
                with self.subTest(name=name, conclusion=conclusion):
                    self.jobs = copy.deepcopy(original)
                    self.job(name)['conclusion'] = conclusion
                    with self.assertRaises(ci.Rejected):
                        self.collect()
        for name in ('changes', 'ci-policy', 'ci-gate', 'frontend-ci'):
            self.jobs = copy.deepcopy(original)
            self.job(name)['conclusion'] = 'skipped'
            with self.subTest(required=name), self.assertRaises(ci.Rejected):
                self.collect()

    def test_missing_duplicate_foreign_incomplete_and_wrong_attempt_rejected(self):
        original = copy.deepcopy(self.jobs)
        mutations = [lambda j: j['jobs'].pop(),
                     lambda j: j['jobs'].__setitem__(0, copy.deepcopy(j['jobs'][1])),
                     lambda j: j['jobs'][0].update(name='unknown'),
                     lambda j: j['jobs'][0].update(head_sha='f' * 40),
                     lambda j: j['jobs'][0].update(run_id=102),
                     lambda j: j['jobs'][0].update(run_attempt=2),
                     lambda j: j['jobs'][0].update(status='in_progress')]
        for mutate in mutations:
            self.jobs = copy.deepcopy(original); mutate(self.jobs)
            with self.assertRaises(ci.Rejected):
                self.collect()

    def test_changed_gate_policy_and_rerun_cannot_authorize_skips(self):
        self.tree['tree'][1]['sha'] = 'f' * 40
        with self.assertRaises(ci.Rejected):
            self.collect()
        self.tree['tree'][1]['sha'] = self.files['tools/ci/gate.py']['sha']
        self.run_reads = 0; self.change_attempt = True
        with self.assertRaises(ci.Rejected):
            self.collect()

    def test_required_service_is_explicit_for_shared_collector(self):
        self.job('frontend-ci')['conclusion'] = 'skipped'
        self.job('backend-ci')['conclusion'] = 'success'
        self.assertTrue(self.collect(required=('backend',))['passed'])
        with self.assertRaises(ci.Rejected):
            self.collect(required=('unknown',))

    def test_real_collector_in_automatic_preparation(self):
        for frontend in ('success', 'skipped'):
            self.job('frontend-ci')['conclusion'] = frontend
            flow = fixture.AutomaticPreparation(); flow.setUp()
            flow.adapter.policy = self.policy; flow.adapter.github.side_effect = self.api
            with tempfile.TemporaryDirectory() as directory, \
                 patch.object(auto_prepare, 'CloudPublisher', return_value=flow.controller):
                if frontend == 'skipped':
                    with self.assertRaises(ci.Rejected):
                        auto_prepare.run(flow.environment, flow.event, flow.store, flow.adapter,
                                         Path(directory), clock=lambda: flow.now, sleep=flow.sleep)
                    flow.controller.reserve_source.assert_not_called()
                else:
                    result = auto_prepare.run(flow.environment, flow.event, flow.store, flow.adapter,
                                              Path(directory), clock=lambda: flow.now, sleep=flow.sleep)
                    self.assertTrue(result['ready']); self.assertFalse(result['promoted'])
                    flow.controller.reserve_source.assert_called_once()
                    flow.controller.publish.assert_not_called()

    def test_staging_and_publication_reject_frontend_skip_before_provider_access(self):
        self.job('frontend-ci')['conclusion'] = 'skipped'
        adapter = Adapters('/unused', self.policy, '/unused', '/unused')
        with patch.object(adapter, 'github', side_effect=self.api), patch.object(adapter, 'vercel') as vercel:
            with self.assertRaises(ci.Rejected):
                adapter.stage_source(self.source, 101, 1, fixture.CONTROL, 'dpl_previous')
            with self.assertRaises(ci.Rejected):
                adapter.observe(dict(sourceCommit=self.source, ciRun=101, ciAttempt=1))
            vercel.assert_not_called()


if __name__ == '__main__':
    unittest.main()
