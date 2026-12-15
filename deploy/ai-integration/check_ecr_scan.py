"""Offline ECR BASIC receipt gate. All severities; no AWS calls or publication."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import re

SEVERITIES = {'CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFORMATIONAL', 'UNDEFINED'}


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError('TIMESTAMP_REQUIRED')
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.utcoffset() is None:
        raise ValueError('TIMEZONE_REQUIRED')
    return result.astimezone(timezone.utc)


def scan_timestamp(value):
    """CLI v1 numeric seconds or CLI v2 ISO; review-document timestamps remain strict."""
    if type(value) in (int, float):
        try:
            if not math.isfinite(value):
                raise ValueError('INVALID_SCAN_TIMESTAMP')
            return datetime.fromtimestamp(value, timezone.utc)
        except (OverflowError, OSError, ValueError):
            raise ValueError('INVALID_SCAN_TIMESTAMP') from None
    return timestamp(value)


def validate(report, baseline, *, registry, repository, digest, role, now=None):
    now = now or datetime.now(timezone.utc)
    if (not re.fullmatch(r'[0-9]{12}', registry)
            or not re.fullmatch(r'sha256:[0-9a-f]{64}', digest) or not repository):
        raise ValueError('EXPECTED_IDENTITY_REQUIRED')
    if (report.get('registryId') != registry or report.get('repositoryName') != repository
            or report.get('imageId', {}).get('imageDigest') != digest):
        raise ValueError('SCAN_IDENTITY_MISMATCH')
    if report.get('imageScanStatus', {}).get('status') != 'COMPLETE':
        raise ValueError('SCAN_NOT_COMPLETE')
    if report.get('nextToken') or report.get('NextToken'):
        raise ValueError('PAGINATED_SCAN_INCOMPLETE')
    # Renewing the API/worker review must not revive the independently expired DB review.
    window = baseline.get('roleReviews', {}).get(role, baseline)
    if 'manifestDigest' in window and window['manifestDigest'] != digest:
        raise ValueError('REVIEW_IMAGE_MISMATCH')
    if not timestamp(window['reviewedAt']) <= now < timestamp(window['expiresAt']):
        raise ValueError('REVIEW_EXPIRED_OR_FUTURE')
    reviewed = baseline['images'].get(role)
    if reviewed is None:
        raise ValueError('ROLE_NOT_REVIEWED')
    if baseline.get('repositories', {}).get(role) != repository:
        raise ValueError('ROLE_REPOSITORY_MISMATCH')
    reviewed = {tuple(row) for row in reviewed}
    scan = report.get('imageScanFindings', {})
    if 'enhancedFindings' in scan:
        raise ValueError('BASIC_SCAN_REQUIRED')
    for key in ('imageScanCompletedAt', 'vulnerabilitySourceUpdatedAt'):
        age = now - scan_timestamp(scan.get(key))
        if not timedelta(0) <= age <= timedelta(hours=24):
            raise ValueError('SCAN_OR_FEED_STALE_OR_FUTURE')
    items = scan.get('findings')
    counts = scan.get('findingSeverityCounts')
    if not isinstance(items, list) or not isinstance(counts, dict):
        raise ValueError('FINDINGS_AND_COUNTS_REQUIRED')
    if any(key not in SEVERITIES or type(value) is not int or value < 0
           for key, value in counts.items()):
        raise ValueError('INVALID_COUNTS')
    observed, seen = Counter(), set()
    for item in items:
        attributes = item.get('attributes')
        if not isinstance(attributes, list):
            raise ValueError('ATTRIBUTES_REQUIRED')
        attrs = {}
        for attribute in attributes:
            key, value = attribute.get('key'), attribute.get('value')
            if not isinstance(key, str) or not isinstance(value, str) or key in attrs:
                raise ValueError('INVALID_OR_DUPLICATE_ATTRIBUTE')
            attrs[key] = value
        # BASIC may not supply a fix field: absence is NOT evidence of no fix.
        # Dated vendor review is mandatory and expires before the next release.
        if any(value for key, value in attrs.items() if 'fix' in key.lower()):
            raise ValueError('FIX_METADATA_REQUIRES_REVIEW')
        row = (item.get('name'), attrs.get('package_name'), attrs.get('package_version'), item.get('severity'))
        if not all(isinstance(value, str) and value for value in row) or row[3] not in SEVERITIES:
            raise ValueError('INVALID_FINDING')
        if row in seen:
            raise ValueError('DUPLICATE_FINDING')
        seen.add(row)
        if row not in reviewed:
            raise ValueError('UNREVIEWED_FINDING:' + row[0])
        observed[row[3]] += 1
    if dict(observed) != {key: value for key, value in counts.items() if value}:
        raise ValueError('TRUNCATED_OR_INCONSISTENT_COUNTS')
    return dict(observed)


def validate_candidate(report, baseline, *, registry, repository, digest, role, now=None):
    """Check only the pinned API/worker receipt. Never replace the running image baseline."""
    candidate = baseline['candidateReview']
    if role != 'api' or registry != candidate['registryId']:
        raise ValueError('CANDIDATE_SCOPE')
    window = candidate['roleReviews']['api']
    if digest != window['manifestDigest']:
        raise ValueError('REVIEW_IMAGE_MISMATCH')
    counts = validate(report, candidate, registry=registry, repository=repository,
                      digest=digest, role=role, now=now)
    scan = report['imageScanFindings']
    if (scan_timestamp(scan['imageScanCompletedAt']) != timestamp(window['scanCompletedAt'])
            or scan_timestamp(scan['vulnerabilitySourceUpdatedAt']) != timestamp(window['feedUpdatedAt'])):
        raise ValueError('CANDIDATE_SCAN_CHANGED')
    # validate rejects duplicates and unknown tuples. Also reject a smaller, self-consistent report.
    if sum(counts.values()) != len(candidate['images']['api']):
        raise ValueError('CANDIDATE_FINDINGS_CHANGED')
    return counts


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('report', type=Path)
    parser.add_argument('--registry', required=True)
    parser.add_argument('--repository', required=True)
    parser.add_argument('--digest', required=True, help='Verified linux/amd64 manifest, not OCI index')
    parser.add_argument('--role', choices=('api', 'db'), required=True)
    parser.add_argument('--candidate-api', action='store_true',
                        help='Verify the separately reviewed API/worker candidate only')
    args = parser.parse_args()
    try:
        baseline = json.loads(Path(__file__).with_name('ecr-security-review.json').read_text(encoding='utf8'))
        check = validate_candidate if args.candidate_api else validate
        counts = check(json.loads(args.report.read_text(encoding='utf8')), baseline,
                       registry=args.registry, repository=args.repository, digest=args.digest, role=args.role)
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        print(json.dumps({'status': 'HOLD_REVIEW_REQUIRED', 'deploymentApproved': False}))
        return 1
    print(json.dumps({'status': 'REVIEWED_RESIDUALS_ONLY', 'counts': counts,
                      'deploymentApproved': False, 'publicationApproved': False}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
