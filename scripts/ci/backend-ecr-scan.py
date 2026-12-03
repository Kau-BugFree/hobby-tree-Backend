"""Fail-closed BASIC scan gate for the published backend digest; no SSM or host writes."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

REGISTRY = '494915081306'
REPOSITORY = 'hobbytree/backend'
REGION = 'ap-northeast-2'
POLICY = Path(__file__).resolve().parents[2] / 'deploy/main-release/ecr-security-review.json'
SEVERITIES = {'CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFORMATIONAL', 'UNDEFINED'}
MAX_AGE = timedelta(hours=24)
MAX_WAIT = 600


def require(condition, code):
    if not condition:
        raise ValueError(code)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')


def sha(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def timestamp(value):
    if type(value) in (float, int):
        result = datetime.fromtimestamp(value, timezone.utc)
    else:
        require(isinstance(value, str), 'TIMESTAMP_REQUIRED')
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(result.utcoffset() is not None, 'TIMESTAMP_TIMEZONE_REQUIRED')
    return result.astimezone(timezone.utc)


def identity(report, digest):
    require(re.fullmatch(r'sha256:[0-9a-f]{64}', digest) is not None, 'DIGEST_REQUIRED')
    require(report.get('registryId') == REGISTRY and report.get('repositoryName') == REPOSITORY
            and report.get('imageId', {}).get('imageDigest') == digest, 'SCAN_IDENTITY_MISMATCH')


def finding_key(item):
    require(isinstance(item, dict) and isinstance(item.get('name'), str) and item['name']
            and item.get('severity') in SEVERITIES, 'INVALID_FINDING')
    attributes = item.get('attributes')
    require(isinstance(attributes, list), 'ATTRIBUTES_REQUIRED')
    attrs = {}
    for attr in attributes:
        require(isinstance(attr, dict) and set(attr) == {'key', 'value'}
                and isinstance(attr['key'], str) and attr['key'] and isinstance(attr['value'], str)
                and attr['key'] not in attrs, 'INVALID_OR_DUPLICATE_ATTRIBUTE')
        attrs[attr['key']] = attr['value']
    require(attrs.get('package_name') and attrs.get('package_version'), 'PACKAGE_IDENTITY_REQUIRED')
    # Include ALL metadata, including any newly supplied fix version or CVSS value.
    normalized = {**item, 'attributes': sorted(attributes, key=lambda a: a['key'])}
    return (item['name'], attrs['package_name'], attrs['package_version'], item['severity']), sha(normalized)


def reviewed_findings(policy, now):
    require(set(policy) == {'format', 'registry_id', 'repository', 'exceptions'}
            and type(policy['format']) is int and policy['format'] == 1
            and policy['registry_id'] == REGISTRY and policy['repository'] == REPOSITORY
            and isinstance(policy['exceptions'], list), 'REVIEW_POLICY_INVALID')
    reviewed = {}
    fields = {'name', 'package', 'version', 'severity', 'finding_sha256', 'reviewed_at', 'expires_at',
              'reason', 'evidence_url'}
    for entry in policy['exceptions']:
        require(isinstance(entry, dict) and set(entry) == fields
                and all(isinstance(v, str) and v.strip() for v in entry.values()), 'REVIEW_ENTRY_INVALID')
        start, end = timestamp(entry['reviewed_at']), timestamp(entry['expires_at'])
        require(start <= now < end and end - start <= timedelta(days=7), 'REVIEW_EXPIRED_OR_FUTURE')
        require(re.fullmatch(r'[0-9a-f]{64}', entry['finding_sha256']) is not None
                and entry['severity'] in SEVERITIES and entry['evidence_url'].startswith('https://'),
                'REVIEW_EVIDENCE_REQUIRED')
        key = (entry['name'], entry['package'], entry['version'], entry['severity'])
        require(key not in reviewed, 'DUPLICATE_REVIEW')
        reviewed[key] = entry['finding_sha256']
    return reviewed


def validate(report, policy, digest, now=None):
    now = now or datetime.now(timezone.utc)
    identity(report, digest)
    require(report.get('imageScanStatus', {}).get('status') == 'COMPLETE', 'SCAN_NOT_COMPLETE')
    require(not report.get('nextToken') and not report.get('NextToken'), 'INCOMPLETE_PAGINATION')
    scan = report.get('imageScanFindings', {})
    require('enhancedFindings' not in scan, 'BASIC_SCAN_REQUIRED')
    for key in ('imageScanCompletedAt', 'vulnerabilitySourceUpdatedAt'):
        age = now - timestamp(scan.get(key))
        require(timedelta(0) <= age <= MAX_AGE, 'SCAN_OR_FEED_STALE_OR_FUTURE')
    counts, findings = scan.get('findingSeverityCounts'), scan.get('findings')
    require(isinstance(counts, dict) and isinstance(findings, list), 'FINDINGS_AND_COUNTS_REQUIRED')
    require(all(k in SEVERITIES and type(v) is int and v >= 0 for k, v in counts.items()), 'INVALID_COUNTS')
    reviewed = reviewed_findings(policy, now)
    seen, observed = set(), Counter()
    unreviewed = []
    for finding in findings:
        key, fingerprint = finding_key(finding)
        require(key not in seen, 'DUPLICATE_FINDING')
        seen.add(key)
        observed[key[3]] += 1
        if reviewed.get(key) != fingerprint:
            unreviewed.append(key)
    require(dict(observed) == {k: v for k, v in counts.items() if v}, 'INCONSISTENT_OR_TRUNCATED_COUNTS')
    require(not unreviewed, 'UNREVIEWED_FINDINGS')
    return dict(observed)


class AwsFailure(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__('AWS_SCAN_CALL_FAILED')


class Client:
    def __init__(self, directory, deadline):
        self.directory, self.deadline, self.calls = Path(directory), deadline, 0

    def call(self, action, digest, token=None):
        require(action in ('describe-image-scan-findings', 'start-image-scan'), 'AWS_ACTION_DENIED')
        remaining = self.deadline - time.monotonic()
        require(remaining > 0, 'SCAN_TIMEOUT')
        args = ['aws', 'ecr', action, '--region', REGION, '--registry-id', REGISTRY,
                '--repository-name', REPOSITORY, '--image-id', 'imageDigest=' + digest,
                '--output', 'json', '--no-cli-pager', '--no-paginate']
        if action == 'describe-image-scan-findings':
            args += ['--max-results', '1000']
        if token is not None:
            args += ['--next-token', token]
        self.calls += 1
        prefix = self.directory / f'{self.calls:03d}-{action}'
        try:
            reply = subprocess.run(args, capture_output=True, timeout=min(60, remaining),
                env={**os.environ, 'AWS_PAGER': '', 'AWS_EC2_METADATA_DISABLED': 'true',
                     'PYTHONIOENCODING': 'utf-8', 'PYTHONUTF8': '1', 'AWS_MAX_ATTEMPTS': '1'})
        except subprocess.TimeoutExpired as error:
            prefix.with_suffix('.stdout').write_bytes(error.stdout or b'')
            prefix.with_suffix('.stderr').write_bytes(error.stderr or b'')
            raise
        prefix.with_suffix('.stdout').write_bytes(reply.stdout)
        prefix.with_suffix('.stderr').write_bytes(reply.stderr)
        if reply.returncode:
            match = re.search(rb'An error occurred \(([A-Za-z0-9]+)\)', reply.stderr)
            raise AwsFailure(match[1].decode('ascii') if match else 'CLI_ERROR')
        return json.loads(reply.stdout.decode('utf-8', errors='strict'))


def metadata(page):
    scan = page.get('imageScanFindings', {})
    return [page.get('registryId'), page.get('repositoryName'), page.get('imageId'),
            page.get('imageScanStatus'), {k: v for k, v in scan.items() if k != 'findings'}]


def all_pages(first, client, digest):
    result = json.loads(json.dumps(first))
    require(isinstance(first.get('imageScanFindings', {}).get('findings'), list), 'FINDINGS_REQUIRED')
    tokens = set()
    token = result.pop('nextToken', None)
    require('NextToken' not in result, 'CLI_PAGINATION_NOT_ALLOWED')
    require(token is None or isinstance(token, str) and token, 'INVALID_PAGE_TOKEN')
    while token:
        require(isinstance(token, str) and token not in tokens and len(tokens) < 19, 'PAGINATION_LIMIT_OR_CYCLE')
        tokens.add(token)
        page = client.call('describe-image-scan-findings', digest, token)
        identity(page, digest)
        require(metadata(page) == metadata(first) and 'NextToken' not in page, 'PAGINATION_CHANGED')
        findings = page.get('imageScanFindings', {}).get('findings')
        require(isinstance(findings, list), 'FINDINGS_REQUIRED')
        result['imageScanFindings']['findings'].extend(findings)
        token = page.get('nextToken')
        require(token is None or isinstance(token, str) and token, 'INVALID_PAGE_TOKEN')
    return result


def collect(client, digest, *, allow_start=True, now=None, sleep=time.sleep):
    started = False
    now = now or (lambda: datetime.now(timezone.utc))
    # A bounded loop also makes a wedged/fake clock unable to wait forever.
    for _ in range(MAX_WAIT // 10 + 1):
        try:
            page = client.call('describe-image-scan-findings', digest)
        except AwsFailure as error:
            if error.code != 'ScanNotFoundException' or started or not allow_start:
                raise
            page = None
        if page is not None:
            identity(page, digest)
            state = page.get('imageScanStatus', {}).get('status')
            if state == 'COMPLETE':
                age = now() - timestamp(page.get('imageScanFindings', {}).get('imageScanCompletedAt'))
                if timedelta(0) <= age <= MAX_AGE:
                    return all_pages(page, client, digest)
                require(age > MAX_AGE, 'SCAN_FUTURE')
                require(allow_start and not started, 'SCAN_STALE')
            elif state in ('IN_PROGRESS', 'PENDING'):
                require(allow_start, 'SCAN_NOT_COMPLETE_BEFORE_DEPLOY')
                sleep(10)
                continue
            else:
                raise ValueError('SCAN_FAILED_OR_UNSUPPORTED')
        require(allow_start and not started, 'SCAN_START_NOT_ALLOWED')
        start = client.call('start-image-scan', digest)
        identity(start, digest)
        require(start.get('imageScanStatus', {}).get('status') in ('IN_PROGRESS', 'PENDING', 'COMPLETE'),
                'SCAN_START_FAILED')
        started = True
        sleep(10)
    raise ValueError('SCAN_TIMEOUT')


def release_identity(manifest, publication, digest):
    require(os.environ.get('GITHUB_REPOSITORY') == 'Kau-BugFree/hobby-tree-Backend'
            and os.environ.get('GITHUB_REF') == 'refs/heads/main', 'MAIN_ONLY')
    require(re.fullmatch(r'sha256:[0-9a-f]{64}', digest) is not None, 'DIGEST_REQUIRED')
    prefix = REGISTRY + '.dkr.ecr.' + REGION + '.amazonaws.com/' + REPOSITORY
    expected = {'registry_manifest_digest': digest, 'source_sha': os.environ['GITHUB_SHA'],
                'source_run_id': os.environ['GITHUB_RUN_ID'], 'source_attempt': os.environ['GITHUB_RUN_ATTEMPT'],
                'publication_run_id': os.environ['GITHUB_RUN_ID'],
                'publication_attempt': os.environ['GITHUB_RUN_ATTEMPT'],
                'source_workflow_sha': os.environ['GITHUB_SHA'],
                'publication_workflow_sha': os.environ['GITHUB_SHA'],
                'oci_revision': os.environ['GITHUB_SHA'],
                'source_artifact_id': int(os.environ['RELEASE_ARTIFACT_ID']),
                'image': prefix + ':' + os.environ['GITHUB_SHA'], 'pinned_image': prefix + '@' + digest,
                'release_manifest_sha256': os.environ['MANIFEST_SHA'],
                'image_id': manifest['image_id'], 'sql_set_sha256': manifest['sql_set_sha256'],
                'archive_sha256': manifest['archive_sha256'], 'platform': 'linux/amd64'}
    require(all(publication.get(k) == v for k, v in expected.items()), 'PUBLICATION_IDENTITY_MISMATCH')
    require(manifest['source_sha'] == expected['source_sha'] and manifest['run_id'] == expected['source_run_id']
            and manifest['attempt'] == expected['source_attempt'], 'MANIFEST_IDENTITY_MISMATCH')
    return expected


def gate(manifest, digest, *, before_deploy=False):
    root = Path(os.environ['RUNNER_TEMP'])
    # Distinct, exclusive directories preserve initial and immediate pre-SSM evidence.
    directory = root / 'backend-ecr-scan' / ('before-deploy' if before_deploy else 'after-publish')
    directory.mkdir(parents=True, exist_ok=False)
    result = {'passed': False, 'deploymentInvoked': False}
    try:
        raw_manifest = root / 'hobbytree-release/artifact/release.json'
        require(hashlib.sha256(raw_manifest.read_bytes()).hexdigest() == os.environ['MANIFEST_SHA'],
                'MANIFEST_HASH_MISMATCH')
        require(json.loads(raw_manifest.read_bytes()) == manifest, 'MANIFEST_CHANGED')
        publication = json.loads((root / 'release-publication.json').read_bytes())
        binding = release_identity(manifest, publication, digest)
        policy = json.loads(POLICY.read_text(encoding='utf-8'))
        reviewed_findings(policy, datetime.now(timezone.utc))
        if before_deploy:
            initial = json.loads((directory.parent / 'after-publish/result.json').read_bytes())
            require(initial.get('passed') is True and initial.get('binding') == binding
                    and initial.get('policy_sha256') == sha(policy), 'INITIAL_GATE_REQUIRED')
        client = Client(directory, time.monotonic() + (60 if before_deploy else MAX_WAIT))
        report = collect(client, digest, allow_start=not before_deploy)
        (directory / 'scan.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        counts = validate(report, policy, digest)
        result.update(passed=True, binding=binding, counts=counts, policy_sha256=sha(policy),
                      scan_sha256=sha(report), verified_at=datetime.now(timezone.utc).isoformat())
        return result
    except Exception as error:
        # Avoid CLI stderr, arbitrary finding text, tokens and remote URLs in console logs.
        result['error_type'] = type(error).__name__
        code = error.code if isinstance(error, AwsFailure) else str(error)
        if re.fullmatch(r'[A-Z][A-Z0-9_]{1,100}', code):
            result['reason'] = code
        raise
    finally:
        (directory / 'result.json').write_text(json.dumps(result, indent=2), encoding='utf-8')


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        manifest = json.loads((Path(os.environ['RUNNER_TEMP']) / 'hobbytree-release/artifact/release.json').read_bytes())
        gate(manifest, os.environ['IMAGE_DIGEST'])
    except Exception:
        print('BACKEND_ECR_SCAN_BLOCKED: preserve scan evidence; deployment must not run.')
        return 1
    print('BACKEND_ECR_SCAN_PASSED: complete, current and reviewed findings only.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
