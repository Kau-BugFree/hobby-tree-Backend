"""Synthetic internal AI contracts. This service makes no outbound requests."""
import json
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = 'TEST_ONLY_load464_internal_credential'
LOCK = threading.Lock()
COUNTS = Counter()
FAULT = 'normal'


def reply(path, body):
    if path == '/internal/v2/activity-feedback/analyze':
        return {'recordId': body['recordId'], 'reportedDifficulty': body['perceivedDifficulty'],
                'aspects': [{'category': 'DURATION', 'polarity': 'NEGATIVE',
                             'signal': 'PREFER_SHORTER'}]}
    if path == '/internal/v3/activity-feedback/profile':
        return {'signals': ['PREFER_SHORTER'], 'groupPreferences': {},
                'preferredDifficulty': 'APPROPRIATE'}
    if path == '/internal/v2/next-activities/rank':
        return {'status': 'RECOMMENDED', 'items': [
            {k: c[k] for k in ('activityId', 'stageId', 'stageNumber')}
            for c in body['candidates'][:2]]}
    if path == '/internal/v1/item-recommendations':
        materials = [{'material': m, 'status': 'AVAILABLE', 'totalCandidates': 1,
                      'discardedCount': 0, 'products': [{
            'offerRef': 'TEST_ONLY_' + str(m['materialId']), 'provider': 'TEST_ONLY',
            'providerProductId': 'synthetic', 'title': 'TEST ONLY product',
            'displayPrice': '1,000원', 'priceKrw': 1000, 'currency': 'KRW',
            'imageUrl': 'https://example.invalid/test.png',
            'purchaseUrl': 'https://example.invalid/test', 'availability': 'AVAILABLE',
            'priceIsReference': True}]}
            for m in body['materials']]
        return {'isSuccess': True, 'code': 'TEST_ONLY', 'message': 'synthetic', 'result': {
            'activityId': body['activityId'],
            'activityContentVersion': body['activityContentVersion'],
            'status': 'AVAILABLE', 'onboardingFilteringApplied': False,
            'materialResults': materials}}
    raise KeyError('Unknown route')


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *_):
        pass

    def send(self, status, payload):
        if status >= 400:
            print(json.dumps({'route': self.path, 'status': status}), flush=True)
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        if self.path == '/healthz':
            self.send(200, {'status': 'ok', 'fixture': 'TEST_ONLY_load464'})
        else:
            self.send(404, {})

    def do_POST(self):
        global FAULT
        credential = self.headers.get('Authorization')
        if (credential != 'Bearer ' + TOKEN and self.headers.get('X-Service-Token') != TOKEN
                and self.headers.get('X-Coach-Service-Token') != TOKEN):
            self.send(401, {})
            return
        length = int(self.headers.get('Content-Length', '0'))
        if not 0 < length <= 262144:
            self.send(413, {})
            return
        if self.path == '/backend/coach/transcribe':
            self.rfile.read(length)
            self.send(200, {'text': 'TEST ONLY 합성 음성 질문'})
            return
        try:
            body = json.loads(self.rfile.read(length))
            with LOCK:
                if self.path == '/test/control':
                    if body.get('mode') not in ('normal', 'unavailable', 'timeout'):
                        self.send(400, {})
                        return
                    FAULT = body['mode']
                    self.send(200, {'mode': FAULT, 'calls': dict(COUNTS)})
                    return
                COUNTS[self.path] += 1
                mode = FAULT
            if mode == 'timeout':
                time.sleep(3)
            if mode != 'normal':
                self.send(503, {'message': 'TEST ONLY injected failure'})
            else:
                self.send(200, reply(self.path, body))
        except (KeyError, TypeError, ValueError):
            self.send(422, {'message': 'Invalid synthetic contract'})


class Server(ThreadingHTTPServer):
    request_queue_size = 128


if __name__ == '__main__':
    Server(('0.0.0.0', 8010), Handler).serve_forever()
