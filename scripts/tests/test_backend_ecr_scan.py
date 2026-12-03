"""Synthetic ECR/SSM boundaries only: never contact AWS, publish or deploy."""
import contextlib
import copy
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


G = load('backend_scan_tests', 'scripts/ci/backend-ecr-scan.py')
C = load('backend_scan_transport', 'scripts/ci/main-release.py')
DIGEST = 'sha256:' + 'a' * 64
NOW = datetime(2026, 12, 3, 3, 0, 0, 123456, tzinfo=timezone.utc)


def report(findings=None):
    findings = findings or []
    return {'registryId': G.REGISTRY, 'repositoryName': G.REPOSITORY, 'imageId': {'imageDigest': DIGEST},
            'imageScanStatus': {'status': 'COMPLETE'}, 'imageScanFindings': {
                'imageScanCompletedAt': (NOW - timedelta(minutes=1)).isoformat(),
                'vulnerabilitySourceUpdatedAt': (NOW - timedelta(hours=1)).isoformat(),
                'findingSeverityCounts': dict(G.Counter(f['severity'] for f in findings)), 'findings': findings}}


def finding(severity='HIGH'):
    return {'name': 'CVE-TEST-1', 'severity': severity, 'description': 'synthetic only',
            'uri': 'https://example.invalid/advisory', 'attributes': [
                {'key': 'package_name', 'value': 'synthetic-package'},
                {'key': 'package_version', 'value': '1.0'}]}


def policy(*items):
    exceptions = []
    for item in items:
        key, fingerprint = G.finding_key(item)
        exceptions.append(dict(zip(('name', 'package', 'version', 'severity'), key),
            finding_sha256=fingerprint, reviewed_at=(NOW-timedelta(hours=1)).isoformat(),
            expires_at=(NOW+timedelta(hours=1)).isoformat(), reason='Synthetic test only',
            evidence_url='https://example.invalid/synthetic-review'))
    return dict(format=1, registry_id=G.REGISTRY, repository=G.REPOSITORY, exceptions=exceptions)


class ValidationTests(unittest.TestCase):
    def test_empty_complete_and_exact_reviewed_findings_pass(self):
        self.assertEqual(G.validate(report(), policy(), DIGEST, NOW), {})
        for severity in sorted(G.SEVERITIES):
            item = finding(severity)
            self.assertEqual(G.validate(report([item]), policy(item), DIGEST, NOW), {severity: 1})

    def test_every_unreviewed_severity_blocks(self):
        for severity in G.SEVERITIES:
            with self.subTest(severity=severity), self.assertRaisesRegex(ValueError, 'UNREVIEWED'):
                G.validate(report([finding(severity)]), policy(), DIGEST, NOW)

    def test_fix_metadata_or_any_finding_change_requires_new_review(self):
        item = finding()
        for change in (lambda f: f.update(description='new advisory'),
                       lambda f: f['attributes'].append({'key': 'fixed_version', 'value': '1.1'}),
                       lambda f: f['attributes'][1].update(value='1.0.1'),
                       lambda f: f.update(severity='CRITICAL')):
            modified = copy.deepcopy(item)
            change(modified)
            with self.assertRaisesRegex(ValueError, 'UNREVIEWED'):
                G.validate(report([modified]), policy(item), DIGEST, NOW)
        reordered = copy.deepcopy(item)
        reordered['attributes'].reverse()
        G.validate(report([reordered]), policy(item), DIGEST, NOW)

    def test_identity_states_and_missing_results_fail_closed(self):
        for mutation in (lambda r: r.update(registryId='000000000000'),
                         lambda r: r.update(repositoryName='other/repo'),
                         lambda r: r['imageId'].update(imageDigest='sha256:'+'b'*64),
                         lambda r: r.update(nextToken='more'), lambda r: r.update(NextToken='more'),
                         lambda r: r['imageScanFindings'].update(enhancedFindings=[]),
                         lambda r: r['imageScanFindings'].pop('findings'),
                         lambda r: r['imageScanFindings'].pop('findingSeverityCounts')):
            value = report()
            mutation(value)
            with self.assertRaises(ValueError):
                G.validate(value, policy(), DIGEST, NOW)
        for state in ('FAILED', 'IN_PROGRESS', 'PENDING', 'ACTIVE', 'LIMIT_EXCEEDED', 'UNSUPPORTED_IMAGE',
                      'SCAN_ELIGIBILITY_EXPIRED', 'FINDINGS_UNAVAILABLE', '', None):
            value = report()
            value['imageScanStatus']['status'] = state
            with self.assertRaises(ValueError):
                G.validate(value, policy(), DIGEST, NOW)

    def test_time_types_precision_boundaries_and_stale_feed(self):
        for key in ('imageScanCompletedAt', 'vulnerabilitySourceUpdatedAt'):
            for age in (timedelta(0), timedelta(microseconds=1), timedelta(hours=24)):
                value = report()
                value['imageScanFindings'][key] = (NOW-age).isoformat()
                G.validate(value, policy(), DIGEST, NOW)
                value['imageScanFindings'][key] = (NOW-age).timestamp()
                G.validate(value, policy(), DIGEST, NOW)
            for bad in (None, True, '2026-12-03T03:00:00', (NOW+timedelta(microseconds=1)).isoformat(),
                        (NOW-timedelta(hours=24, microseconds=1)).isoformat()):
                value = report()
                value['imageScanFindings'][key] = bad
                with self.assertRaises((ValueError, TypeError)):
                    G.validate(value, policy(), DIGEST, NOW)

    def test_counts_duplicates_missing_attributes_and_review_expiry(self):
        item = finding()
        for mutation in (lambda r: r['imageScanFindings'].update(findingSeverityCounts={'HIGH': True}),
                         lambda r: r['imageScanFindings'].update(findingSeverityCounts={'HIGH': 2}),
                         lambda r: r['imageScanFindings']['findings'].append(copy.deepcopy(item)),
                         lambda r: r['imageScanFindings']['findings'][0].update(attributes=[]),
                         lambda r: r['imageScanFindings']['findings'][0]['attributes'].append({'key':'package_name','value':'duplicate'})):
            value = report([copy.deepcopy(item)])
            mutation(value)
            with self.assertRaises(ValueError):
                G.validate(value, policy(item), DIGEST, NOW)
        for mutation in (lambda p: p.update(repository='other/repo'),
                         lambda p: p['exceptions'][0].update(expires_at=NOW.isoformat()),
                         lambda p: p['exceptions'][0].update(reviewed_at=(NOW+timedelta(seconds=1)).isoformat()),
                         lambda p: p['exceptions'][0].update(expires_at=(NOW+timedelta(days=8)).isoformat()),
                         lambda p: p['exceptions'][0].update(evidence_url=''),
                         lambda p: p['exceptions'].append(copy.deepcopy(p['exceptions'][0]))):
            review = policy(item)
            mutation(review)
            with self.assertRaises(ValueError):
                G.validate(report([item]), review, DIGEST, NOW)


class CollectionTests(unittest.TestCase):
    def collect(self, *responses, **kwargs):
        client = Mock()
        client.call.side_effect = responses
        result = G.collect(client, DIGEST, now=lambda: NOW, sleep=lambda _: None, **kwargs)
        return result, client

    def test_current_scan_reused_without_start_and_missing_scan_started_once(self):
        value, client = self.collect(report())
        self.assertEqual(value, report())
        self.assertEqual(client.call.call_count, 1)
        pending = {**report(), 'imageScanStatus': {'status': 'IN_PROGRESS'}}
        value, client = self.collect(G.AwsFailure('ScanNotFoundException'), pending, pending, report())
        self.assertEqual([x.args[0] for x in client.call.call_args_list].count('start-image-scan'), 1)

    def test_stale_scan_refreshed_once_and_fresh_but_stale_feed_not_accepted(self):
        stale = report()
        stale['imageScanFindings']['imageScanCompletedAt'] = (NOW-timedelta(days=2)).isoformat()
        _, client = self.collect(stale, report(), report())
        self.assertEqual(client.call.call_args_list[1].args[0], 'start-image-scan')
        with self.assertRaisesRegex(ValueError, 'STALE'):
            self.collect(stale, report(), stale)
        with self.assertRaises(ValueError):
            self.collect(stale, allow_start=False)
        bad_feed = report()
        bad_feed['imageScanFindings']['vulnerabilitySourceUpdatedAt'] = (NOW-timedelta(days=2)).isoformat()
        value, client = self.collect(bad_feed)
        with self.assertRaisesRegex(ValueError, 'STALE'):
            G.validate(value, policy(), DIGEST, NOW)
        self.assertEqual(client.call.call_count, 1)

    def test_api_failures_and_bad_start_states_are_not_success(self):
        for code in ('AccessDeniedException', 'ServerException', 'ImageNotFoundException', 'LimitExceededException'):
            with self.subTest(code=code), self.assertRaises(G.AwsFailure):
                self.collect(G.AwsFailure(code))
        with self.assertRaises(G.AwsFailure):
            self.collect(G.AwsFailure('ScanNotFoundException'), G.AwsFailure('LimitExceededException'))
        for state in ('FAILED', 'UNSUPPORTED_IMAGE', 'ACTIVE', 'LIMIT_EXCEEDED', None):
            bad = {**report(), 'imageScanStatus': {'status': state}}
            with self.assertRaises(ValueError):
                self.collect(bad)
            with self.assertRaises(ValueError):
                self.collect(G.AwsFailure('ScanNotFoundException'), bad)

    def test_pending_scan_timeout_and_predeploy_does_not_start_or_wait(self):
        pending = {**report(), 'imageScanStatus': {'status': 'PENDING'}}
        client = Mock()
        client.call.return_value = pending
        with self.assertRaisesRegex(ValueError, 'TIMEOUT'):
            G.collect(client, DIGEST, now=lambda: NOW, sleep=lambda _: None)
        self.assertLessEqual(client.call.call_count, 61)
        with self.assertRaises(ValueError):
            self.collect(pending, allow_start=False)
        with self.assertRaises(G.AwsFailure):
            self.collect(G.AwsFailure('ScanNotFoundException'), allow_start=False)

    def test_all_pages_checked_and_late_unreviewed_finding_blocks(self):
        item = finding('LOW')
        first, second = report([item]), report([item])
        first['imageScanFindings']['findings'] = []
        first['nextToken'] = 'page2'
        value, client = self.collect(first, second)
        self.assertEqual(client.call.call_args_list[1].args, ('describe-image-scan-findings', DIGEST, 'page2'))
        with self.assertRaisesRegex(ValueError, 'UNREVIEWED'):
            G.validate(value, policy(), DIGEST, NOW)
        G.validate(value, policy(item), DIGEST, NOW)

    def test_pagination_changed_counts_identity_time_cycles_and_bad_tokens_block(self):
        first = report()
        first['nextToken'] = 'page2'
        for mutation in (lambda p: p.update(registryId='other'),
                         lambda p: p['imageScanFindings'].update(findingSeverityCounts={'HIGH': 1}),
                         lambda p: p['imageScanFindings'].update(imageScanCompletedAt=NOW.isoformat()),
                         lambda p: p.update(nextToken='page2'), lambda p: p.update(nextToken=4),
                         lambda p: p.update(NextToken='unexpected')):
            second = report()
            mutation(second)
            with self.assertRaises(ValueError):
                self.collect(first, second)

    def test_cli_utf8_digest_scope_manual_pagination_and_no_retries(self):
        with tempfile.TemporaryDirectory() as temp:
            reply = subprocess.CompletedProcess([], 0, json.dumps(report(), ensure_ascii=False).encode(), b'')
            with patch.object(G.subprocess, 'run', return_value=reply) as run:
                client = G.Client(temp, G.time.monotonic()+60)
                client.call('describe-image-scan-findings', DIGEST, 'page2')
            argv = run.call_args.args[0]
            self.assertIn('--no-paginate', argv)
            self.assertIn('imageDigest='+DIGEST, argv)
            self.assertIn(G.REPOSITORY, argv)
            self.assertEqual(run.call_args.kwargs['env']['AWS_MAX_ATTEMPTS'], '1')
            self.assertEqual(len(list(Path(temp).glob('*.stdout'))), 1)
            with patch.object(G.subprocess, 'run') as run, self.assertRaises(ValueError):
                G.Client(temp, G.time.monotonic()-1).call('describe-image-scan-findings', DIGEST)
            run.assert_not_called()

    def test_cli_timeout_preserves_partial_or_empty_output_and_still_blocks(self):
        for stdout, stderr in ((b'partial response', b'partial error'), (None, None)):
            with self.subTest(stdout=stdout), tempfile.TemporaryDirectory() as temp:
                failure = subprocess.TimeoutExpired(['aws'], 60, output=stdout, stderr=stderr)
                with patch.object(G.subprocess, 'run', side_effect=failure), \
                     self.assertRaises(subprocess.TimeoutExpired):
                    G.Client(temp, G.time.monotonic()+60).call('describe-image-scan-findings', DIGEST)
                prefix = Path(temp)/'001-describe-image-scan-findings'
                self.assertEqual(prefix.with_suffix('.stdout').read_bytes(), stdout or b'')
                self.assertEqual(prefix.with_suffix('.stderr').read_bytes(), stderr or b'')


class ReleaseBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifest = dict(source_sha='b'*40, run_id='123', attempt='1', image_id='sha256:'+'c'*64,
                             sql_set_sha256='d'*64, archive_sha256='e'*64, migrations=[{}]*34)
        artifact = self.root/'hobbytree-release/artifact'
        artifact.mkdir(parents=True)
        raw = json.dumps(self.manifest).encode()
        (artifact/'release.json').write_bytes(raw)
        self.env = dict(RUNNER_TEMP=str(self.root), GITHUB_REPOSITORY='Kau-BugFree/hobby-tree-Backend',
                        GITHUB_REF='refs/heads/main', GITHUB_SHA='b'*40, GITHUB_RUN_ID='123',
                        GITHUB_RUN_ATTEMPT='1', RELEASE_ARTIFACT_ID='456', MANIFEST_SHA=hashlib.sha256(raw).hexdigest(),
                        GITHUB_STEP_SUMMARY=str(self.root/'summary.md'))
        self.policy_file = self.root/'policy.json'
        self.policy_file.write_text(json.dumps(policy()))
        self.environment = patch.dict(os.environ, self.env)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        # Generate the receipt with the actual publisher serializer, with every external call mocked.
        publisher = C.RELEASE.PUBLISH
        expected = dict(source_sha='b'*40, run_id='123', run_attempt='1', artifact_id=456,
            workflow_sha='b'*40, platform='linux/amd64', sql_set_sha256='d'*64, archive_sha256='e'*64,
            image_id=self.manifest['image_id'], account_id=G.REGISTRY, region=G.REGION,
            ecr_repository=G.REPOSITORY, release_manifest_sha256=self.env['MANIFEST_SHA'],
            baseline_sha='f'*40, schema_changed=True)
        with patch.object(publisher,'aws',return_value=b'{}'), patch.object(publisher,'command',return_value=b'fake'), \
             patch.object(publisher,'validate_repository'), patch.object(publisher,'require_absent'), \
             patch.object(publisher,'validate_manifest',return_value=DIGEST), contextlib.redirect_stdout(io.StringIO()):
            self.publication = publisher.publish(expected, evidence_name='release-publication')

    def test_actual_publication_receipt_matches_and_every_binding_change_blocks(self):
        G.release_identity(self.manifest, self.publication, DIGEST)
        for field in ('source_sha','source_run_id','source_attempt','publication_run_id','publication_attempt',
                      'source_workflow_sha','source_artifact_id','publication_workflow_sha','pinned_image',
                      'registry_manifest_digest','image_id','archive_sha256','sql_set_sha256','release_manifest_sha256'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                G.release_identity(self.manifest, {**self.publication,field:'wrong'}, DIGEST)

    def fresh_report(self):
        value = report()
        for key in ('imageScanCompletedAt','vulnerabilitySourceUpdatedAt'):
            value['imageScanFindings'][key] = (datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()
        return value

    def test_after_publish_and_predeploy_live_recheck_preserve_distinct_evidence(self):
        with patch.object(G,'POLICY',self.policy_file), patch.object(G.Client,'call',return_value=self.fresh_report()) as call:
            self.assertTrue(G.gate(self.manifest,DIGEST)['passed'])
            self.assertTrue(G.gate(self.manifest,DIGEST,before_deploy=True)['passed'])
            self.assertEqual(call.call_count,2)
        self.assertEqual(len(list((self.root/'backend-ecr-scan').glob('*/result.json'))),2)

    def test_missing_initial_receipt_or_manifest_tamper_stops_before_aws(self):
        with patch.object(G,'POLICY',self.policy_file), patch.object(G.Client,'call') as call, self.assertRaises(Exception):
            G.gate(self.manifest,DIGEST,before_deploy=True)
        call.assert_not_called()
        path=self.root/'hobbytree-release/artifact/release.json'
        path.write_text('{}')
        with patch.object(G,'POLICY',self.policy_file), patch.object(G.Client,'call') as call, self.assertRaises(Exception):
            G.gate(self.manifest,DIGEST)
        call.assert_not_called()

    def test_new_findings_at_predeploy_block_and_preserve_failed_evidence(self):
        initial=self.fresh_report()
        newer=copy.deepcopy(initial)
        newer['imageScanFindings'].update(findings=[finding()],findingSeverityCounts={'HIGH':1})
        with patch.object(G,'POLICY',self.policy_file), patch.object(G.Client,'call',side_effect=[initial,newer]):
            G.gate(self.manifest,DIGEST)
            with self.assertRaisesRegex(ValueError,'UNREVIEWED'):
                G.gate(self.manifest,DIGEST,before_deploy=True)
        result=json.loads((self.root/'backend-ecr-scan/before-deploy/result.json').read_text())
        self.assertFalse(result['passed'])
        self.assertEqual(result['reason'],'UNREVIEWED_FINDINGS')

    def test_scan_failure_prevents_actual_transport_ssm_call(self):
        for failure in (ValueError('UNREVIEWED_FINDINGS'),G.AwsFailure('AccessDeniedException'),
                        TimeoutError(),FileNotFoundError()):
            with patch.object(C,'approved'),patch.object(C.SCAN,'gate',side_effect=failure), \
                 patch.object(C.API,'aws_json') as aws, contextlib.redirect_stdout(io.StringIO()), self.assertRaises(Exception):
                C.deploy(self.manifest,DIGEST)
            aws.assert_not_called()

    def test_successful_scan_is_before_ssm_and_same_digest_is_used(self):
        events=[]
        def aws(args):
            events.append(args[0])
            return '12345678-1234-1234-1234-123456789012' if args[0]=='send-command' else {'Status':'Success','ResponseCode':0}
        with patch.object(C,'approved'),patch.object(C.SCAN,'gate',side_effect=lambda *a,**k:events.append('scan')), \
             patch.object(C.API,'aws_json',side_effect=aws), contextlib.redirect_stdout(io.StringIO()):
            C.deploy(self.manifest,DIGEST)
        self.assertEqual(events,['scan','send-command','get-command-invocation'])

    def test_workflow_gate_before_deploy_and_iam_repository_scoped(self):
        workflow=(ROOT/'.github/workflows/ecr-push.yml').read_text()
        self.assertLess(workflow.index('run: python3 scripts/ci/backend-ecr-scan.py'),workflow.index('run: python3 scripts/ci/main-release.py deploy'))
        self.assertNotIn('continue-on-error',workflow)
        self.assertIn('path: ${{ runner.temp }}/backend-ecr-scan/',workflow)
        permissions=json.loads((ROOT/'deploy/main-release/github-role-policy.proposed.json').read_text())
        statements=[s for s in permissions['Statement'] if s.get('Sid')=='BackendImageBasicScan']
        self.assertEqual(len(statements),1)
        self.assertEqual(set(statements[0]['Action']),{'ecr:StartImageScan','ecr:DescribeImageScanFindings'})
        self.assertEqual(statements[0]['Resource'],'arn:aws:ecr:ap-northeast-2:494915081306:repository/hobbytree/backend')
        actual_policy=json.loads(G.POLICY.read_text())
        self.assertEqual(set(actual_policy),{'format','registry_id','repository','exceptions'})
        self.assertEqual(actual_policy['format'],1)
        self.assertEqual(actual_policy['registry_id'],G.REGISTRY)
        self.assertEqual(actual_policy['repository'],G.REPOSITORY)
        self.assertIsInstance(actual_policy['exceptions'],list)


if __name__ == '__main__':
    unittest.main()
