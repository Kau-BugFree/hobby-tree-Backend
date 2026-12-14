from datetime import datetime, timezone
import copy
import unittest

from check_scan_freshness import validate


class ScanFreshness(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 14, 14, tzinfo=timezone.utc)
        self.report = {'Trivy': {'Version': '0.77.0'}, 'CreatedAt': '2026-12-14T13:00:00Z'}
        self.metadata = {'Version': 2, 'UpdatedAt': '2026-12-14T12:00:00Z',
                         'NextUpdate': '2026-12-15T12:00:00Z',
                         'DownloadedAt': '2026-12-14T13:00:00Z'}

    def test_fresh_evidence(self):
        validate(self.report, self.metadata, self.now)

    def test_stale_future_naive_or_missing_report_time(self):
        for value in ('2026-12-12T13:00:00Z', '2026-12-15T13:00:00Z', '2026-12-14T13:00:00', 'bad'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate({**self.report, 'CreatedAt': value}, self.metadata, self.now)
        with self.assertRaises(KeyError):
            validate({'Trivy': {'Version': '0.77.0'}}, self.metadata, self.now)

    def test_stale_or_future_db_and_download(self):
        for key in ('UpdatedAt', 'DownloadedAt'):
            for value in ('2026-12-11T13:00:00Z', '2026-12-15T13:00:00Z'):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    validate(self.report, {**self.metadata, key: value}, self.now)

    def test_expired_invalid_or_missing_db_metadata(self):
        for changes in ({'NextUpdate': '2026-12-14T13:30:00Z'},
                        {'NextUpdate': '2026-12-14T11:00:00Z'}, {'Version': 1}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate(self.report, {**self.metadata, **changes}, self.now)
        with self.assertRaises(ValueError):
            validate(self.report, {}, self.now)

    def test_scanner_cannot_be_downgraded_or_omitted(self):
        for version in ('0.76.2', '0.78.0', None):
            report = copy.deepcopy(self.report)
            report['Trivy']['Version'] = version
            with self.assertRaisesRegex(ValueError, 'UNREVIEWED_SCANNER'):
                validate(report, self.metadata, self.now)
