"""Mutation test: provider error translation must not hide forbidden redirect IO."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
from probe_worker import identity, probe


class WorkerPrivilegeRegression(unittest.TestCase):
    def test_saved_or_bounding_capability_requires_review(self):
        for capability in ('CapInh', 'CapPrm', 'CapEff', 'CapBnd', 'CapAmb'):
            status={key:'0' for key in ('CapInh', 'CapPrm', 'CapEff', 'CapBnd', 'CapAmb')}
            status[capability]='1'; status['NoNewPrivs']='1'
            with self.subTest(capability=capability),patch('os.getuid',return_value=10001), \
                    patch('os.geteuid',return_value=10001), \
                    patch('pathlib.Path.read_text',return_value='\n'.join(k+': '+v for k,v in status.items())):
                with self.assertRaisesRegex(ValueError,'WORKER_PRIVILEGES_CHANGED'):
                    identity({})

    def test_remote_login_daemon_requires_review(self):
        status='CapInh: 0\nCapPrm: 0\nCapEff: 0\nCapBnd: 0\nCapAmb: 0\nNoNewPrivs: 1'
        with patch('os.getuid',return_value=10001),patch('os.geteuid',return_value=10001), \
                patch('pathlib.Path.read_text',return_value=status), \
                patch('shutil.which',return_value='/synthetic/daemon'):
            with self.assertRaisesRegex(ValueError,'REMOTE_LOGIN_REVIEW_REQUIRED'):
                identity({})

    def test_remote_login_daemon_outside_path_requires_review(self):
        status='CapInh: 0\nCapPrm: 0\nCapEff: 0\nCapBnd: 0\nCapAmb: 0\nNoNewPrivs: 1'
        with patch('os.getuid',return_value=10001),patch('os.geteuid',return_value=10001), \
                patch('pathlib.Path.read_text',return_value=status), \
                patch('shutil.which',return_value=None), \
                patch.object(Path,'exists',autospec=True,
                             side_effect=lambda path: str(path)=='/usr/sbin/in.telnetd'):
            with self.assertRaisesRegex(ValueError,'REMOTE_LOGIN_REVIEW_REQUIRED'):
                identity({})


class WorkerProbeRegression(unittest.IsolatedAsyncioTestCase):
    async def test_follow_redirect_regression_is_detected(self):
        class RedirectingTransport(httpx.MockTransport):
            async def handle_async_request(self, request):
                response = await super().handle_async_request(request)
                if response.status_code == 302:
                    # Simulate a future adapter following redirects inside search().
                    # The real pinned provider uses transport directly, not AsyncClient.
                    redirect = httpx.Request('GET', response.headers['location'],
                                             headers=request.headers, extensions=request.extensions)
                    return await super().handle_async_request(redirect)
                return response

        with tempfile.TemporaryDirectory() as tmp, \
                patch('httpx.MockTransport', RedirectingTransport):
            with self.assertRaisesRegex(ValueError, 'TRANSPORT_ASSERTION_MASKED'):
                await probe(Path(tmp))


if __name__ == '__main__':
    unittest.main()
