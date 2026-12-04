"""Offline production-image probe. Synthetic state only; never contacts a provider."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import ssl
import sys
import tempfile
from unittest.mock import patch

import httpx
from item_recommender.config import Settings
from item_recommender.domain import ProviderError
from item_recommender.provider import AdpickClient, MAX_RESPONSE_BYTES


def require(condition, code):
    if not condition:
        raise ValueError(code)


def identity(hashes):
    require(os.getuid() == 10001 and os.geteuid() == 10001, 'WORKER_UID_CHANGED')
    status = dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines()
                  if ':' in line)
    require(all(int(status[key].strip(), 16) == 0
                for key in ('CapInh', 'CapPrm', 'CapEff', 'CapBnd', 'CapAmb'))
            and status['NoNewPrivs'].strip() == '1',
            'WORKER_PRIVILEGES_CHANGED')
    # Check standard installation locations even when sbin is absent from PATH.
    # This is a pinned-image guard, not an exhaustive arbitrary-filesystem scanner.
    daemon_dirs = ('/usr/sbin', '/usr/bin', '/sbin', '/bin',
                   '/usr/local/sbin', '/usr/local/bin', '/usr/libexec')
    require(all(shutil.which(name) is None
                and not any((Path(directory) / name).exists() for directory in daemon_dirs)
                for name in ('sshd', 'telnetd', 'in.telnetd', 'rlogind', 'in.rlogind')),
            'REMOTE_LOGIN_REVIEW_REQUIRED')
    for name, expected in hashes.items():
        require(hashlib.sha256((Path('/app') / name).read_bytes()).hexdigest() == expected,
                'WORKER_SOURCE_CHANGED')


async def probe(root):
    original_transport = httpx.AsyncHTTPTransport
    requests = []
    transport_assertions = []
    real_transports = []
    responses = [
        httpx.Response(200, json={'success': True, 'data': []}),
        httpx.Response(302, headers={'location': 'https://synthetic.invalid/redirect'}),
        httpx.Response(200, headers={'content-encoding': 'gzip'}, stream=httpx.ByteStream(b'inert')),
        httpx.Response(200, stream=httpx.ByteStream(b'x' * (MAX_RESPONSE_BYTES + 1))),
    ]

    async def handle(request):
        # The provider translates transport exceptions. Preserve every attempt and failure
        # independently so an expected ProviderError cannot hide a probe assertion.
        requests.append(request)
        try:
            require(request.url.scheme == 'https' and request.url.host == 'biz.adpick.co.kr',
                    'PROVIDER_ORIGIN_CHANGED')
            require(request.method == 'GET' and request.headers['accept-encoding'] == 'identity',
                    'PROVIDER_REQUEST_CHANGED')
            require(set(request.extensions['timeout'].values()) == {10}, 'TIMEOUT_CHANGED')
            return responses[len(requests) - 1]
        except Exception:
            transport_assertions.append(True)
            raise

    def factory(*args, **kwargs):
        require(not args and kwargs == {'trust_env': False, 'retries': 0},
                'TRANSPORT_OPTIONS_CHANGED')
        transport = original_transport(*args, **kwargs)
        real_transports.append(transport)
        # Inspect the real pinned HTTPX transport, then substitute only its network IO.
        context = transport._pool._ssl_context
        require(context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname,
                'TLS_VERIFY_DISABLED')
        require(not context.verify_flags & ssl.VERIFY_CRL_CHECK_CHAIN, 'CRL_REVIEW_REQUIRED')
        require(transport._pool._http1 and not transport._pool._http2,
                'HTTP_PROTOCOL_CHANGED')
        return httpx.MockTransport(handle)

    settings = Settings(adpick_api_key='synthetic-worker-key', adpick_filtering_approved=True,
                        storage_approved=True, state_db_path=root / 'provider.sqlite3',
                        circuit_failure_threshold=10)
    require(settings.rate_limit_per_minute == 10, 'RATE_LIMIT_CHANGED')
    client = AdpickClient(settings, clock=lambda: 1000.0)
    try:
        # Malicious proxy/CA environment must not replace the production transport policy.
        with patch.dict(os.environ, {'HTTPS_PROXY': 'http://synthetic.invalid:1',
                                    'SSL_CERT_FILE': '/not-a-certificate'}), \
                patch('httpx.AsyncHTTPTransport', side_effect=factory):
            result = await client.search('synthetic query')
            require(not transport_assertions, 'TRANSPORT_ASSERTION_MASKED')
            require(not result.offers and len(requests) == 1, 'NORMAL_RESPONSE_FAILED')
            for expected in ('PROVIDER_UNAVAILABLE', 'PROVIDER_INVALID_RESPONSE',
                             'PROVIDER_INVALID_RESPONSE'):
                try:
                    await client.search('synthetic query')
                except ProviderError as error:
                    require(error.code == expected, 'RESPONSE_BOUNDARY_CHANGED')
                else:
                    raise ValueError('UNSAFE_RESPONSE_ACCEPTED')
                require(not transport_assertions, 'TRANSPORT_ASSERTION_MASKED')
        require(len(requests) == 4 and len(real_transports) == 1, 'REDIRECT_OR_RETRY_OCCURRED')
        # Only fixed ordinary tables/indexes; external SQL, FTS5 and changesets are not used.
        with sqlite3.connect(settings.state_db_path) as connection:
            rows = connection.execute("SELECT type,name,sql FROM sqlite_master").fetchall()
            require({name for kind, name, _ in rows if kind == 'table'} ==
                    {'provider_calls', 'provider_circuits'}, 'SQLITE_TABLES_CHANGED')
            require(all(kind in ('table', 'index') and 'VIRTUAL' not in (sql or '').upper()
                        for kind, _, sql in rows), 'SQLITE_EXECUTION_BOUNDARY_CHANGED')
            require(connection.execute('PRAGMA integrity_check').fetchone() == ('ok',),
                    'SQLITE_STATE_INVALID')
            dump = '\n'.join(connection.iterdump())
            require('synthetic-worker-key' not in dump and 'synthetic query' not in dump,
                    'SQLITE_SECRET_OR_QUERY_STORED')
        # Ten reservations total are allowed; the eleventh is rejected before transport IO.
        for _ in range(6):
            client._state.reserve(1000.0)
        try:
            await client.search('synthetic query')
        except ProviderError as error:
            require(error.code == 'PROVIDER_RATE_LIMITED', 'RATE_LIMIT_CHANGED')
        else:
            raise ValueError('RATE_LIMIT_BYPASSED')
        require(len(requests) == 4, 'RATE_LIMIT_REACHED_TRANSPORT')
    finally:
        await client.aclose()
        for transport in real_transports:
            await transport.aclose()


def main():
    try:
        identity(json.loads(sys.argv[1]))
        with tempfile.TemporaryDirectory(prefix='worker-offline-') as tmp:
            # Any accidental real network path fails even before Docker's network isolation.
            with patch.object(socket, 'getaddrinfo', side_effect=RuntimeError('NETWORK_FORBIDDEN')), \
                    patch.object(socket.socket, 'connect', side_effect=RuntimeError('NETWORK_FORBIDDEN')):
                asyncio.run(probe(Path(tmp)))
    except Exception as error:
        reason = str(error) if isinstance(error, ValueError) else ''
        if not re.fullmatch(r'[A-Z_]{1,80}', reason):
            reason = 'PROBE_EXECUTION_FAILED'
        print(json.dumps({'status': 'WORKER_BOUNDARY_FAILED', 'reason': reason, 'externalCalls': 0}))
        return 1
    print(json.dumps({'status': 'WORKER_BOUNDARIES_VERIFIED', 'externalCalls': 0,
                      'tlsVerification': True, 'redirects': False, 'responseLimit': MAX_RESPONSE_BYTES,
                      'rateLimit': 10, 'state': 'synthetic-only', 'deploymentApproved': False}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
