import copy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import runner

from contracts import (REGISTRY, approved_images, compose_contract, fingerprint, runtime_contract, scan_gate, validate_manifest)
from dispatch import manifest_path
from drain import rules
from runner import DockerHost, atomic, execute, exclusive, recover, tree_digest


def manifest():
    return {"version": 1, "id": "test-1", "service": "coach", "sourceSha": "a" * 40,
            "image": REGISTRY + "/hobbytree/ai-coach@sha256:" + "b" * 64,
            "previousImage": REGISTRY + "/hobbytree/ai-coach@sha256:" + "c" * 64,
            "dataContract": "d" * 64, "reviewedFindings": [], "reviewExpiresAt": "2026-12-01T00:00:00Z"}


def report():
    return {"registryId": REGISTRY.split(".")[0], "repositoryName": "hobbytree/ai-coach",
            "imageId": {"imageDigest": "sha256:" + "b" * 64}, "imageScanStatus": {"status": "COMPLETE"},
            "imageScanFindings": {"imageScanCompletedAt": "2026-11-29T00:00:00Z",
                                  "vulnerabilitySourceUpdatedAt": "2026-11-29T00:00:00Z",
                                  "findings": [], "findingSeverityCounts": {}}}


class ContractsTest(unittest.TestCase):
    def test_manifest_rejects_database_tags_cross_repository_and_unknown_fields(self):
        validate_manifest(manifest())
        for field, value in [("service", "catalog-db"), ("image", "test:latest"),
                             ("sourceSha", "main"), ("image", manifest()["previousImage"]),
                             ("id", "../other"), ("dataContract", ""), ("paidProbe", True)]:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                m = manifest(); m[field] = value
                validate_manifest(m)

    def test_scan_valid_and_closed_failures(self):
        now = datetime(2026, 11, 29, 1, tzinfo=timezone.utc)
        scan_gate(manifest(), report(), now)
        for mutate in [lambda r: r.update(nextToken="next"),
                       lambda r: r.update(registryId="000000000000"),
                       lambda r: r["imageScanStatus"].update(status="IN_PROGRESS"),
                       lambda r: r["imageScanFindings"].update(findingSeverityCounts={"HIGH": 1}),
                       lambda r: r["imageScanFindings"].update(vulnerabilitySourceUpdatedAt="2026-11-01T00:00:00Z")]:
            r = report(); mutate(r)
            with self.assertRaises(ValueError): scan_gate(manifest(), r, now)
        with self.assertRaises(ValueError): scan_gate(manifest(), report(), now + timedelta(days=3))

    def test_review_does_not_hide_new_vulnerability(self):
        r = report(); s = r["imageScanFindings"]
        s["findingSeverityCounts"] = {"HIGH": 1}
        s["findings"] = [{"name": "CVE-TEST", "severity": "HIGH", "attributes": [
            {"key": "package_name", "value": "libtest"}, {"key": "package_version", "value": "1"}]}]
        now = datetime(2026, 11, 29, 1, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, "UNREVIEWED"): scan_gate(manifest(), r, now)
        m = manifest(); m["reviewedFindings"] = [["CVE-TEST", "libtest", "1", "HIGH"]]
        scan_gate(m, r, now)
        s["findings"][0]["attributes"].append({"key": "fixed_in", "value": "2"})
        with self.assertRaisesRegex(ValueError, "FIX_REVIEW"): scan_gate(m, r, now)

    def test_only_target_image_can_change(self):
        before = {"services": {"coach": {"image": "old", "volumes": ["/state:/state"]},
                               "catalog-db": {"image": "db"}}}
        after = copy.deepcopy(before); after["services"]["coach"]["image"] = "new"
        self.assertEqual(compose_contract(before, "coach"), compose_contract(after, "coach"))
        after["services"]["catalog-db"]["image"] = "new-db"
        self.assertNotEqual(compose_contract(before, "coach"), compose_contract(after, "coach"))

    def test_approved_peer_image_does_not_break_alternating_releases(self):
        before = {"services": {"coach": {"image": "old"}, "recommender": {"image": "rec"}}}
        after = copy.deepcopy(before); after["services"]["coach"]["image"] = "new"
        self.assertEqual(compose_contract(before, "recommender"), compose_contract(after, "recommender"))
        m = manifest()
        policy = {"services": {"coach": {"initialImage": m["previousImage"]}}}
        record = {"stage": "completed", "manifest": m, "manifestHash": fingerprint(m), "createdNs": 1}
        self.assertEqual(approved_images(policy, [record])["coach"], m["image"])
        record["stage"] = "rolled_back"
        self.assertEqual(approved_images(policy, [record])["coach"], m["previousImage"])
        record["stage"] = "completed"; record["manifestHash"] = "tampered"
        with self.assertRaises(ValueError): approved_images(policy, [record])
        after = copy.deepcopy(before); after["services"]["coach"]["volumes"] = ["/other:/state"]
        self.assertNotEqual(compose_contract(before, "coach"), compose_contract(after, "coach"))

    def test_runtime_ignores_mount_order_but_not_content(self):
        a = {"Config": {"Env": ["B=2", "A=1"]}, "HostConfig": {"Memory": 1}, "Mounts": [
            {"Destination": "/state", "Source": "/old", "RW": True},
            {"Destination": "/models", "Source": "/models", "RW": False}]}
        b = copy.deepcopy(a); b["Mounts"].reverse(); b["Config"]["Env"].reverse()
        self.assertEqual(runtime_contract(a), runtime_contract(b))
        b["Mounts"][0]["RW"] = True
        self.assertNotEqual(runtime_contract(a), runtime_contract(b))

    def test_paths_and_traffic_allowlist(self):
        for value in ("../x", "x;id", "A", "", "x/y"):
            with self.assertRaises(ValueError): manifest_path(value)
        self.assertIn("NEW", rules("10.0.1.1", 8003))
        for ip, port in [("8.8.8.8", 8003), ("10.0.1.1", 5432)]:
            with self.assertRaises(ValueError): rules(ip, port)

    def test_asset_tree_detects_additions_and_mutations(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); (root / "index").write_bytes(b"index")
            original = tree_digest(root)
            (root / "extra").write_bytes(b"extra")
            self.assertNotEqual(original, tree_digest(root))
            (root / "extra").unlink()
            self.assertEqual(original, tree_digest(root))
            (root / "index").write_bytes(b"changed")
            self.assertNotEqual(original, tree_digest(root))


class FakeHost:
    def __init__(self, root, fail=None, rollback_fail=False):
        self.root, self.fail, self.rollback_fail = root, fail, rollback_fail
        self.events, self.image, self.guard = [], "old", False
        (root / "sessions").write_bytes(b"original")
        (root / "model").write_bytes(b"model")

    def step(self, name):
        self.events.append(name)
        if self.fail == name:
            self.fail = None  # One injected failure; recovery can exercise its independent path.
            raise ValueError("INJECTED_FAILURE")
    def preflight(self): self.step("preflight")
    def pull(self): self.step("pull")
    def scan(self): self.step("scan")
    def validate_recovery(self, prior):
        self.step("validate_snapshot")
    def drain(self):
        self.guard = True; self.step("drain")
    def switch(self, rollback=False):
        if rollback:
            self.events.append("rollback")
            if self.rollback_fail: raise ValueError("RECOVERY_FAILED")
            self.image = "old"
        else:
            self.image = "new"
            (self.root / "sessions").write_bytes(b"original plus new dialogue")
            self.step("switch")
    def verify(self, rollback=False): self.step("rollback_verify" if rollback else "verify")
    def open(self):
        self.guard = False; self.step("open")


class StateMachineTest(unittest.TestCase):
    def run_case(self, fail=None, rollback_fail=False):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); host = FakeHost(root, fail, rollback_fail)
            (root / "original-compose").write_bytes(b"original")
            if fail:
                with self.assertRaises(ValueError): execute(host, root, manifest())
            else: execute(host, root, manifest())
            journal = json.loads((root / "journal.json").read_bytes())
            self.assertEqual((root / "model").read_bytes(), b"model")
            if "switch" in host.events:
                self.assertEqual((root / "sessions").read_bytes(), b"original plus new dialogue")
            return host, journal

    def test_success(self):
        host, journal = self.run_case()
        self.assertEqual(journal["stage"], "completed")
        self.assertFalse(host.guard)
        self.assertNotIn("rollback", host.events)

    def test_preflight_pull_scan_failure_never_drains(self):
        for stage in ("preflight", "pull", "scan"):
            with self.subTest(stage=stage):
                host, journal = self.run_case(stage)
                self.assertEqual(journal["stage"], "rejected")
                self.assertNotIn("drain", host.events)

    def test_switch_or_health_failure_preserves_new_dialogue_and_rolls_back(self):
        for stage in ("drain", "switch", "verify", "open"):
            with self.subTest(stage=stage):
                host, journal = self.run_case(stage)
                self.assertEqual(journal["stage"], "rolled_back")
                self.assertEqual(journal["code"], "INJECTED_FAILURE")
                self.assertEqual(host.image, "old")
                self.assertFalse(host.guard)
                self.assertEqual(host.events[host.events.index("rollback") - 1], "drain")

    def test_failure_after_open_reinstalls_guard_even_if_rollback_fails(self):
        host, journal = self.run_case("open", rollback_fail=True)
        self.assertTrue(host.guard)
        self.assertEqual(journal["stage"], "recovery_required")

    def test_journal_failure_after_open_still_guards_and_restores(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); host = FakeHost(root)
            (root / "original-compose").write_bytes(b"original")
            original = runner.write_json
            def write(path, value):
                if value["stage"] in ("completed", "failed", "rolled_back"):
                    raise OSError("disk unavailable")
                original(path, value)
            with patch("runner.write_json", side_effect=write), self.assertRaises(OSError):
                execute(host, root, manifest())
            self.assertEqual(host.image, "old")
            self.assertEqual(host.events[host.events.index("rollback") - 1], "drain")
            self.assertEqual(json.loads((root / "journal.json").read_bytes())["stage"], "verified")

    def test_failed_rollback_leaves_guard_and_evidence(self):
        host, journal = self.run_case("verify", rollback_fail=True)
        self.assertEqual(journal["stage"], "recovery_required")
        self.assertTrue(host.guard)
        self.assertEqual(journal["manifestHash"], fingerprint(manifest()))

    def test_recovery_before_mutation_does_not_restart_and_retains_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp); host = FakeHost(work)
            prior = {"manifestHash": fingerprint(manifest()), "stage": "preflight", "createdNs": 1}
            raw = json.dumps(prior).encode(); (work / "journal.json").write_bytes(raw)
            recover(host, work, manifest(), prior)
            self.assertEqual(host.events, ["rollback_verify"])
            self.assertEqual((work / "journal.json").read_bytes(), raw)
            self.assertTrue((work / "recovered").exists())
            with self.assertRaisesRegex(ValueError, "ALREADY_RECOVERED"):
                recover(host, work, manifest(), prior)
            self.assertEqual(host.events, ["rollback_verify"])

    def test_recovery_after_mutation_preserves_new_dialogue_and_requires_same_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp); host = FakeHost(work)
            prior = {"manifestHash": fingerprint(manifest()), "stage": "switching", "trafficGuardStarted": True,
                     "createdNs": 1}
            host.switch(); host.events.clear()
            altered = manifest(); altered["id"] = "different"
            with self.assertRaises(ValueError): recover(host, work, altered, prior)
            self.assertEqual(host.events, [])
            recover(host, work, manifest(), prior)
            self.assertEqual(host.events, ["validate_snapshot", "drain", "rollback", "rollback_verify", "open"])
            self.assertEqual((work / "sessions").read_bytes(), b"original plus new dialogue")

    def test_superseded_recovery_never_drains(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); work = root / "old"; work.mkdir()
            newer = root / "new"; newer.mkdir()
            (newer / "journal.json").write_text(json.dumps({"createdNs": 2, "stage": "completed"}))
            host = FakeHost(work)
            prior = {"manifestHash": fingerprint(manifest()), "stage": "switching", "createdNs": 1}
            with self.assertRaisesRegex(ValueError, "SUPERSEDED"): recover(host, work, manifest(), prior)
            self.assertEqual(host.events, [])

    def test_missing_snapshot_never_stops_service(self):
        with tempfile.TemporaryDirectory() as temp:
            host = DockerHost.__new__(DockerHost); host.work = Path(temp)
            host.base = ["docker", "compose"]; host.m = manifest()
            with patch("runner.command") as call, self.assertRaises(FileNotFoundError):
                host.switch(rollback=True)
            call.assert_not_called()

    def test_lock_excludes_other_process(self):
        with tempfile.TemporaryDirectory() as temp:
            with exclusive(Path(temp)):
                p = subprocess.run(["python3", "-c", "from pathlib import Path; from runner import exclusive; "
                                    "\nwith exclusive(Path(" + repr(temp) + ")): pass"], capture_output=True,
                                   env=dict(os.environ, PYTHONPATH=str(Path(__file__).parent.resolve())))
                self.assertNotEqual(p.returncode, 0)
                self.assertIn(b"BlockingIOError", p.stderr)

    def test_atomic_preserves_exact_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "compose"
            atomic(path, b"original\r\n"); atomic(path, b"new\n")
            self.assertEqual(path.read_bytes(), b"new\n")

    def test_compose_switch_only_touches_selected_service(self):
        with tempfile.TemporaryDirectory() as temp:
            h = DockerHost.__new__(DockerHost); h.work = Path(temp); h.m = manifest()
            h.compose = h.work / "live"; h.base = ["docker", "compose"]
            (h.work / "candidate-compose").write_bytes(b"candidate")
            (h.work / "original-compose").write_bytes(b"original")
            with patch("runner.command", return_value=b"") as call:
                h.switch(); h.switch(rollback=True)
                self.assertEqual(h.compose.read_bytes(), b"original")
                for args, kwargs in call.call_args_list:
                    self.assertEqual(args[0][-1], "coach")
                    self.assertNotIn("down", args[0])
                    if "up" in args[0]: self.assertIn("--no-deps", args[0])


if __name__ == "__main__":
    unittest.main()
