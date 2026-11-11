import unittest
from unittest.mock import patch
import verify_gcp_identity as verify
import gcp_identity_setup as setup

class VerificationTests(unittest.TestCase):
    def data(self, change=None):
        member='serviceAccount:'+setup.SA
        def policy(role, principal=member): return {'bindings':[{'role':role,'members':[principal]}]}
        def run(args):
            prefix=args[:3]
            if prefix==['iam','service-accounts','describe']: return {'email':setup.SA,'disabled':False}
            if prefix==['iam','service-accounts','keys']: return [{'keyType':'USER_MANAGED'}] if change=='key' else []
            if prefix==['iam','workload-identity-pools','describe']: return {'state':'ACTIVE'}
            if prefix==['iam','workload-identity-pools','providers']:
                return {'state':'ACTIVE','oidc':{'issuerUri':'https://token.actions.githubusercontent.com'},
                        'attributeCondition':'true' if change=='trust' else setup.CONDITION,
                        'attributeMapping':dict(x.split('=',1) for x in setup.MAPPING.split(','))}
            if prefix==['iam','roles','describe']:
                permissions=['run.services.get','run.services.update'] if args[3]=='kinuMcpServiceUpdater' else ['run.operations.get']
                return {'stage':'GA','includedPermissions':permissions}
            if prefix==['iam','service-accounts','get-iam-policy']:
                return policy('roles/iam.workloadIdentityUser',setup.PRINCIPAL) if args[3]==setup.SA else policy('roles/iam.serviceAccountUser')
            if prefix==['run','services','get-iam-policy']: return policy('projects/'+setup.PROJECT+'/roles/kinuMcpServiceUpdater')
            if args[:2]==['projects','get-iam-policy']:
                return policy('roles/owner' if change=='broad' else 'projects/'+setup.PROJECT+'/roles/kinuMcpOperationReader')
            if prefix==['artifacts','repositories','get-iam-policy']: return policy('roles/artifactregistry.reader')
            if prefix==['run','services','describe']:
                revision='kinu-tabi-mcp-test-scenes203-6d659fc'
                return {'status':{'latestReadyRevisionName':revision,'traffic':[{'revisionName':'changed' if change=='traffic' else revision,'percent':100}]},
                        'spec':{'template':{'spec':{'serviceAccountName':setup.RUNTIME}}}}
            raise AssertionError(args)
        return run

    def test_exact_approved_identity_passes_without_exchange_claim(self):
        with patch.object(setup,'run',side_effect=self.data()):
            proof=verify.verify()
            self.assertTrue(proof['passed']);self.assertFalse(proof['githubOidcExchangeTested'])

    def test_widened_scope_key_trust_or_changed_traffic_fails(self):
        for change in ['key','trust','broad','traffic']:
            with self.subTest(change=change),patch.object(setup,'run',side_effect=self.data(change)):
                with self.assertRaises(ValueError):verify.verify()

if __name__=='__main__': unittest.main()
