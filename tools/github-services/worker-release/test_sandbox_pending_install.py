import copy
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('pending_installer',HERE/'setup/install_sandbox_pending.py')
installer=importlib.util.module_from_spec(spec);spec.loader.exec_module(installer)


class RecoveryPreparation(unittest.TestCase):
    def fixture(self):
        plan={'failedTicket':'a'*64,'failedCommand':'unit-command'}
        published={'backendImage':'sha256:'+'b'*64,'recoveryRequired':False}
        state={'authority':'github','enabled':True,'macPublisherEnabled':False,
            'published':dict(published,recoveryRequired=False),
            'serviceController':{'sourceCommit':'c'*40},
            'active':{'phase':'services-recovery-required','ticket':plan['failedTicket'],
                'resultId':'unit-command','index':0,'results':[],'publishedBefore':published},
            'serviceRecovery':{'sandboxPendingUpdate':{'stage':'install-prepared',
                'originalIntakeRestored':True,'originalPublishedRestored':True,'sourceCorrectionPending':True,'installationPlanSha256':'d'*64,
                'installationPlan':plan,'sourceCommit':'c'*40}}}
        return plan,state

    def test_only_exact_restored_failed_batch_can_prepare(self):
        plan,state=self.fixture();installer.check_authority(state,plan,'d'*64)
        paths=[(('active','ticket'),'e'*64),(('active','resultId'),'other-command'),
            (('active','index'),1),(('active','results'),[{'unverified':True}]),
            (('active','phase'),'services-sent'),(('published','recoveryRequired'),True),
            (('published','backendImage'),'sha256:'+'e'*64),
            (('serviceController','sourceCommit'),'f'*40),
            (('serviceRecovery','sandboxPendingUpdate','originalIntakeRestored'),False),
            (('serviceRecovery','sandboxPendingUpdate','stage'),'other'),
            (('serviceRecovery','sandboxPendingUpdate','installationPlanSha256'),'e'*64)]
        for path,value in paths:
            changed=copy.deepcopy(state);target=changed
            for key in path[:-1]:target=target[key]
            target[path[-1]]=value
            with self.subTest(path=path),self.assertRaises(ValueError):
                installer.check_authority(changed,plan,'d'*64)

    def test_docker_mutations_are_not_an_installation_capability(self):
        for args in [['docker','stop','unit'],['docker','compose','up'],
                ['docker','exec','unit','python'],['docker','image','load','--input','unit'],
                ['sh','-c','unit']]:
            with self.subTest(args=args),patch.object(installer.subprocess,'run') as run:
                with self.assertRaises(ValueError):installer.command(args)
                run.assert_not_called()


if __name__=='__main__':unittest.main()
