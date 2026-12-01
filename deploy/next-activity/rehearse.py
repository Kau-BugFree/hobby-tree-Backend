"""Rehearse first install, failed startup and cleanup with the real Compose service."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

HERE = Path(__file__).resolve().parent


def rehearse(image):
    project = "next-test-" + uuid4().hex
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        override = folder / "rehearsal.yml"
        # Ephemeral host port permits parallel tests. Disable restart to exercise a failed first start.
        override.write_text(
            'services:\n  next-activity:\n    restart: "no"\n'
            '    ports: !override ["127.0.0.1::8010"]\n', encoding="utf-8")
        args = ["docker", "compose", "-p", project, "-f", str(HERE / "compose.yml"), "-f", str(override)]
        env = dict(os.environ, NEXT_ACTIVITY_IMAGE=image, NEXT_ACTIVITY_BIND_IP="127.0.0.1")
        token_file = folder / "token"
        env["NEXT_ACTIVITY_TOKEN_FILE"] = str(token_file)
        # Make the synthetic file readable by the numeric container user on Linux.
        token_file.write_text("invalid", encoding="ascii")
        token_file.chmod(0o444)
        def compose(*command, check=True):
            return subprocess.run([*args, *command], env=env, check=check, text=True, capture_output=True)

        def down():
            compose("down", "--timeout", "5")
            for resource in (["container", "ls", "-aq"], ["network", "ls", "-q"]):
                remaining = subprocess.check_output(["docker", *resource, "--filter",
                                                     f"label=com.docker.compose.project={project}"], text=True)
                if remaining.strip():
                    raise RuntimeError("Rehearsal cleanup left project resources")

        try:
            failed = compose("up", "-d", "--wait", "--wait-timeout", "60", check=False)
            if failed.returncode == 0 or "Set HOBBYTREE_NEXT_ACTIVITY_TOKEN" not in compose("logs", "--no-color").stdout:
                raise RuntimeError("Expected startup failure from the invalid synthetic credential")
            down()
            token_file.chmod(0o600)
            token_file.write_text(uuid4().hex, encoding="ascii")
            token_file.chmod(0o444)
            compose("up", "-d", "--wait", "--wait-timeout", "60")
            address = compose("port", "next-activity", "8010").stdout.strip()
            if not address.startswith("127.0.0.1:"):
                raise RuntimeError("Unexpected published address")
            http = build_opener(ProxyHandler({}))
            base = f"http://{address}"
            with http.open(base + "/healthz", timeout=5) as response:
                if json.load(response).get("status") != "ok":
                    raise RuntimeError("Health check did not return ok")
            req = Request(base + "/internal/v2/activity-feedback/analyze", data=b"{}",
                          headers={"Content-Type": "application/json", "Authorization": "Bearer incorrect"})
            try:
                http.open(req, timeout=5).close()
            except HTTPError as exc:
                if exc.code != 401:
                    raise
            else:
                raise RuntimeError("Invalid token accepted")
            with (HERE / "probe.py").open("rb") as probe:
                subprocess.run([*args, "exec", "-T", "next-activity", "python", "-", "--upstream-one-based"],
                               stdin=probe, env=env, check=True)
        finally:
            down()
            token_file.chmod(0o600)
    print("PASS: failed first start, clean rollback, successful install, loopback HTTP and cleanup")


if __name__ == "__main__":
    rehearse(sys.argv[1])
