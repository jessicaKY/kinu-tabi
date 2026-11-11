import unittest
from unittest.mock import patch
import gcp_identity_setup as setup

class IdentitySetupTests(unittest.TestCase):
    def test_plan_contains_no_service_deployment_or_admin_grant(self):
        plan = setup.plan()
        self.assertEqual(plan['deployments'], 0)
        for command in plan['commands']:
            self.assertNotIn('deploy', command)
            self.assertNotIn('delete', command)
            self.assertNotIn('--role=roles/owner', command)
            self.assertNotIn('--role=roles/editor', command)
            self.assertNotIn('--role=roles/run.admin', command)
            self.assertIn('--project=' + setup.PROJECT, command)
        grants = [c for c in plan['commands'] if 'add-iam-policy-binding' in c]
        self.assertEqual(len(grants), 5)
        self.assertEqual(sum('projects' in c[:2] for c in grants), 1)
        self.assertIn("assertion.event_name == 'workflow_dispatch'", setup.CONDITION)
        self.assertIn("assertion.repository_id == '1410039264'", setup.CONDITION)

    def replies(self, *, existing=False, missing_api=False, changed_service=False):
        def run(command):
            if command[:2] == ['projects', 'describe']:
                return {'projectNumber': setup.NUMBER}
            if command[:2] == ['services', 'list']:
                names = ['iam.googleapis.com','iamcredentials.googleapis.com','sts.googleapis.com',
                         'run.googleapis.com','artifactregistry.googleapis.com']
                return [{'config': {'name': x}} for x in (names[1:] if missing_api else names)]
            if command[:3] == ['iam', 'service-accounts', 'list']:
                return [{'email': setup.RUNTIME}] + ([{'email': setup.SA}] if existing else [])
            if command[:3] in (['iam', 'workload-identity-pools', 'list'], ['iam', 'roles', 'list']):
                return []
            if command[:3] == ['run', 'services', 'describe']:
                return {'spec': {'template': {'spec': {'serviceAccountName': setup.RUNTIME}}},
                        'status': {'latestReadyRevisionName': 'changed' if changed_service else 'kinu-tabi-mcp-test-scenes203-6d659fc'}}
            raise AssertionError('unexpected command')
        return run

    def test_existing_identity_never_overwritten(self):
        with patch.object(setup, 'run', side_effect=self.replies(existing=True)):
            with self.assertRaisesRegex(ValueError, 'already exists'): setup.preflight()

    def test_missing_api_not_enabled_automatically(self):
        with patch.object(setup, 'run', side_effect=self.replies(missing_api=True)):
            with self.assertRaisesRegex(ValueError, 'API missing'): setup.preflight()

    def test_changed_service_stops_grant(self):
        with patch.object(setup, 'run', side_effect=self.replies(changed_service=True)):
            with self.assertRaisesRegex(ValueError, 'version changed'): setup.preflight()

    def test_readonly_preflight_is_sufficient_before_review(self):
        with patch.object(setup, 'run', side_effect=self.replies()):
            self.assertTrue(setup.preflight()['newIdentitiesAbsent'])

if __name__ == '__main__': unittest.main()
