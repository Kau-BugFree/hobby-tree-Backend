"""Offline contract probe for the recommendation image, via stdin with network disabled."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.request


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def request(path, body=None):
    url = "http://127.0.0.1:8000" + path
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=4) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def main():
    child = subprocess.Popen(["uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"],
                             stdout=sys.stderr, stderr=sys.stderr)
    try:
        for _ in range(60):
            if child.poll() is not None:
                raise RuntimeError("Startup failed")
            try:
                if request("/health")[0] == 200:
                    break
            except OSError:
                time.sleep(0.25)
        else:
            raise TimeoutError("health")
        results = {}
        for path in ("/openapi.json", "/api/v1/catalog", "/api/v1/questionnaire"):
            code, body = request(path)
            if code != 200:
                raise ValueError((path, code))
            results[path] = digest(body)
        for i, payload in enumerate(({}, {"answers": {"q02": ["커피"]}, "top_k": 3},
                                     {"top_k": 11}, {"answers": {"q99": "invalid"}})):
            code, body = request("/api/v1/recommendations", payload)
            if code != (200 if i < 2 else 422):
                raise ValueError((i, code))
            results[str(i)] = [code, digest(body)]
        results["files"] = {str(f): hashlib.sha256(f.read_bytes()).hexdigest()
                            for f in sorted(Path("app").rglob("*")) if f.suffix in (".py", ".json")}
        print(json.dumps(results, sort_keys=True))
    finally:
        child.terminate()
        child.wait(timeout=10)


if __name__ == "__main__":
    main()
