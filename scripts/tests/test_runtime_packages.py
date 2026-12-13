"""Exercise the real shell guard and Debian version comparator without APT/AWS."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
GUARD = ROOT / 'scripts/ci/check-runtime-packages.sh'


@unittest.skipUnless(os.name == 'posix' and shutil.which('dpkg'), 'Linux dpkg required')
class RuntimePackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        # Independent fixture: changing a production floor must update this reviewed baseline.
        self.versions = dict(
            apt='2.4.15ubuntu0.1', **{
                'libapt-pkg6.0': '2.4.15ubuntu0.1', 'libpcre2-8-0': '10.39-3ubuntu0.2',
                'perl-base': '5.34.0-3ubuntu1.10', 'libc6': '2.35-0ubuntu3.19',
                'libc-bin': '2.35-0ubuntu3.19', 'locales': '2.35-0ubuntu3.19',
                'libssl3': '3.0.2-0ubuntu1.31', 'openssl': '3.0.2-0ubuntu1.31',
                'libkrb5-3': '1.19.2-2ubuntu0.12',
                'libkrb5support0': '1.19.2-2ubuntu0.12', 'libgssapi-krb5-2': '1.19.2-2ubuntu0.12',
                'libk5crypto3': '1.19.2-2ubuntu0.12', 'libexpat1': '2.4.7-1ubuntu0.13',
                'libsasl2-2': '2.1.27+dfsg2-3ubuntu1.4',
                'libsasl2-modules-db': '2.1.27+dfsg2-3ubuntu1.4',
                'libssh-4': '0.9.6-2ubuntu0.22.04.9', 'libnghttp2-14': '1.43.0-1ubuntu0.5',
                'libsqlite3-0': '3.37.2-2ubuntu0.10', 'sqlite3': '3.37.2-2ubuntu0.10',
                'login': '1:4.8.1-2ubuntu2.3', 'passwd': '1:4.8.1-2ubuntu2.3',
                'libtinfo6': '6.3-2ubuntu0.4', 'libncurses6': '6.3-2ubuntu0.4',
                'libncursesw6': '6.3-2ubuntu0.4', 'ncurses-base': '6.3-2ubuntu0.4',
                'gcc-12-base': '12.3.0-1ubuntu1~22.04.4', 'libgcc-s1': '12.3.0-1ubuntu1~22.04.4',
                'libstdc++6': '12.3.0-1ubuntu1~22.04.4',
                'ncurses-bin': '6.3-2ubuntu0.4', 'tar': '1.34+dfsg-1ubuntu0.1.22.04.7',
                'python3.10': '3.10.12-1~22.04.19', 'python3.10-minimal': '3.10.12-1~22.04.19',
                'libpython3.10-minimal': '3.10.12-1~22.04.19',
                'libpython3.10-stdlib': '3.10.12-1~22.04.19'})
        query = self.directory / 'dpkg-query'
        query.write_text('''#!/usr/bin/env python3
import json, os, sys
values = json.loads(os.environ['TEST_PACKAGES'])
value = values.get(sys.argv[-1])
if value is None: sys.exit(1)
print(value)
''')
        query.chmod(0o755)

    def run_guard(self, overrides=None):
        packages = {key: 'installed ' + value for key, value in self.versions.items()}
        packages.update(overrides or {})
        env = dict(os.environ, PATH=str(self.directory) + os.pathsep + os.environ['PATH'],
                   TEST_PACKAGES=json.dumps(packages))
        return subprocess.run(['sh', str(GUARD)], env=env, capture_output=True, text=True)

    def test_exact_security_floors_pass(self):
        result = self.run_guard()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.splitlines()), len(self.versions))

    def test_patched_libc_does_not_hide_stale_locales_or_openssl(self):
        # Reproduce the failed ECR image: the libc floor alone was insufficient.
        for package, version in {'locales': '2.35-0ubuntu3.15',
                                 'libssl3': '3.0.2-0ubuntu1.30',
                                 'openssl': '3.0.2-0ubuntu1.30'}.items():
            with self.subTest(package=package):
                result = self.run_guard({package: 'installed ' + version})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('RUNTIME_PACKAGE_REJECTED ' + package, result.stderr)

    def test_sqlite_library_and_cli_must_both_be_patched(self):
        # Reproduce the rejected image and reject a partial fix of either package.
        old = 'installed 3.37.2-2ubuntu0.8'
        for overrides in ({'libsqlite3-0': old, 'sqlite3': old},
                          {'libsqlite3-0': old}, {'sqlite3': old}):
            with self.subTest(overrides=overrides):
                self.assertNotEqual(self.run_guard(overrides).returncode, 0)
        for package in ('libsqlite3-0', 'sqlite3'):
            with self.subTest(package=package):
                self.assertNotEqual(self.run_guard({package: 'installed 3.37.2-2ubuntu0.9'}).returncode, 0)
                self.assertEqual(self.run_guard({package: 'installed 3.37.2-2ubuntu0.11'}).returncode, 0)

    def test_absent_sqlite_cli_is_allowed_but_library_is_required(self):
        result = self.run_guard({'sqlite3': None})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('sqlite3 absent (optional CLI)', result.stdout)
        self.assertNotEqual(self.run_guard({'sqlite3': None, 'libsqlite3-0': None}).returncode, 0)
        self.assertNotEqual(self.run_guard({'sqlite3': 'config-files 3.37.2-2ubuntu0.10'}).returncode, 0)

    def test_rejected_image_shadow_ncurses_and_tar_versions_fail_independently(self):
        # Actual versions from the rejected 1781677 image. Upgrading one binary
        # must not hide stale siblings or ECR's source-package finding.
        rejected = {'login': '1:4.8.1-2ubuntu2.2', 'passwd': '1:4.8.1-2ubuntu2.2',
                    'libtinfo6': '6.3-2ubuntu0.3', 'libncurses6': '6.3-2ubuntu0.3',
                    'libncursesw6': '6.3-2ubuntu0.3', 'ncurses-base': '6.3-2ubuntu0.3',
                    'ncurses-bin': '6.3-2ubuntu0.3', 'tar': '1.34+dfsg-1ubuntu0.1.22.04.6'}
        for package, version in rejected.items():
            with self.subTest(package=package):
                result = self.run_guard({package: 'installed ' + version})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('RUNTIME_PACKAGE_REJECTED ' + package, result.stderr)

    def test_operating_image_glibc_expat_and_python_are_rejected(self):
        rejected = {'libc6': '2.35-0ubuntu3.18', 'libc-bin': '2.35-0ubuntu3.18',
                    'locales': '2.35-0ubuntu3.18', 'libexpat1': '2.4.7-1ubuntu0.11',
                    'python3.10': '3.10.12-1~22.04.18',
                    'python3.10-minimal': '3.10.12-1~22.04.18',
                    'libpython3.10-minimal': '3.10.12-1~22.04.18',
                    'libpython3.10-stdlib': '3.10.12-1~22.04.18'}
        for package, version in rejected.items():
            with self.subTest(package=package):
                result = self.run_guard({package: 'installed ' + version})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('RUNTIME_PACKAGE_REJECTED ' + package, result.stderr)

    def test_shadow_epoch_is_not_discarded(self):
        self.assertNotEqual(self.run_guard({'login': 'installed 4.8.1-2ubuntu2.3'}).returncode, 0)
        self.assertEqual(self.run_guard({'login': 'installed 1:4.8.1-2ubuntu2.4'}).returncode, 0)

    def test_lower_missing_and_unconfigured_packages_fail(self):
        for package in self.versions:
            for value in ('installed 0.0', None, 'config-files 999:99.0'):
                if package == 'sqlite3' and value is None:
                    continue  # The unused CLI need not be installed.
                with self.subTest(package=package, value=value):
                    self.assertNotEqual(self.run_guard({package: value}).returncode, 0)

    def test_debian_revision_ordering_and_future_security_update(self):
        self.assertNotEqual(self.run_guard({'libexpat1': 'installed 2.4.7-1ubuntu0.9'}).returncode, 0)
        self.assertEqual(self.run_guard({'libexpat1': 'installed 2.4.7-1ubuntu0.14'}).returncode, 0)

    def test_immediately_previous_security_revision_is_rejected_for_every_package(self):
        # Exercise behavior instead of merely matching the shell script's text.
        # Along with exact-floor success, this detects accidentally lowered floors.
        for package, version in self.versions.items():
            prefix, revision = re.fullmatch(r'(.*?)(\d+)', version).groups()
            self.assertGreater(int(revision), 0)
            previous = prefix + str(int(revision) - 1)
            with self.subTest(package=package, previous=previous):
                self.assertNotEqual(self.run_guard({package: 'installed ' + previous}).returncode, 0)


if __name__ == '__main__':
    unittest.main()
