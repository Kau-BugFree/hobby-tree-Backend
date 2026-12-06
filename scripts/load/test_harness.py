import base64
import copy
import hmac
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import driver
import manage
import mock_ai
import speech


class HarnessTests(unittest.TestCase):
    def test_percentiles_and_empty_samples(self):
        self.assertIsNone(driver.percentile([], .95))
        self.assertEqual(driver.percentile(range(1, 101), .95), 95)
        self.assertEqual(driver.percentile([200, 1, 3], .95), 200)

    def test_synthetic_jwt_has_real_auth_claims_and_signature(self):
        token = driver.token(810001)
        signed, signature = token.rsplit('.', 1)
        expected = base64.urlsafe_b64encode(hmac.digest(driver.KEY, signed.encode(), 'sha256')).rstrip(b'=').decode()
        self.assertEqual(signature, expected)
        claims = json.loads(base64.urlsafe_b64decode(token.split('.')[1] + '=='))
        self.assertEqual(claims['sub'], '810001')
        self.assertEqual(claims['sid'], 'TEST_ONLY_load464')
        self.assertEqual(claims['token_type'], 'access')

    def model(self):
        return {'services': {name: {'networks': {'default': None}} for name in
                            ('backend', 'postgres', 'redis', 'mock-ai', 'driver')},
                'networks': {'default': {'internal': True}}}

    def test_guard_rejects_published_ports_external_network_and_credentials(self):
        model = self.model()
        model['services']['postgres']['environment'] = {'POSTGRES_DB': 'hobbytree_load464'}
        manage.validate_model(model)
        for change in ('port', 'network', 'credential', 'host', 'database'):
            value = copy.deepcopy(model)
            if change == 'port':
                value['services']['backend']['ports'] = ['8080:8080']
            elif change == 'network':
                value['networks']['default']['internal'] = False
            elif change == 'credential':
                value['services']['backend']['environment'] = {'AWS_PROFILE': 'production'}
            elif change == 'host':
                value['services']['backend']['network_mode'] = 'host'
            else:
                value['services']['postgres']['environment']['POSTGRES_DB'] = 'production'
            with self.assertRaises(ValueError, msg=change):
                manage.validate_model(value)

    def test_empty_success_response_is_a_failed_request(self):
        metrics = driver.Metrics()
        with patch.object(driver, 'request', return_value=(200, {})):
            with self.assertRaises(RuntimeError):
                metrics.call('detail', '/test', 810001)
        self.assertEqual(metrics.summary(1)['failedRequests'], 1)

    def test_rank_preserves_candidate_identity(self):
        candidates = [{'activityId': n, 'stageId': 5, 'stageNumber': 1} for n in (31, 32, 33)]
        result = mock_ai.reply('/internal/v2/next-activities/rank', {'candidates': candidates})
        self.assertEqual([x['activityId'] for x in result['items']], [31, 32])

    def test_synthetic_audio_is_multipart_with_wav_signature(self):
        boundary, payload = speech.multipart()
        self.assertIn(b'RIFF', payload)
        self.assertIn(b'WAVE', payload)
        self.assertTrue(payload.endswith(('--' + boundary + '--\r\n').encode()))

    def test_mock_authentication_and_fault_recovery_over_http(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), mock_ai.Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        url = f'http://127.0.0.1:{server.server_port}'
        try:
            self.assertEqual(driver.request(url + '/healthz')[1]['fixture'], 'TEST_ONLY_load464')
            self.assertEqual(driver.request(url + '/test/control', 'POST', {'mode': 'normal'})[0], 401)
            driver.request(url + '/test/control', 'POST', {'mode': 'unavailable'}, mock_ai.TOKEN)
            self.assertEqual(driver.request(url + '/internal/v3/activity-feedback/profile', 'POST', {}, mock_ai.TOKEN)[0], 503)
            driver.request(url + '/test/control', 'POST', {'mode': 'normal'}, mock_ai.TOKEN)
            self.assertEqual(driver.request(url + '/internal/v3/activity-feedback/profile', 'POST', {}, mock_ai.TOKEN)[0], 200)
        finally:
            server.shutdown()
            server.server_close()
            worker.join()


if __name__ == '__main__':
    unittest.main()
