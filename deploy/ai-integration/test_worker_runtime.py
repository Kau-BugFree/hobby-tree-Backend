"""A failed/partial probe must never become an installation clearance."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from check_worker_runtime import check


class WorkerRuntimeGate(unittest.TestCase):
    @patch('check_worker_runtime.subprocess.run')
    def test_isolation_and_source_binding(self, run):
        run.return_value = SimpleNamespace(returncode=0, stdout=json.dumps(
            {'status': 'WORKER_BOUNDARIES_VERIFIED', 'externalCalls': 0, 'rateLimit': 10}))
        with patch('builtins.print'):
            check('example.invalid/api@sha256:' + 'a' * 64)
        args = run.call_args.args[0]
        self.assertEqual(args[args.index('--network') + 1], 'none')
        self.assertIn('--read-only', args)
        self.assertEqual(args[args.index('--cap-drop') + 1], 'ALL')
        self.assertEqual(args[args.index('--security-opt') + 1], 'no-new-privileges:true')
        self.assertNotIn('-v', args)
        self.assertIn('-i', args)
        self.assertIn('item_recommender/provider.py', json.loads(args[-1]))
        self.assertIn('NETWORK_FORBIDDEN', run.call_args.kwargs['input'])

    @patch('check_worker_runtime.subprocess.run')
    def test_failed_or_incomplete_receipt_blocks(self, run):
        for status, body in ((1, '{}'), (0, '{}'), (0, 'not-json'),
                             (0, '{"status":"WORKER_BOUNDARIES_VERIFIED","externalCalls":1}'),
                             (0, '{"status":"WORKER_BOUNDARIES_VERIFIED","externalCalls":0,"rateLimit":6}')):
            with self.subTest(status=status, body=body):
                run.return_value = SimpleNamespace(returncode=status, stdout=body)
                with self.assertRaises(ValueError):
                    check('synthetic-image')


if __name__ == '__main__':
    unittest.main()
