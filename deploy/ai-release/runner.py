"""Installed root-only executor. No model/index/session/DB writes or paid probes."""
import argparse
import base64
import contextlib
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time

from contracts import (REGISTRY, SERVICES, approved_images, compose_contract, fingerprint, require, runtime_contract,
                       scan_gate, validate_manifest)


def command(argv, *, timeout=120, env=None, data=None):
    p = subprocess.run(argv, input=data, capture_output=True, timeout=timeout, env=env)
    # Do not leak compose env, token files, provider error bodies, or AWS response data.
    require(p.returncode == 0, "COMMAND_FAILED:" + Path(argv[0]).name)
    return p.stdout


def atomic(path, raw):
    path = Path(path)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
        d = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(d)
        finally:
            os.close(d)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def write_json(path, value):
    atomic(path, json.dumps(value, sort_keys=True).encode())


def trusted_file(path):
    p = Path(path)
    for part in (p, *p.parents):
        stat = part.lstat()
        require(not part.is_symlink() and stat.st_uid == 0 and stat.st_mode & 0o022 == 0,
                "UNTRUSTED_HOST_PATH")
    require(p.is_file(), "HOST_FILE_REQUIRED")
    return p


def trusted_directory(path):
    p = Path(path)
    for part in (p, *p.parents):
        stat = part.lstat()
        require(not part.is_symlink() and stat.st_uid == 0 and stat.st_mode & 0o022 == 0,
                "UNTRUSTED_JOURNAL_DIRECTORY")
    require(p.is_dir() and p.stat().st_mode & 0o077 == 0, "PRIVATE_JOURNAL_REQUIRED")
    return p


def file_digest(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def tree_digest(directory):
    root = Path(directory)
    require(root.is_dir() and not root.is_symlink(), "ASSET_TREE_REQUIRED")
    hashes = {}
    for p in sorted(root.rglob("*")):
        require(not p.is_symlink(), "ASSET_SYMLINK")
        if p.is_file():
            hashes[str(p.relative_to(root))] = file_digest(p)
    require(hashes, "EMPTY_ASSET_TREE")
    return fingerprint(hashes)


class DockerHost:
    def __init__(self, policy, manifest, work):
        self.p, self.m, self.work = policy, manifest, work
        self.target = policy["services"][manifest["service"]]
        self.compose = trusted_file(self.target["compose"])
        self.base = ["docker", "compose", "--env-file", str(trusted_file(self.target["envFile"])),
                     "-p", self.target["project"], "-f", str(self.compose)]

    def inspect(self):
        ids = command(self.base + ["ps", "-a", "-q", self.m["service"]]).decode().split()
        require(len(ids) == 1, "ONE_EXISTING_CONTAINER_REQUIRED")
        return json.loads(command(["docker", "inspect", ids[0]]))[0]

    def protected(self):
        # Only immutable assets/configs: never fingerprint or restore live SQLite/PG data.
        for name, expected in self.p["protectedFiles"].items():
            p = Path(name)
            require(not p.is_symlink() and p.is_file(), "ASSET_MISSING")
            require(file_digest(p) == expected, "ASSET_OR_CONFIG_DRIFT")
        for directory, expected in self.p["protectedTrees"].items():
            require(tree_digest(directory) == expected, "ASSET_TREE_DRIFT")

    def render_config(self, overrides=()):
        # Opt-in for a reviewed item collection policy only; existing policies keep their behavior.
        profiles = self.target.get('configProfiles', [])
        require(profiles in ([], ['*']) and (not profiles or self.m['service'] == 'item-api'),
                'CONFIG_PROFILE_SCOPE')
        argv = list(self.base)
        for path in overrides:
            argv += ['-f', str(path)]
        for profile in profiles:
            argv += ['--profile', profile]
        return json.loads(command(argv + ['config', '--format', 'json']))

    def preflight(self):
        require(self.p["enabled"] is True, "HOST_DISABLED")
        require(self.p["protectedFiles"] and self.p["protectedTrees"]
                and self.p["minimumFreeBytes"] >= 2 * 1024**3, "PRESERVATION_POLICY_REQUIRED")
        require(self.m["dataContract"] == self.target["dataContract"], "DATA_SCHEMA_OR_ASSET_CHANGE")
        require(shutil.disk_usage(self.work).free >= self.p["minimumFreeBytes"], "DISK_HEADROOM")
        self.protected()
        config = self.render_config()
        require(compose_contract(config, self.m["service"]) == self.target["composeContract"], "COMPOSE_DRIFT")
        records = [json.loads(p.read_bytes()) for p in self.work.parent.glob("*/journal.json")]
        approved = approved_images(self.p, records)
        require(approved[self.m["service"]] == self.m["previousImage"], "UNAPPROVED_PREVIOUS_IMAGE")
        for name in config["services"]:
            if name in SERVICES:
                require(config["services"][name]["image"] == approved[name], "UNAPPROVED_PEER_IMAGE")
        current = self.inspect()
        if self.m["service"] == "coach":
            for destination in ("/models", "/state/index"):
                require(any(m["Destination"] == destination and m["RW"] is False for m in current["Mounts"]),
                        "READONLY_MODEL_AND_INDEX_BIND_REQUIRED")
        require(current["State"].get("Health", {}).get("Status") == "healthy", "CURRENT_NOT_HEALTHY")
        require(current["Config"]["Image"] == self.m["previousImage"], "PREVIOUS_IMAGE_MISMATCH")
        require(runtime_contract(current) == self.target["runtimeContract"], "CURRENT_RUNTIME_DRIFT")
        require(config["services"][self.m["service"]]["image"] == self.m["previousImage"], "COMPOSE_IMAGE_DRIFT")
        require(not config["services"][self.m["service"]].get("build"), "NO_HOST_BUILD")
        # Preserve the exact original file, including interpolation and unrelated profiles.
        atomic(self.work / "original-compose", self.compose.read_bytes())
        candidate = {"services": {self.m["service"]: {"image": self.m["image"]}}}
        write_json(self.work / "override.json", candidate)
        resolved = self.render_config([self.work / 'override.json'])
        require(compose_contract(resolved, self.m["service"]) == compose_contract(config, self.m["service"]), "NON_IMAGE_CHANGE")
        # Persist an image-only edit by using the fully resolved Compose document. All paths must be absolute.
        write_json(self.work / "candidate-compose", resolved)
        self.snapshot = config

    def pull(self):
        # Temporary credentials outside journal; nothing stored in the normal Docker config.
        with tempfile.TemporaryDirectory(prefix="ai-ecr-") as directory:
            env = dict(os.environ, DOCKER_CONFIG=directory)
            token = command(["aws", "ecr", "get-login-password", "--region", "ap-northeast-2"])
            command(["docker", "login", "--username", "AWS", "--password-stdin", REGISTRY], env=env, data=token)
            for image in (self.m["previousImage"], self.m["image"]):
                command(["docker", "pull", image], env=env, timeout=1200)
                info = json.loads(command(["docker", "image", "inspect", image]))[0]
                require(info["Architecture"] == "amd64" and info["Os"] == "linux", "PLATFORM_MISMATCH")
            info = json.loads(command(["docker", "image", "inspect", self.m["image"]]))[0]
            require(info["Config"].get("Labels", {}).get("org.opencontainers.image.revision") == self.m["sourceSha"],
                    "IMAGE_SOURCE_MISMATCH")
        require(shutil.disk_usage(self.work).free >= self.p["minimumFreeBytes"], "DISK_HEADROOM_AFTER_PULL")

    def scan(self):
        repo, digest = self.m["image"].split("/", 1)[1].split("@")
        report = json.loads(command(["aws", "ecr", "describe-image-scan-findings", "--region", "ap-northeast-2",
                                     "--repository-name", repo, "--image-id", "imageDigest=" + digest,
                                     "--output", "json", "--no-paginate"]))
        scan_gate(self.m, report)
        write_json(self.work / "scan.json", report)

    def drain(self):
        command(["python3", str(Path(__file__).with_name("drain.py")), "close", self.p["privateIp"],
                 str(self.target["port"])])
        time.sleep(180)  # Let existing requests finish; NEW connections alone are rejected.

    def switch(self, rollback=False):
        raw = (self.work / ("original-compose" if rollback else "candidate-compose")).read_bytes()
        require(raw, "COMPOSE_SNAPSHOT_EMPTY")
        command(self.base + ["stop", "-t", "40", self.m["service"]], timeout=90)
        atomic(self.compose, raw)
        command(self.base + ["up", "-d", "--no-deps", "--no-build", "--pull", "never",
                             "--force-recreate", "--wait", "--wait-timeout", "600", self.m["service"]], timeout=680)

    def verify(self, rollback=False):
        self.protected()
        current = self.inspect()
        require(current["State"].get("Health", {}).get("Status") == "healthy", "CANDIDATE_NOT_HEALTHY")
        require(current["Config"]["Image"] == self.m["previousImage" if rollback else "image"], "WRONG_RUNNING_IMAGE")
        require(runtime_contract(current) == self.target["runtimeContract"], "CANDIDATE_RUNTIME_DRIFT")

    def open(self):
        command(["python3", str(Path(__file__).with_name("drain.py")), "open", self.p["privateIp"],
                 str(self.target["port"])])

    def validate_recovery(self, prior):
        original = self.work / "original-compose"
        require(original.is_file() and not original.is_symlink()
                and file_digest(original) == prior["snapshotHash"], "RECOVERY_SNAPSHOT_MISSING_OR_CHANGED")


def execute(host, work, manifest):
    journal = {"id": manifest["id"], "manifestHash": fingerprint(manifest), "manifest": manifest,
               "stage": "preflight", "paidCalls": 0,
               "createdNs": time.time_ns()}
    def save(stage):
        journal["stage"] = stage
        write_json(work / "journal.json", journal)
    def save_failure(stage):
        # A full/unavailable journal filesystem must not prevent restoring the traffic guard.
        try:
            save(stage)
        except OSError:
            pass  # Last durable journal stays unresolved; inspect it before any retry.
    save("preflight")
    draining = False
    try:
        host.preflight()
        host.pull()
        host.scan()
        journal["snapshotHash"] = file_digest(work / "original-compose")
        journal["trafficGuardStarted"] = True
        save("draining")  # Write before mutations, so an interrupted attempt is never mistaken for success.
        draining = True
        host.drain()
        save("switching")
        host.switch()
        host.verify()
        save("verified")
        host.open()
        save("completed")
    except BaseException as error:
        journal["failure"] = type(error).__name__  # no command stderr or secrets
        journal["failureStage"] = journal["stage"]
        if isinstance(error, ValueError) and re.fullmatch(r"[A-Z_]+(?::[a-z0-9_-]+)?", str(error)):
            journal["code"] = str(error)
        save_failure("failed")
        if draining:
            try:
                # open() may have succeeded before an exception or journal I/O failure.
                # Always re-establish the guard before any rollback stop/recreate.
                host.drain()
                host.switch(rollback=True)
                host.verify(rollback=True)
                host.open()
                save_failure("rolled_back")
            except BaseException as rollback_error:
                journal["rollbackFailure"] = type(rollback_error).__name__
                save_failure("recovery_required")  # Leave our traffic guard, images and all data intact.
        else:
            save_failure("rejected")
        raise
    return journal


def recover(host, work, manifest, prior):
    require(not (work / "recovered").exists(), "ALREADY_RECOVERED")
    require(prior["manifestHash"] == fingerprint(manifest)
            and prior["stage"] not in ("completed", "rolled_back", "rejected"), "RECOVERY_NOT_APPLICABLE")
    for other in work.parent.glob("*/journal.json"):
        if other.parent != work:
            require(json.loads(other.read_bytes())["createdNs"] < prior["createdNs"], "RECOVERY_SUPERSEDED")
    if prior.get("trafficGuardStarted"):
        host.validate_recovery(prior)
        host.drain()
        host.switch(rollback=True)
        host.verify(rollback=True)
        host.open()
    else:
        # A crash during read-only preflight/pull must not require a nonexistent backup or restart the API.
        host.verify(rollback=True)
    write_json(work / ("recovery-" + str(time.time_ns()) + ".json"), {"status": "rolled_back"})
    atomic(work / "recovered", b"true")


@contextlib.contextmanager
def exclusive(directory):
    import fcntl
    with (directory / "release.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--recover", action="store_true", help="Separately approved recovery; same manifest only")
    args = parser.parse_args()
    os.umask(0o077)
    require(os.geteuid() == 0, "ROOT_REQUIRED")
    raw = base64.b64decode(os.environ["SSM_Manifest"], validate=True)
    require(len(raw) <= 6000, "MANIFEST_TOO_LARGE")
    manifest = validate_manifest(json.loads(raw))
    policy = json.loads(trusted_file("/etc/hobbytree/ai-release.json").read_bytes())
    # Installation is a separate approval: root-only executor + policy + journal directory.
    root = trusted_directory("/var/lib/hobbytree-ai-release")
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(InterruptedError()))
    with exclusive(root):
        work = root / manifest["id"]
        if args.recover:
            prior = json.loads((work / "journal.json").read_bytes())
            host = DockerHost(policy, manifest, work)
            # Keep the original failure record verbatim.
            recover(host, work, manifest, prior)
        else:
            for old in root.glob("*/journal.json"):
                require(json.loads(old.read_bytes())["stage"] in ("completed", "rolled_back", "rejected")
                        or (old.parent / "recovered").is_file(), "UNRESOLVED_PREVIOUS_ATTEMPT")
            work.mkdir(mode=0o700, exist_ok=False)  # Never overwrite evidence or replay an attempt.
            execute(DockerHost(policy, manifest, work), work, manifest)
    print(json.dumps({"id": manifest["id"], "status": "recovered" if args.recover else "completed"}))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"status": "FAILED_CHECK_HOST_JOURNAL", "type": type(error).__name__}))
        raise SystemExit(1)
