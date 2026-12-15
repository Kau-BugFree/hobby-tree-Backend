"""Offline contract tests. The normal CI job has no private registry access."""
from datetime import datetime, timedelta, timezone
import unittest

import check_db_hardening as hard
from test_db_patch import fixture


class HardeningTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 15, 12, 10, tzinfo=timezone.utc)
        self.feed = dict(Version=2, UpdatedAt='2026-12-15T07:15:34Z',
                         DownloadedAt='2026-12-15T12:04:21Z', NextUpdate='2026-12-16T07:15:34Z')
        self.base = dict(Id=hard.BASE, RootFS=dict(Layers=['base']), Config={'Cmd': ['postgres']})
        self.image = dict(Id='sha256:' + 'a' * 64, Os='linux', Architecture='amd64',
                          RootFS=dict(Layers=['base', 'patch']), Config={'Cmd': ['postgres']})
        self.report = fixture(False)
        self.report['Metadata'].update(ImageID=self.image['Id'], DiffIDs=['base', 'patch'])
        self.os = self.report['Results'][0]
        self.os['Packages'] = [p for p in self.os['Packages'] if p['Name'] != 'less']

    def verify(self):
        return hard.verify_reports(self.base, self.image, self.report, self.feed, self.now)

    def test_build_uses_reviewed_database(self):
        source = (hard.ROOT / 'db-hardening/Dockerfile').read_text(encoding='utf8')
        self.assertEqual([line.split('@')[-1] for line in source.splitlines()
                          if line.startswith('FROM ')], [hard.BASE])
        self.assertIn('RUN --network=none', source)
        for module, (version, _) in hard.MODULES.items():
            self.assertIn(f"install_module {module[:-3].replace('/', '-')}-{version} {module}", source)

    def test_residual_is_visible(self):
        self.assertEqual(self.verify(), {'HIGH': 65, 'CRITICAL': 1})

    def test_parent_or_config_change(self):
        for key, value in [('Config', {'Cmd': ['other']}), ('Architecture', 'arm64'),
                           ('RootFS', dict(Layers=['other', 'patch'])), ('Id', hard.BASE)]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'DB_PARENT_OR_RUNTIME_DRIFT'):
                hard.verify_reports(self.base, {**self.image, key: value}, self.report, self.feed, self.now)

    def test_mismatched_layer(self):
        self.report['Metadata']['DiffIDs'].pop()
        with self.assertRaisesRegex(ValueError, 'DB_LAYER_DRIFT'):
            self.verify()

    def test_previous_scan(self):
        self.report['Metadata']['ImageID'] = hard.BASE
        with self.assertRaisesRegex(ValueError, 'SCAN_IMAGE_OR_FORMAT_MISMATCH'):
            self.verify()

    def test_less_returned(self):
        self.os['Packages'].append(dict(Name='less', Version='668-1'))
        with self.assertRaisesRegex(ValueError, 'DB_PACKAGE_DRIFT'):
            self.verify()

    def test_critical_missing(self):
        self.os['Vulnerabilities'] = [v for v in self.os['Vulnerabilities'] if v['Severity'] != 'CRITICAL']
        with self.assertRaisesRegex(ValueError, 'DB_RESIDUAL_DRIFT'):
            self.verify()

    def test_review_expired(self):
        self.now += timedelta(hours=12)
        with self.assertRaisesRegex(ValueError, 'REVIEW_EXPIRED_OR_FUTURE'):
            self.verify()

    def test_module_path_or_taint_drift(self):
        def run(image, command, *args):
            if command == 'perl':
                site = '/usr/share/perl/5.40/' if '-T' in args else hard.SITE
                return '2.23 ' + site + 'File/Path.pm'
        with self.assertRaisesRegex(ValueError, 'DB_MODULE_LOAD_DRIFT'):
            hard.verify_runtime('fixture', run)

    def test_wrong_module_hash(self):
        def run(image, command, *args):
            if command == 'perl':
                return '2.23 ' + hard.SITE + 'File/Path.pm'
            return 'wrong'
        with self.assertRaisesRegex(ValueError, 'DB_MODULE_HASH_DRIFT'):
            hard.verify_runtime('fixture', run)


if __name__ == '__main__':
    unittest.main()
