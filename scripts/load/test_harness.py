import base64
import copy
import hmac
import json
import threading
import tempfile
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import driver
import manage
import mock_ai
import speech


class HarnessTests(unittest.TestCase):
    def test_stop_prevents_new_requests_without_counting_http_failure(self):
        metrics = driver.Metrics()
        metrics.stop.set()
        with patch.object(driver, 'request') as request:
            with self.assertRaises(driver.LoadStopped):
                metrics.call('detail', '/test', 810001)
            request.assert_not_called()
        self.assertEqual(metrics.summary(1)['requests'], 0)

    def test_next_scenario_rejects_successful_http_fallback(self):
        metrics = driver.Metrics()
        with patch.object(metrics, 'call', side_effect=[{}, {'status': 'AI_UNAVAILABLE'}]):
            with self.assertRaisesRegex(RuntimeError, 'AI_UNAVAILABLE'):
                driver.journey(metrics, 1, 0, 'next')

    def test_setup_failure_is_saved_without_mutating_unverified_fixture(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(driver, 'RESULTS', Path(folder)), patch(
                'sys.argv', ['driver', '--seconds', '1']), patch.object(
                driver, 'request', return_value=(200, {'fixture': 'wrong'})) as request:
                self.assertEqual(driver.main(), 1)
                self.assertEqual(request.call_count, 1)
            report = json.loads(next(Path(folder).glob('*.json')).read_text())
            self.assertFalse(report['passed'])
            self.assertEqual(report['executionFailure'], 'RuntimeError')

    def test_sessions_refreshed_before_every_phase(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(driver, 'RESULTS', Path(folder)), patch(
                'sys.argv', ['driver', '--users', '1', '2', '--seconds', '1']), patch.object(
                driver, 'request', return_value=(200, {'fixture': 'TEST_ONLY_load464'})), patch.object(
                driver, 'sessions') as sessions, patch.object(driver, 'phase', return_value={
                    'requests': 1, 'failedRequests': 0, 'failedJourneys': 0}):
                self.assertEqual(driver.main(), 0)
                self.assertEqual(sessions.call_count, 2)

    def test_integrity_failures_are_saved_before_raise(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'results').mkdir()
            (root / 'verify.sql').write_text('SELECT fixture')
            result = {'fixture': 'TEST_ONLY_load464', 'invalidCompletion': 1,
                      'missingAnalysis': 0, 'missingGrowth': 0,
                      'growthMismatch': 0, 'analysisPending': 0}
            with patch.object(manage, 'ROOT', root), patch.object(
                manage, 'run', return_value=json.dumps(result)):
                with self.assertRaises(ValueError):
                    manage.verify(0)
            saved = json.loads(next((root / 'results').glob('*.json')).read_text())
            self.assertEqual(saved['invalidCompletion'], 1)
            self.assertEqual(saved['fixture'], result['fixture'])

    def test_recovery_budget_accounts_for_batch_limit_and_retry_time(self):
        result = {'analysisPending': 151, 'latestRetrySeconds': 600}
        self.assertEqual(manage.recovery_wait_seconds(result, None), 900)
        self.assertEqual(manage.recovery_wait_seconds(result, 1200), 1200)

    def test_missing_growth_alone_fails_integrity(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'results').mkdir()
            (root / 'verify.sql').write_text('SELECT fixture')
            result = {'fixture': 'TEST_ONLY_load464', 'invalidCompletion': 0,
                      'missingAnalysis': 0, 'growthMismatch': 0, 'missingGrowth': 1,
                      'analysisPending': 0}
            with patch.object(manage, 'ROOT', root), patch.object(
                manage, 'run', return_value=json.dumps(result)):
                with self.assertRaises(ValueError):
                    manage.verify(0)

    def test_stt_transport_failure_preserves_result(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(speech, 'RESULTS', Path(folder)), patch.object(speech, 'sessions'), patch.object(
                speech.OPENER, 'open', side_effect=TimeoutError):
                self.assertEqual(speech.main(), 1)
            report = json.loads(next(Path(folder).glob('*.json')).read_text())
            self.assertEqual(report['executionFailure'], 'TimeoutError')
            self.assertFalse(report['passed'])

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
