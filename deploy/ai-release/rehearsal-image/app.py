"""Synthetic, offline fixture: no LLM, credentials, HTTP client or real dialogue."""
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import signal
import sys

signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != '/health':
            self.send_error(404)
            return
        self.send_response(503 if Path('/variant').read_text() == 'bad' else 200)
        self.end_headers()
        self.wfile.write(b'synthetic-only')

    def log_message(self, *args):
        pass


HTTPServer(('127.0.0.1', 8003), Handler).serve_forever()
