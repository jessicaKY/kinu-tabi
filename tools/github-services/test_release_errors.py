import contextlib
import io
import json
import unittest
from unittest.mock import patch
import service_release as runner
from release_errors import report,ConfirmationRequired
from github_transport import GithubFailure
from remote_evidence import EvidenceWriteUnconfirmed,MissingEvidence


class Tests(unittest.TestCase):
    def test_missing_confirmation_stops_before_identity_api_or_cloud(self):
        for value in (None,'false','TRUE','1'):
            with self.subTest(value=value),patch.object(runner.service_identity,'context') as context:
                with self.assertRaises(ConfirmationRequired):runner.run({'INPUT_CONFIRM':value})
                context.assert_not_called()

    def test_main_prints_actionable_confirmation_failure_without_raw_input(self):
        output=io.StringIO()
        with patch.dict(runner.os.environ,{'INPUT_CONFIRM':'false'},clear=True),contextlib.redirect_stdout(output):
            self.assertEqual(runner.main(),1)
        result=json.loads(output.getvalue())
        self.assertEqual(result['code'],'CONFIRM_REQUIRED')
        self.assertEqual(result['stage'],'input')
        self.assertFalse(result['completed'])

    def test_unknown_exception_payload_and_cause_are_not_logged(self):
        marker='PRIVATE_RESPONSE_DO_NOT_PRINT'
        exc=RuntimeError(marker);exc.__cause__=ValueError(marker)
        output=io.StringIO()
        with patch.object(runner,'run',side_effect=exc),contextlib.redirect_stdout(output):
            self.assertEqual(runner.main(),1)
        self.assertNotIn(marker,output.getvalue())
        self.assertEqual(json.loads(output.getvalue())['code'],'UNEXPECTED_RELEASE_ERROR')

    def test_http_failure_reports_only_bounded_metadata(self):
        result=report(GithubFailure('PUT','evidence',403))
        self.assertEqual(result['code'],'GITHUB_HTTP_FAILED')
        self.assertEqual((result['method'],result['resource'],result['httpStatus']),('PUT','evidence',403))
        result=report(GithubFailure('private detail','private detail','private detail'))
        self.assertNotIn('private detail',json.dumps(result))
        self.assertNotIn('httpStatus',result)

    def test_unconfirmed_write_preserves_stage_and_safe_http_cause(self):
        exc=EvidenceWriteUnconfirmed();exc.__cause__=GithubFailure('GET','evidence',404)
        result=report(exc)
        self.assertEqual(result['code'],'EVIDENCE_WRITE_UNCONFIRMED')
        self.assertEqual(result['stage'],'evidence-readback')
        self.assertEqual(result['httpStatus'],404)
        self.assertEqual(report(MissingEvidence())['code'],'EVIDENCE_NOT_FOUND')


if __name__=='__main__':unittest.main()
