"""Synthetic reports for the reviewed December image pair; no Docker or network."""
from datetime import datetime, timedelta, timezone
import unittest

import check_db_patch as patch


def fixture(previous):
    if previous:
        image = patch.read(patch.ROOT / 'data-contract-transition-review.json')['databaseImage'].split('@')[1]
    else:
        image = patch.read(patch.ROOT / 'security-refresh-20261214.json')['roles']['db']['imageId']
    packages = patch.read(patch.ROOT / 'fixtures/db-495-packages.json')
    os_rows, go_rows = [], []
    for kind, _, cve, pkg, version, level in patch.read(patch.ROOT / 'security-review.json')['images']['db']:
        rows = os_rows if kind == 'os-pkgs' else go_rows
        rows.append(dict(VulnerabilityID=cve, PkgName=pkg, InstalledVersion=version, Severity=level))
    for pkg, (old, new) in patch.PATCH.items():
        packages[pkg] = old if previous else new
        if not previous or pkg == 'postgresql-16-cron':
            continue
        for cve in (['107494', '124709'] if pkg in patch.OPENSSL else ['136270']):
            os_rows.append(dict(VulnerabilityID='CVE-2026-' + cve, PkgName=pkg,
                                InstalledVersion=old, FixedVersion=new, Severity='HIGH'))
    return dict(SchemaVersion=2, ArtifactType='container_image', Trivy=dict(Version='0.77.0'),
                CreatedAt='2026-12-15T12:05:00Z',
                Metadata=dict(ImageID=image, OS=dict(Family='debian', Name='13.8'), DiffIDs=['test']),
                Results=[dict(Class='os-pkgs', Type='debian', Vulnerabilities=os_rows,
                              Packages=[dict(Name=k, Version=v) for k, v in packages.items()]),
                         dict(Class='lang-pkgs', Type='gobinary', Vulnerabilities=go_rows)])


class DbPatchTest(unittest.TestCase):
    def setUp(self):
        self.old, self.new = fixture(True), fixture(False)
        self.now = datetime(2026, 12, 15, 12, 10, tzinfo=timezone.utc)
        self.db = dict(Version=2, UpdatedAt='2026-12-15T07:15:34Z',
                       DownloadedAt='2026-12-15T12:04:21Z', NextUpdate='2026-12-16T07:15:34Z')

    def check(self):
        return patch.compare(self.old, self.new, self.db, self.db.copy(), self.now)

    def test_exact_delta_is_review_only(self):
        self.assertEqual(self.check(), dict(status='REVIEW_ONLY', removedHigh=10,
                         residuals=dict(HIGH=65, CRITICAL=1), deploymentApproved=False, publicationApproved=False))

    def test_identity(self):
        for report in (self.old, self.new):
            with self.subTest(image=report['Metadata']['ImageID']), self.assertRaises(ValueError):
                patch.compare(report, report, self.db, self.db, self.now)

    def test_feed_mismatch(self):
        with self.assertRaisesRegex(ValueError, 'DIFFERENT_SCANNER_DATABASE'):
            patch.compare(self.old, self.new, self.db, dict(self.db, Version=1), self.now)

    def test_expired_review(self):
        self.now += timedelta(hours=12)
        with self.assertRaisesRegex(ValueError, 'REVIEW_EXPIRED_OR_FUTURE'):
            self.check()

    def test_missing_critical(self):
        result = self.new['Results'][0]
        result['Vulnerabilities'] = [v for v in result['Vulnerabilities'] if v['Severity'] != 'CRITICAL']
        with self.assertRaisesRegex(ValueError, 'RESIDUAL_DRIFT'):
            self.check()

    def test_fixed_version_available(self):
        self.new['Results'][0]['Vulnerabilities'][0]['FixedVersion'] = 'next'
        with self.assertRaisesRegex(ValueError, 'FIX_AVAILABLE'):
            self.check()

    def test_previous_finding_missing(self):
        self.old['Results'][0]['Vulnerabilities'].pop()
        with self.assertRaisesRegex(ValueError, 'PATCH_DELTA_DRIFT'):
            self.check()

    def test_cron_drift(self):
        pkg = next(p for p in self.new['Results'][0]['Packages'] if p['Name'] == 'postgresql-16-cron')
        pkg['Version'] = 'other'
        with self.assertRaisesRegex(ValueError, 'PACKAGE_DRIFT'):
            self.check()

    def test_truncated_inventory(self):
        self.old['Results'][0]['Packages'].pop()
        with self.assertRaisesRegex(ValueError, 'INCOMPLETE_DB_INVENTORY'):
            self.check()

    def test_shared_package_drift(self):
        for report in (self.old, self.new):
            next(p for p in report['Results'][0]['Packages'] if p['Name'] == 'base-files')['Version'] = 'other'
        with self.assertRaisesRegex(ValueError, 'PACKAGE_DRIFT'):
            self.check()

    def test_empty_fixed_version_equals_absent(self):
        self.old['Results'][0]['Vulnerabilities'][0]['FixedVersion'] = ''
        self.assertEqual(self.check()['removedHigh'], 10)

    def test_invalid_fixed_version(self):
        self.old['Results'][0]['Vulnerabilities'][0]['FixedVersion'] = False
        with self.assertRaisesRegex(ValueError, 'INVALID_FIXED_VERSION'):
            self.check()
