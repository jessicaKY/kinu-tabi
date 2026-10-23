import base64
import io
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from app.virtual_try_on import (
    MAX_IMAGE_BYTES, TryOnConfig, TryOnError, VirtualTryOn, post_prediction,
)

# Envelope fixtures only; full upload decode/normalization is a later layer.
PNG = b'\x89PNG\r\n\x1a\nfixture'
JPEG = b'\xff\xd8\xfffixture'


class VirtualTryOnTests(unittest.TestCase):
    def setUp(self):
        self.config = TryOnConfig('example-project', 'us-central1')
        self.calls = []

    def provider(self, response):
        def transport(endpoint, token, payload):
            self.calls.append((endpoint, token, payload))
            return response
        return VirtualTryOn(self.config, token_provider=lambda: 'test-token', transport=transport)

    def assert_code(self, code, callback):
        with self.assertRaises(TryOnError) as caught:
            callback()
        self.assertEqual(code, caught.exception.code)
        return caught.exception

    def test_one_prediction_and_no_retry(self):
        image = self.provider({'predictions': [{'mimeType': 'image/png',
            'bytesBase64Encoded': base64.b64encode(PNG).decode()}]}).generate(JPEG, PNG)
        self.assertEqual(PNG, image.content)
        self.assertEqual(1, len(self.calls))
        endpoint, token, payload = self.calls[0]
        self.assertTrue(endpoint.startswith('https://us-central1-aiplatform.googleapis.com/'))
        self.assertEqual('test-token', token)
        self.assertEqual({'sampleCount': 1}, payload['parameters'])
        self.assertEqual(JPEG, base64.b64decode(payload['instances'][0]['personImage']['image']['bytesBase64Encoded']))
        self.assertEqual(1, len(payload['instances'][0]['productImages']))
        self.assertNotIn('fixture', repr(image))

    def test_untrusted_configuration_cannot_change_host(self):
        for project, location, model in [('https://evil.test','us-central1','vto'),
                ('example-project','us-central1.evil.test','vto'),
                ('example-project','us-central1','../other')]:
            with self.subTest(project=project, location=location, model=model):
                self.assert_code('CONFIGURATION', lambda: TryOnConfig(project,location,model))

    def test_invalid_input_never_sent(self):
        for content in (b'', b'<html>not image', b'x' * (MAX_IMAGE_BYTES+1)):
            with self.subTest(size=len(content)):
                self.assert_code('IMAGE_INVALID', lambda: self.provider({}).generate(content, PNG))
        self.assertEqual([], self.calls)

    def test_missing_prediction_is_not_success(self):
        for response in ({}, None, {'predictions': 'wrong'}):
            self.assert_code('RESPONSE_INVALID', lambda: self.provider(response).generate(PNG,PNG))

    def test_filtered_result_is_not_fake_image(self):
        self.assert_code('NO_IMAGE', lambda: self.provider({'predictions':[]}).generate(PNG,PNG))
        self.assert_code('NO_IMAGE', lambda: self.provider({'predictions':[{'raiFilteredReason':'private'}]}).generate(PNG,PNG))

    def test_invalid_output(self):
        for encoded,mime in [('!!!','image/png'),(base64.b64encode(b'not-image').decode(),'image/png'),
                             (base64.b64encode(PNG).decode(),'image/jpeg')]:
            self.assert_code('RESPONSE_INVALID', lambda: self.provider({'predictions':[
                {'bytesBase64Encoded':encoded,'mimeType':mime}]}).generate(PNG,PNG))

    def test_connection_loss_is_uncertain_and_not_retried(self):
        with patch('app.virtual_try_on.urlopen', side_effect=URLError('sensitive upstream details')) as send:
            error = self.assert_code('OUTCOME_UNKNOWN', lambda: post_prediction(self.config.endpoint,'secret',{}))
        self.assertTrue(error.outcome_unknown)
        self.assertEqual(1, send.call_count)
        self.assertNotIn('sensitive', str(error))

    def test_google_errors_are_sanitized(self):
        for status,code in [(403,'PROVIDER_ACCESS'),(429,'PROVIDER_LIMIT'),(503,'PROVIDER_ERROR')]:
            with self.subTest(status=status), patch('app.virtual_try_on.urlopen', side_effect=HTTPError(
                    self.config.endpoint,status,'secret',{},io.BytesIO(b'private response'))):
                error = self.assert_code(code,lambda:post_prediction(self.config.endpoint,'secret',{}))
                self.assertNotIn('private',str(error))
                self.assertEqual(status>=500,error.outcome_unknown)

    def test_malformed_json_has_uncertain_outcome(self):
        class Response(io.BytesIO):
            pass
        with patch('app.virtual_try_on.urlopen', return_value=Response(b'not-json')):
            error=self.assert_code('RESPONSE_INVALID',lambda:post_prediction(self.config.endpoint,'secret',{}))
        self.assertTrue(error.outcome_unknown)


if __name__ == '__main__':
    unittest.main()
