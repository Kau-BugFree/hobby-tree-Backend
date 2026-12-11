"""Closed-loop load generator for the fixed, network-isolated Compose stack."""
import argparse
import base64
import concurrent.futures
import hmac
import json
import math
import socket
import threading
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from mock_ai import TOKEN

BASE = 'http://backend:8080'
RESULTS = Path('/results')
# This fixture signing key is intentionally public and only used on the internal Docker network.
KEY = base64.b64decode('VEVTVF9PTkxZX2xvYWQ0NjRfaXNvbGF0ZWRfa2V5X25ldmVyX3VzZV9mb3JfcmVhbF9hdXRoXzAxMjM0NTY3ODk=')
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def token(user):
    now = int(time.time())
    def part(value):
        return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b'=')
    claims = {'iss': 'hobbytree', 'aud': ['hobbytree-api'], 'sub': str(user),
              'iat': now, 'exp': now + 1800, 'token_type': 'access',
              'sid': 'TEST_ONLY_load464', 'role': 'USER', 'jti': str(time.time_ns())}
    signed = part({'alg': 'HS256', 'typ': 'JWT'}) + b'.' + part(claims)
    return (signed + b'.' + base64.urlsafe_b64encode(
        hmac.digest(KEY, signed, 'sha256')).rstrip(b'=')).decode()


def request(url, method='GET', body=None, credential=None, timeout=8):
    headers = {'Content-Type': 'application/json'}
    if credential:
        headers['Authorization'] = 'Bearer ' + credential
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data, headers, method=method)
    try:
        with OPENER.open(req, timeout=timeout) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as failure:
        return failure.code, json.loads(failure.read())


def sessions():
    # Seed genuine Redis sessions used by AuthFilter. No test endpoint or authentication bypass.
    with socket.create_connection(('redis', 6379), timeout=3) as connection:
        reader = connection.makefile('rb')
        for user in range(810001, 810021):
            for args in [('HSET', f'auth:session:{user}', 'sid', 'TEST_ONLY_load464'),
                         ('EXPIRE', f'auth:session:{user}', '7200')]:
                packet = '*' + str(len(args)) + '\r\n' + ''.join(
                    f'${len(a)}\r\n{a}\r\n' for a in args)
                connection.sendall(packet.encode())
                line = reader.readline()
                if not line.startswith(b':'):
                    raise RuntimeError('Fixture Redis session rejected')


def percentile(values, p):
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[max(0, math.ceil(len(ordered) * p) - 1)], 2)


class Metrics:
    def __init__(self):
        self.lock = threading.Lock()
        self.rows = []
        self.errors = Counter()
        self.stop = threading.Event()

    def call(self, name, path, user, method='GET', body=None, expected=(200,)):
        if self.stop.is_set():
            raise LoadStopped()
        started = time.monotonic()
        status, payload = 0, {}
        ok = False
        try:
            status, payload = request(BASE + path, method, body, token(user))
            ok = status in expected and payload.get('isSuccess') is True
            if not ok:
                raise RuntimeError(f'{name} HTTP {status} code {payload.get("code")}')
            return payload['result']
        finally:
            with self.lock:
                self.rows.append({'route': name, 'status': status,
                                  'ms': (time.monotonic() - started) * 1000, 'ok': ok})

    def summary(self, elapsed):
        grouped = defaultdict(list)
        for row in self.rows:
            grouped[row['route']].append(row)
        return {'elapsedSeconds': round(elapsed, 2), 'requests': len(self.rows),
                'rps': round(len(self.rows) / max(elapsed, .001), 2),
                'failedRequests': sum(not r['ok'] for r in self.rows),
                'failedJourneys': sum(self.errors.values()), 'failureTypes': dict(self.errors),
                'routes': {name: {'count': len(rows),
                                  'status': dict(Counter(str(r['status']) for r in rows)),
                                  'p50Ms': percentile([r['ms'] for r in rows], .50),
                                  'p95Ms': percentile([r['ms'] for r in rows], .95),
                                  'p99Ms': percentile([r['ms'] for r in rows], .99),
                                  'maxMs': round(max(r['ms'] for r in rows), 2)}
                           for name, rows in grouped.items()}}


def journey(metrics, index, iteration, scenario):
    user, tree = 810000 + index, 860000 + index
    activity = 840001 + iteration % 12
    detail = metrics.call('detail', f'/api/v1/activities/{activity}', user)
    if scenario == 'items':
        result = metrics.call('items', f'/api/v1/activities/{activity}/item-recommendations',
                              user, 'POST', {'activityContentVersion': detail['contentVersion']})
        if not result['materialResults']:
            raise RuntimeError('Missing synthetic product response')
        return
    if scenario == 'next':
        result = metrics.call('next', f'/api/v1/user-hobbies/{tree}/next-activities', user)
        if result['status'] != 'RECOMMENDED':
            raise RuntimeError('Unexpected recommendation state ' + result['status'])
        return
    metrics.call('list', '/api/v1/hobby-stages/830000/activities?size=20', user)
    started = metrics.call('start', f'/api/v1/user-hobbies/{tree}/activity-records', user,
                           'POST', {'activityId': activity}, (200, 201))
    record = started['recordId']
    saved = metrics.call('progress', f'/api/v1/activity-records/{record}/progress', user,
                         'PATCH', {'completedStepIds': [s['stepId'] for s in detail['steps']],
                                   'elapsedSeconds': 60, 'expectedVersion': started['version']})
    body = {'status': 'COMPLETED', 'expectedVersion': saved['version'],
            'feedback': {'satisfactionScore': 4, 'perceivedDifficulty': 'APPROPRIATE',
                         'memo': 'TEST ONLY 시간이 오래 걸렸어요. 더 짧은 활동을 원해요.'}}
    completed = metrics.call('complete', f'/api/v1/activity-records/{record}/complete',
                             user, 'PATCH', body)
    replay = metrics.call('completeReplay', f'/api/v1/activity-records/{record}/complete',
                          user, 'PATCH', body)
    if completed != replay or completed['progressPercent'] != 100:
        raise RuntimeError('Completion replay or progress invariant failed')
    result = metrics.call('next', f'/api/v1/user-hobbies/{tree}/next-activities', user)
    expected = 'AI_UNAVAILABLE' if scenario == 'failure' else 'RECOMMENDED'
    if result['status'] != expected:
        raise RuntimeError(f'Unexpected recommendation state {result["status"]} fixture-user {index}')


class LoadStopped(Exception):
    pass


def phase(users, duration, pause, scenario):
    metrics = Metrics()
    start = time.monotonic()
    end = start + duration
    def worker(index):
        iteration = 0
        while time.monotonic() < end and not metrics.stop.is_set():
            try:
                journey(metrics, index, iteration, scenario)
            except LoadStopped:
                break
            except Exception as failure:
                with metrics.lock:
                    # Our RuntimeErrors contain route/status or invariant names, never bodies.
                    reason = str(failure) if isinstance(failure, RuntimeError) else type(failure).__name__
                    metrics.errors[reason] += 1
                metrics.stop.set()
                break
            iteration += 1
            metrics.stop.wait(min(pause, max(0, end - time.monotonic())))
    with concurrent.futures.ThreadPoolExecutor(max_workers=users) as pool:
        list(pool.map(worker, range(1, users + 1)))
    return metrics.summary(time.monotonic() - start)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--scenario', choices=['journey', 'items', 'next', 'failure'], default='journey')
    parser.add_argument('--users', type=int, nargs='+', default=[1])
    parser.add_argument('--seconds', type=int, default=10)
    parser.add_argument('--pause', type=float, default=2)
    parser.add_argument('--fault', choices=['unavailable', 'timeout'], default='unavailable')
    args = parser.parse_args()
    if (not all(1 <= n <= 20 for n in args.users) or not 1 <= args.seconds <= 1200
            or not math.isfinite(args.pause) or not 0 <= args.pause <= 60):
        parser.error('users 1..20, seconds 1..1200 and finite pause 0..60 required')
    # Product recommendations allow 20/user/minute. Keep normal phases below that budget.
    if args.scenario == 'items' and args.pause < 3.1:
        parser.error('items requires pause >= 3.1 seconds to avoid expected per-user rate limits')
    state = {'fixture': 'TEST_ONLY_load464', 'scenario': args.scenario,
             'externalAi': 'mock', 'phases': [], 'passed': False}
    fixture_verified = False
    try:
        if request('http://mock-ai:8010/healthz')[1].get('fixture') != 'TEST_ONLY_load464':
            raise RuntimeError('Wrong fixture environment')
        fixture_verified = True
        mode = args.fault if args.scenario == 'failure' else 'normal'
        request('http://mock-ai:8010/test/control', 'POST', {'mode': mode}, TOKEN)
        for users in args.users:
            sessions()
            report = phase(users, args.seconds, args.pause, args.scenario)
            report['users'] = users
            state['phases'].append(report)
            print(json.dumps(report), flush=True)
            if report['failedJourneys'] or report['failedRequests']:
                break
        state['passed'] = bool(state['phases']) and all(
            p['requests'] > 0 and not p['failedRequests'] and not p['failedJourneys']
            for p in state['phases'])
    except Exception as failure:
        state['executionFailure'] = type(failure).__name__
        state['passed'] = False
    finally:
        if fixture_verified:
            try:
                request('http://mock-ai:8010/test/control', 'POST', {'mode': 'normal'}, TOKEN)
            except Exception as failure:
                state['cleanupFailure'] = type(failure).__name__
                state['passed'] = False
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        RESULTS.mkdir(exist_ok=True)
        (RESULTS / (stamp + '.json')).write_text(json.dumps(state, indent=2))
    return 0 if state['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
