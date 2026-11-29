"""Disposable local Docker lifecycle, no host mounts, no AWS, no external provider calls."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import uuid
from unittest.mock import patch

import runner
from contracts import runtime_contract
from runner import DockerHost, atomic, command, execute, write_json

APP = '''from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import signal, sys
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(503 if Path('/bad').exists() else 200)
        self.end_headers()
        self.wfile.write(b'ok')
    def log_message(self, *args): pass
HTTPServer(('127.0.0.1', 8003), Handler).serve_forever()
'''
BASE = "python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b"


class IsolatedHost(DockerHost):
    def __init__(self, work, compose, project, old, new):
        self.work, self.compose = work, compose
        self.m = {"id": work.name, "service": "coach", "previousImage": old, "image": new}
        self.base = ["docker", "compose", "-p", project, "-f", str(compose)]
        self.target = {"runtimeContract": runtime_contract(self.inspect())}
        self.guard = False

    def preflight(self):
        atomic(self.work / "original-compose", self.compose.read_bytes())
        config = json.loads(self.compose.read_bytes())
        config["services"]["coach"]["image"] = self.m["image"]
        write_json(self.work / "candidate-compose", config)

    def pull(self): pass  # Already built local synthetic images, never reach ECR.
    def scan(self): pass  # Tested independently against ECR fixtures.
    def drain(self): self.guard = True  # No host firewall privileges in isolated tests.
    def open(self): self.guard = False
    def protected(self): pass  # Real assets are never mounted into this disposable project.


def main():
    project = "ht-ai-release-test-" + uuid.uuid4().hex[:10]
    tags = [project + ":old", project + ":new", project + ":bad"]
    with tempfile.TemporaryDirectory(prefix="ht-ai-release-") as directory:
        root = Path(directory)
        compose = root / "compose.json"
        config = {"services": {"coach": {
            "image": tags[0], "network_mode": "none", "read_only": True,
            "cap_drop": ["ALL"], "security_opt": ["no-new-privileges:true"],
            "volumes": ["sessions:/state"], "stop_grace_period": "1s",
            "healthcheck": {"test": ["CMD", "python", "-c",
                "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8003/health',timeout=1)"],
                "interval": "1s", "timeout": "2s", "retries": 2}}}, "volumes": {"sessions": {}}}
        write_json(compose, config)
        base = ["docker", "compose", "-p", project, "-f", str(compose)]
        try:
            (root / "app.py").write_text(APP)
            (root / "marker").write_text("bad")
            for index, tag in enumerate(tags):
                dockerfile = ("FROM " + os.environ.get("AI_TEST_BASE_IMAGE", BASE)
                              + "\nUSER 0:0\nCOPY app.py /app.py\n"
                              + ("COPY marker /bad\n" if index == 2 else "")
                              + 'ENTRYPOINT ["python", "/app.py"]\n')
                (root / "Dockerfile").write_text(dockerfile)
                command(["docker", "build", "--network", "none", "-t", tag, str(root)], timeout=240)
            command(base + ["up", "-d", "--wait", "--wait-timeout", "25"], timeout=60)
            def session(value=None):
                cid = command(base + ["ps", "-q", "coach"]).decode().strip()
                code = ("from pathlib import Path; p=Path('/state/dialogue'); "
                        + ("p.write_text(" + repr(value) + ")" if value else "print(p.read_text())"))
                return command(["docker", "exec", cid, "python", "-c", code]).decode().strip()
            session("original dialogue")
            # Only shorten the health wait; use the same real switch/verify code and Docker CLI.
            def fast(argv, **kwargs):
                return command(["8" if item == "600" else item for item in argv], **kwargs)
            for index, target in enumerate(tags[1:]):
                work = root / ("attempt-" + str(index)); work.mkdir()
                host = IsolatedHost(work, compose, project, tags[index], target)
                with patch("runner.command", side_effect=fast):
                    if index == 0:
                        execute(host, work, host.m)
                    else:
                        try: execute(host, work, host.m)
                        except ValueError: pass
                        else: raise AssertionError("Bad image was accepted")
                journal = json.loads((work / "journal.json").read_bytes())
                assert journal["stage"] == ("completed" if index == 0 else "rolled_back"), journal
                assert not host.guard
                assert session() == ("original dialogue" if index == 0 else "new dialogue after release")
                if index == 0: session("new dialogue after release")
            print(json.dumps({"passed": True, "realComposeSuccess": True, "realComposeRollback": True,
                              "newDialoguePreserved": True, "paidCalls": 0}))
        finally:
            # This project and named volume were created only by this test; production names cannot enter here.
            subprocess.run(base + ["down", "--volumes"], capture_output=True, timeout=60)
            subprocess.run(["docker", "image", "rm", *tags], capture_output=True, timeout=60)


if __name__ == "__main__":
    main()
