"""CLI wire timestamps must retain identical scan gates and evidence expiry."""
import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from contracts import iso_time, scan_gate, scan_time
import ecr_scan_read as reader
import rehearsal_readiness as readiness
import test_rehearsal_readiness as readiness_fixture
from test_release import manifest, report


class ScanTimestampTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 29, 1, tzinfo=timezone.utc)

    def test_epoch_integer_float_fractional_and_iso_are_supported_only_for_scan(self):
        stamp = datetime(2026, 11, 29, tzinfo=timezone.utc).timestamp()
        for value in (int(stamp), stamp, stamp + 0.25, '2026-11-29T00:00:00Z',
                      '2026-11-29T09:00:00+09:00'):
            with self.subTest(value=value):
                raw = report()
                for field in ('imageScanCompletedAt', 'vulnerabilitySourceUpdatedAt'):
                    raw['imageScanFindings'][field] = value
                scan_gate(manifest(), raw, self.now)

    def test_invalid_values_fail_with_fixed_value_errors(self):
        for value in (None, True, False, float('nan'), float('inf'), -float('inf'), 10**1000,
                      '1795910400', '2026-11-29T00:00:00', {}, []):
            with self.subTest(value=repr(value)[:40]), self.assertRaises(ValueError):
                scan_time(value)

    def test_epoch_does_not_bypass_stale_future_or_twenty_four_hour_boundary(self):
        for age, allowed in ((timedelta(hours=24), True),
                             (timedelta(hours=24, microseconds=1), False),
                             (timedelta(microseconds=-1), False)):
            for field in ('imageScanCompletedAt', 'vulnerabilitySourceUpdatedAt'):
                with self.subTest(age=age, field=field):
                    raw = report()
                    raw['imageScanFindings'][field] = (self.now-age).timestamp()
                    if allowed:
                        scan_gate(manifest(), raw, self.now)
                    else:
                        with self.assertRaisesRegex(ValueError, 'SCAN_STALE'):
                            scan_gate(manifest(), raw, self.now)

    def test_review_expiry_remains_iso_and_not_numeric(self):
        m = manifest(); m['reviewExpiresAt'] = self.now.timestamp()+3600
        with self.assertRaisesRegex(ValueError, 'SCAN_TIME_FORMAT'):
            scan_gate(m, report(), self.now)
        with self.assertRaises(ValueError):
            iso_time(True)

    def test_epoch_does_not_bypass_exact_digest_pagination_or_unreviewed_findings(self):
        for kind in ('digest', 'page', 'finding'):
            raw = report()
            raw['imageScanFindings']['imageScanCompletedAt'] = self.now.timestamp()
            if kind == 'digest': raw['imageId']['imageDigest'] = 'sha256:'+'e'*64
            elif kind == 'page': raw['nextToken'] = 'more'
            else:
                raw['imageScanFindings'].update(findingSeverityCounts={'LOW': 1}, findings=[
                    dict(name='CVE-test', severity='LOW', attributes=[
                        {'key': 'package_name', 'value': 'test'}, {'key': 'package_version', 'value': '1'}])])
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                scan_gate(manifest(), raw, self.now)


class TimestampConsumersTests(unittest.TestCase):
    def test_reader_keeps_numeric_original_and_uses_earliest_timestamp_for_expiry(self):
        now = datetime.now(timezone.utc)
        m = manifest(); m['reviewExpiresAt'] = (now+timedelta(days=1)).isoformat()
        raw = report()
        raw['imageScanFindings']['imageScanCompletedAt'] = now.timestamp()
        earlier = now-timedelta(hours=2)
        raw['imageScanFindings']['vulnerabilitySourceUpdatedAt'] = earlier.timestamp()
        reply = subprocess.CompletedProcess([], 0, json.dumps(raw).encode(), b'')
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'result'
            with patch.object(reader, 'capture', return_value=reply):
                result = reader.collect(m, 'synthetic-only', out)
            self.assertTrue(result['passed'])
            self.assertEqual(datetime.fromisoformat(result['expiresAt']), earlier+timedelta(hours=24))
            self.assertEqual(json.loads((out/'scan.json').read_text()), raw)
            self.assertEqual((out/'stdout.bin').read_bytes(), reply.stdout)

    def test_reader_failure_preserves_wire_evidence_and_failed_result(self):
        now = datetime.now(timezone.utc)
        m = manifest(); m['reviewExpiresAt'] = (now+timedelta(days=1)).isoformat()
        raw = report(); raw['imageScanFindings']['imageScanCompletedAt'] = (now-timedelta(days=2)).timestamp()
        reply = subprocess.CompletedProcess([], 0, json.dumps(raw).encode(), b'')
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'failed'
            with patch.object(reader, 'capture', return_value=reply), self.assertRaisesRegex(ValueError, 'SCAN_STALE'):
                reader.collect(m, 'synthetic-only', out)
            self.assertEqual((out/'stdout.bin').read_bytes(), reply.stdout)
            self.assertFalse(json.loads((out/'result.json').read_text())['passed'])

    def test_readiness_checks_numeric_scan_expiry_for_entire_window(self):
        fixture = readiness_fixture.ReadinessTest(); fixture.setUp()
        for _, scan in fixture.evidence.values():
            for key in ('imageScanCompletedAt', 'vulnerabilitySourceUpdatedAt'):
                scan['imageScanFindings'][key] = fixture.now.timestamp()
        valid = readiness.assess(fixture.host, fixture.evidence, now=fixture.now)
        self.assertEqual(valid['status'], 'CAPTURED_INPUTS_VALID')
        fixture.evidence['old'][1]['imageScanFindings']['imageScanCompletedAt'] = (fixture.now-timedelta(hours=23)).timestamp()
        blocked = readiness.assess(fixture.host, fixture.evidence, minutes=90, now=fixture.now)
        self.assertIn('old:SCAN_EXPIRES_DURING_WINDOW', blocked['blockingReasons'])
        self.assertFalse(blocked['hostExecutionApproved'])
        self.assertFalse(blocked['productionActivationApproved'])


if __name__ == '__main__':
    unittest.main()
