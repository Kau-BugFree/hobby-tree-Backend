import json
from pathlib import Path
import unittest

from check_ecr_scan import timestamp, validate, validate_candidate

ROOT = Path(__file__).resolve().parent


class CandidateReview(unittest.TestCase):
    def setUp(self):
        self.policy = json.loads((ROOT / 'ecr-security-review.json').read_text(encoding='utf8'))
        self.candidate = self.policy['candidateReview']
        self.window = self.candidate['roleReviews']['api']
        self.args = dict(registry=self.candidate['registryId'], repository='hobbytree/ai-items',
                         digest=self.window['manifestDigest'], role='api',
                         now=timestamp('2026-12-15T11:00:00Z'))
        findings = [
            dict(name=name, severity=severity, attributes=[
                dict(key='package_name', value=package), dict(key='package_version', value=version)])
            for name, package, version, severity in self.candidate['images']['api']
        ]
        self.scan = dict(imageScanCompletedAt='2026-12-15T10:14:45Z',
                         vulnerabilitySourceUpdatedAt='2026-12-15T10:14:45Z',
                         findings=findings, findingSeverityCounts=dict(HIGH=6, MEDIUM=2, UNDEFINED=2))
        self.report = dict(registryId=self.args['registry'], repositoryName=self.args['repository'],
                           imageId=dict(imageDigest=self.args['digest']),
                           imageScanStatus=dict(status='COMPLETE'), imageScanFindings=self.scan)

    def check(self):
        return validate_candidate(self.report, self.policy, **self.args)

    def test_review_is_separate_from_running_image(self):
        evidence = (ROOT / self.window['evidence']).read_text(encoding='utf8')
        self.assertIn(self.window['manifestDigest'], evidence)
        self.assertIn(self.window['sourceRevision'], evidence)
        self.assertEqual(self.check(), self.scan['findingSeverityCounts'])
        with self.assertRaisesRegex(ValueError, 'REVIEW_IMAGE_MISMATCH'):
            validate(self.report, self.policy, **self.args)

    def test_wrong_role_registry_or_image(self):
        for field, value in [('role', 'db'), ('registry', '000000000000'), ('digest', 'sha256:' + 'a'*64)]:
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'CANDIDATE_SCOPE|REVIEW_IMAGE_MISMATCH'):
                validate_candidate(self.report, self.policy, **{**self.args, field: value})

    def test_missing_finding_even_if_counts_match(self):
        dropped = self.scan['findings'].pop()
        self.scan['findingSeverityCounts'][dropped['severity']] -= 1
        with self.assertRaisesRegex(ValueError, 'CANDIDATE_FINDINGS_CHANGED'):
            self.check()

    def test_changed_package_version(self):
        self.scan['findings'][0]['attributes'][1]['value'] = 'other'
        with self.assertRaisesRegex(ValueError, 'UNREVIEWED_FINDING'):
            self.check()

    def test_new_scan_or_feed_requires_review(self):
        for key in ('imageScanCompletedAt', 'vulnerabilitySourceUpdatedAt'):
            original = self.scan[key]
            self.scan[key] = '2026-12-15T10:14:46Z'
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'CANDIDATE_SCAN_CHANGED'):
                self.check()
            self.scan[key] = original

    def test_expiry_is_exclusive(self):
        self.args['now'] = timestamp('2026-12-16T00:00:00Z')
        with self.assertRaisesRegex(ValueError, 'REVIEW_EXPIRED_OR_FUTURE'):
            self.check()
