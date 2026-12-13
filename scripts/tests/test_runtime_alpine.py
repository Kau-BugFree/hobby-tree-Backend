"""Exercise actual APK comparisons in the runtime, plus portable inventory parsing."""
import hashlib
import tempfile
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('alpine_guard', ROOT / 'scripts/ci/check-runtime-alpine.py')
G = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(G)


class InventoryTests(unittest.TestCase):
    def test_final_record_without_separator_and_duplicate_rejection(self):
        self.assertEqual(G.installed_packages('P:musl\nV:1.2.6-r3'), {'musl': '1.2.6-r3'})
        for text in ('', 'P:musl\n', 'V:1-r0\n', 'P:a\nV:1-r0\n\nP:a\nV:2-r0', 'P:a\nP:b\nV:1-r0'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                G.installed_packages(text)

    def test_other_distro_or_branch_is_not_silently_accepted(self):
        G.validate_distro('ID=alpine\nVERSION_ID=3.24.4', '3.24')
        for text in ('ID=ubuntu\nVERSION_ID=22.04', 'ID=alpine\nVERSION_ID=3.23.9', 'ID=alpine\nVERSION_ID=3.24evil'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                G.validate_distro(text, '3.24')

    def test_java_vendor_major_patch_and_early_access_are_checked(self):
        G.validate_java('openjdk version "21.0.13.1"\nTemurin', '21.0.13.1')
        for value in ('17.0.20', '25.0.2', '21.0.12', '21.0.14-ea'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                G.validate_java('openjdk version "' + value + '"\nTemurin', '21.0.13.1')
        with self.assertRaises(ValueError):
            G.validate_java('openjdk version "21.0.14"\nOther vendor', '21.0.13.1')



class NativeProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        source = ROOT / 'scripts/security/native'
        for name in G.NATIVE_LOCK_HASHES:
            shutil.copyfile(source / name, self.base / name)
        self.targets = {}
        records = []
        for name in ('curl', 'libcurl.so.4.8.0', 'libexpat.so.1.14.0'):
            p = self.base / name
            p.write_bytes(('patched-fixture-' + name).encode())
            self.targets[name] = p
            records.append(hashlib.sha256(p.read_bytes()).hexdigest() + '  ' + name)
        (self.base / 'BINARY-SHA256SUMS').write_text('\n'.join(records))

    def test_git_source_locks_are_lf_and_match_runtime_guard(self):
        for name, digest in G.NATIVE_LOCK_HASHES.items():
            raw = (ROOT / 'scripts/security/native' / name).read_bytes()
            with self.subTest(name=name):
                self.assertNotIn(b'\r', raw)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)

    def test_tampered_source_provenance_rejected(self):
        G.validate_native(self.base, self.targets)
        (self.base / 'source-lock.json').write_text('{}')
        with self.assertRaises(ValueError):
            G.validate_native(self.base, self.targets)

    def test_replaced_binary_missing_or_traversing_inventory_rejected(self):
        self.targets['curl'].write_bytes(b'old-vulnerable-binary')
        with self.assertRaises(ValueError):
            G.validate_native(self.base, self.targets)
        for raw in ('', 'a' * 64 + '  ../curl', 'invalid  curl'):
            (self.base / 'BINARY-SHA256SUMS').write_text(raw)
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                G.validate_native(self.base, self.targets)

@unittest.skipUnless(shutil.which('apk'), 'Real Alpine APK comparator required')
class ApkRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.policy = json.loads((ROOT / 'scripts/ci/runtime-packages-alpine.json').read_text())
        cls.packages = G.installed_packages(Path('/lib/apk/db/installed').read_text())

    def test_actual_runtime_meets_all_reviewed_floors(self):
        G.validate_packages(self.policy['packages'], self.packages)

    def test_missing_required_packages_fail_individually(self):
        for package, minimum in self.policy['packages'].items():
            with self.subTest(package=package), self.assertRaises(ValueError):
                G.validate_packages({package: minimum}, {})

    def test_previous_core_revisions_are_rejected(self):
        previous = {'musl': '1.2.6-r2', 'busybox': '1.37.0-r31', 'curl': '8.22.0-r0',
                    'python3': '3.14.10-r0', 'libssl3': '3.5.9-r0', 'sqlite-libs': '3.54.0-r0'}
        for package, version in previous.items():
            with self.subTest(package=package), self.assertRaises(ValueError):
                G.validate_packages({package: self.policy['packages'][package]}, {package: version})

    def test_actual_apk_revision_order_and_comparator_error(self):
        self.assertEqual(G.compare_versions('1.2.3-r10', '1.2.3-r9'), '>')
        self.assertEqual(G.compare_versions('1.2.3-r1', '1.2.3-r1'), '=')
        with patch.object(G.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, '', 'error')):
            with self.assertRaises(ValueError):
                G.compare_versions('1.2.3-r1', '1.2.3-r0')


if __name__ == '__main__':
    unittest.main()
