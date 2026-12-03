"""Mutation test: provider error translation must not hide forbidden redirect IO."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
from probe_worker import probe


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
