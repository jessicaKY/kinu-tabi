import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import test_review_identity
import apply_identity as a

class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_review_identity.ReviewTests(); self.fixture.setUp()
        self.lock = {'owner': a.OWNER, 'plan': 'AWS-CD-01', 'planSha256': a.APPROVED_SHA,
                     'phase': 'service-identity-setup', 'approved': True,
                     'startedAtUTC': '2026-11-12T12:00:00+00:00'}
        self.now = 1794484801

    def run_apply(self, path, iam=None, ssm=None, lock=None):
        return a.apply_once(iam or Mock(), ssm or Mock(), Mock(), self.fixture.c,
                            self.fixture.d, lock or self.lock, path, self.now)

    def test_exact_four_calls_and_readback(self):
        iam, ssm = Mock(), Mock()
        with tempfile.TemporaryDirectory() as tmp, patch.object(a, 'observe', side_effect=[self.fixture.empty,self.fixture.complete()]):
            result = self.run_apply(Path(tmp)/'journal',iam,ssm)
            self.assertTrue(result['result']['configurationReadbackPassed'])
            self.assertEqual([x[0] for x in iam.method_calls], ['create_open_id_connect_provider','create_role','put_role_policy'])
            self.assertEqual([x[0] for x in ssm.method_calls], ['create_document'])

    def test_failed_response_does_not_continue_or_retry(self):
        iam, ssm = Mock(), Mock(); iam.create_role.side_effect = TimeoutError()
        with tempfile.TemporaryDirectory() as tmp, patch.object(a,'observe',return_value=self.fixture.empty):
            path=Path(tmp)/'journal'
            with self.assertRaises(TimeoutError): self.run_apply(path,iam,ssm)
            self.assertEqual(iam.create_role.call_count,1); iam.put_role_policy.assert_not_called(); ssm.create_document.assert_not_called()
            self.assertIn('outcome-unconfirmed',path.read_text())
            with self.assertRaises(FileExistsError): self.run_apply(path,iam,ssm)
            self.assertEqual(iam.create_role.call_count,1)

    def test_absence_and_approval_required_before_write(self):
        for key,value in [('approved',False),('planSha256','0'*64),('owner','other'),('startedAtUTC','2026-11-11T12:00:00+00:00')]:
            lock=dict(self.lock,**{key:value}); iam=Mock()
            with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError): self.run_apply(Path(tmp)/'journal',iam,lock=lock)
            self.assertEqual(iam.method_calls,[])
        iam=Mock()
        with tempfile.TemporaryDirectory() as tmp, patch.object(a,'observe',return_value=self.fixture.complete()), self.assertRaises(ValueError):
            self.run_apply(Path(tmp)/'journal',iam)
        self.assertEqual(iam.method_calls,[])

    def test_readback_mismatch_keeps_attempt(self):
        after=self.fixture.complete();after['role']['inlineNames'].append('unexpected')
        with tempfile.TemporaryDirectory() as tmp, patch.object(a,'observe',side_effect=[self.fixture.empty,after]):
            path=Path(tmp)/'journal'
            with self.assertRaises(ValueError):self.run_apply(path)
            self.assertIn('configuration-readback-required',path.read_text())

if __name__ == '__main__': unittest.main()
