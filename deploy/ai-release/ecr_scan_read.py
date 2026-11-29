"""Read existing Basic scan evidence in UTF-8. Never starts a scan or publishes."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess

from contracts import SERVICES, scan_gate, validate_manifest


def capture(manifest, profile, aws='aws'):
    validate_manifest(manifest)
    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1', AWS_PAGER='')
    return subprocess.run([aws, 'ecr', 'describe-image-scan-findings', '--region', 'ap-northeast-2',
        '--repository-name', 'hobbytree/' + SERVICES[manifest['service']], '--image-id',
        'imageDigest=' + manifest['image'].split('@')[1], '--profile', profile,
        '--output', 'json', '--no-cli-pager', '--no-paginate'],
        env=env, capture_output=True, timeout=120)


def collect(manifest, profile, output, aws='aws'):
    # An exclusive new directory preserves every previous success/failure, including raw bytes.
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    result = {'passed': False, 'readOnly': True}
    try:
        reply = capture(manifest, profile, aws)
        (output / 'stdout.bin').write_bytes(reply.stdout)
        (output / 'stderr.bin').write_bytes(reply.stderr)
        result['returncode'] = reply.returncode
        if reply.returncode:
            raise ValueError('AWS_READ_FAILED')
        report = json.loads(reply.stdout.decode('utf-8', errors='strict'))
        (output / 'scan.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        scan_gate(manifest, report)
        now = datetime.now(timezone.utc)
        expiry = min(datetime.fromisoformat(report['imageScanFindings'][key].replace('Z', '+00:00'))
                     + timedelta(hours=24) for key in ('imageScanCompletedAt', 'vulnerabilitySourceUpdatedAt'))
        expiry = min(expiry, datetime.fromisoformat(manifest['reviewExpiresAt'].replace('Z', '+00:00')))
        result.update(passed=True, imageDigest=report['imageId']['imageDigest'],
                      verifiedAt=now.isoformat(), expiresAt=expiry.isoformat())
    except Exception as error:
        # Do not embed CLI stderr, credentials, or full exception payloads in the summary.
        result['errorType'] = type(error).__name__
        raise
    finally:
        (output / 'result.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', required=True)
    parser.add_argument('--profile', required=True)
    parser.add_argument('--output', required=True, help='New evidence directory, never reused')
    parser.add_argument('--aws', default='aws', help='AWS CLI executable path')
    args = parser.parse_args()
    manifest = json.loads(Path(args.manifest).read_text(encoding='utf-8'))
    collect(manifest, args.profile, args.output, args.aws)


if __name__ == '__main__':
    main()
