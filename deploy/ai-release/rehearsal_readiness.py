"""Offline review of captured B inputs. No AWS, Docker, secrets or deployment actions."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

from contracts import REGISTRY, require, scan_gate, scan_time

SOURCE = '8c811b2c7d3a5d8b695bbc912d27e43a56dc1155'
IMAGES = dict(old='2e07ac83775fe147aa05c482b4c8a699f9a63541c7beb7326aeb03958de9afdb',
              new='89822e7a97c151013cd303b6421783b9a86a455b4aff0dc081d9423a4d4a8c77',
              bad='8a4c5c3bd8dd40056df71244a25d934c0fdb85daac94d6a8671ac7daca85b88f')
REVIEW = [['CVE-2026-91094', 'dpkg', '1.22.22', 'MEDIUM']]


def date(value):
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(result.utcoffset() is not None, 'TIMEZONE_REQUIRED')
    return result


def assess(host, evidence, minutes=90, now=None):
    """Local evidence is not trusted authorization or a replacement for live host gates."""
    now = now or datetime.now(timezone.utc)
    require(now.utcoffset() is not None, 'TIMEZONE_REQUIRED')
    require(type(minutes) is int and 1 <= minutes <= 180, 'WINDOW_RANGE')
    reasons, setup, expires = [], [], []
    require(set(evidence) == set(IMAGES), 'THREE_IMAGE_EVIDENCE_REQUIRED')
    age = now - date(host['observedAt'])
    if not timedelta(0) <= age <= timedelta(minutes=10): reasons.append('HOST_OBSERVATION_STALE')
    h = host['observation']
    require(h['readOnly'] is True and type(h['paidCalls']) is int and h['paidCalls'] == 0,
            'READONLY_OBSERVATION_REQUIRED')
    for field, expected in [('hostEnabled', False), ('protectedFilesUnchanged', True),
                            ('installedRunnerPinned', True)]:
        if h[field] is not expected: reasons.append(field.upper() + '_MISMATCH')
    require(type(h['releaseJournalCount']) is int and h['releaseJournalCount'] >= 0, 'JOURNAL_COUNT')
    if h['releaseJournalCount']: reasons.append('EXISTING_RELEASE_JOURNAL_REQUIRES_REVIEW')
    for field in ('releaseLockExists', 'trialRootExists'):
        require(type(h[field]) is bool, 'SETUP_STATE_REQUIRED')
        if not h[field]: setup.append(field)
    require(set(h['containers']) == {'coach', 'recommender', 'item-api', 'catalog-db'}, 'FOUR_SERVICES_REQUIRED')
    for name, c in h['containers'].items():
        if c['running'] is not True or c['health'] != 'healthy': reasons.append(name + ':NOT_HEALTHY')
        if c['sameAsBaseline'] is not True: reasons.append(name + ':BASELINE_CHANGED')
        if name != 'catalog-db':
            for field in ('runtimeContractMatches', 'composeContractMatches'):
                if c[field] is not True: reasons.append(name + ':' + field)
    require(type(h['freeBytes']) is int and h['freeBytes'] >= 0, 'DISK_VALUE')
    if h['freeBytes'] < 2 * 1024**3: reasons.append('DISK_BELOW_RUNNER_MINIMUM')
    # Additional download/backup headroom and memory still need a live operator check.
    for variant, (manifest, report) in evidence.items():
        require(manifest['sourceSha'] == SOURCE and manifest['service'] == 'coach'
                and manifest['image'] == REGISTRY+'/hobbytree/ai-coach@sha256:'+IMAGES[variant],
                'FIXTURE_IDENTITY')
        require(manifest['reviewedFindings'] == REVIEW, 'FIXTURE_REVIEW_CHANGED')
        scan_gate(manifest, report, now=now)
        scan = report['imageScanFindings']
        expiry = min(date(manifest['reviewExpiresAt']),
            *(scan_time(scan[k]) + timedelta(hours=24)
              for k in ('imageScanCompletedAt', 'vulnerabilitySourceUpdatedAt')))
        expires.append(expiry)
        if expiry <= now + timedelta(minutes=minutes): reasons.append(variant + ':SCAN_EXPIRES_DURING_WINDOW')
    return dict(status='BLOCKED' if reasons else 'CAPTURED_INPUTS_VALID', blockingReasons=sorted(reasons),
        pendingApprovedSetup=setup, checkedAt=now.isoformat(), plannedWindowMinutes=minutes,
        earliestScanExpiry=min(expires).isoformat(), hostExecutionApproved=False,
        productionActivationApproved=False, liveStateRecheckRequired=True,
        note='Offline evidence review only; missing setup is never created by this tool.')


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'DUPLICATE_JSON_KEY')
        result[key] = value
    return result


def collect(host_path, review_root, scan_root, output, minutes=90):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    result = dict(status='INVALID_INPUT', hostExecutionApproved=False, productionActivationApproved=False)
    hashes = {}
    def read(path):
        raw = Path(path).read_bytes()
        hashes[str(Path(path).resolve())] = hashlib.sha256(raw).hexdigest()
        return json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique_object)
    try:
        host = read(host_path)
        evidence = {v: (read(Path(review_root)/(v+'-scan-review.json')),
                        read(Path(scan_root)/(v+'-scan-readonly')/'scan.json')) for v in IMAGES}
        result = assess(host, evidence, minutes)
    except Exception as error:
        # Do not echo raw inputs, environment values, secrets or exception payloads.
        result['errorType'] = type(error).__name__
        raise
    finally:
        result['inputSha256'] = hashes
        with (output/'readiness.json').open('x', encoding='utf-8') as f:
            json.dump(result, f, indent=2)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--host-report', required=True)
    p.add_argument('--review-root', required=True)
    p.add_argument('--scan-root', required=True)
    p.add_argument('--output', required=True, help='New evidence directory, never overwritten')
    p.add_argument('--window-minutes', type=int, default=90)
    args = p.parse_args()
    try:
        result = collect(args.host_report, args.review_root, args.scan_root, args.output, args.window_minutes)
    except Exception:
        # Exception messages can contain malformed input strings. Keep them off CLI output too.
        return 1
    return 0 if result['status'] == 'CAPTURED_INPUTS_VALID' else 2


if __name__ == '__main__':
    raise SystemExit(main())
