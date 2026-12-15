"""Compare two local Trivy DB image reports. No AWS, Docker or deployment actions."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from check_scan_freshness import validate as fresh
from check_vulnerabilities import finding_key, validate as reviewed

ROOT = Path(__file__).resolve().parent
GLIBC = ('libc-bin', 'libc-l10n', 'libc6', 'locales')
OPENSSL = ('libssl3t64', 'openssl', 'openssl-provider-legacy')
PATCH = {
    **dict.fromkeys(GLIBC, ('2.41-12+deb13u5', '2.41-12+deb13u6')),
    **dict.fromkeys(OPENSSL, ('3.5.9-1~deb13u1', '3.5.10-1~deb13u1')),
    'postgresql-16-cron': ('1.6.8-1.pgdg13+3', '1.6.8-2.pgdg13+1'),
}


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def inventory(report):
    packages, findings = {}, {}
    for result in report['Results']:
        if (result['Class'], result['Type']) == ('os-pkgs', 'debian'):
            for pkg in result['Packages']:
                name = pkg['Name']
                if name in packages:
                    raise ValueError('DUPLICATE_PACKAGE')
                version = pkg['Version']
                if pkg.get('Epoch'):
                    version = str(pkg['Epoch']) + ':' + version
                if pkg.get('Release'):
                    version += '-' + pkg['Release']
                packages[name] = version
        for item in result.get('Vulnerabilities', []):
            if item['Severity'] in ('HIGH', 'CRITICAL'):
                key = finding_key(result, item)
                if key in findings:
                    raise ValueError('DUPLICATE_FINDING')
                fixed = item.get('FixedVersion')
                if fixed is not None and not isinstance(fixed, str):
                    raise ValueError('INVALID_FIXED_VERSION')
                findings[key] = fixed or ''
    return packages, findings


def compare(old, new, old_db, new_db, now=None):
    now = now or datetime.now(timezone.utc)
    if old_db != new_db:
        raise ValueError('DIFFERENT_SCANNER_DATABASE')
    for report in (old, new):
        fresh(report, old_db, now)
    previous = read(ROOT / 'data-contract-transition-review.json')['databaseImage'].split('@')[1]
    candidate = read(ROOT / 'security-refresh-20261214.json')['roles']['db']['imageId']
    baseline = read(ROOT / 'security-review.json')
    if old['Metadata']['ImageID'] != previous or previous == candidate:
        raise ValueError('PREVIOUS_IMAGE')
    counts = reviewed(new, baseline, 'db', candidate, now.astimezone(timezone.utc).date())
    for report in (old, new):
        if (report['SchemaVersion'] != 2 or report['ArtifactType'] != 'container_image'
                or report['Metadata']['OS']['Family'] != 'debian'
                or not report['Metadata']['OS']['Name'].startswith('13.')
                or not report['Metadata']['DiffIDs']):
            raise ValueError('INVALID_DB_REPORT')
    before, prior = inventory(old)
    after, current = inventory(new)
    reference = read(ROOT / 'fixtures/db-495-packages.json')
    if len(before) != len(reference) or len(after) != len(reference):
        raise ValueError('INCOMPLETE_DB_INVENTORY')
    for packages, findings in ((before, prior), (after, current)):
        for kind, _, _, pkg, version, _ in findings:
            if kind == 'os-pkgs' and packages.get(pkg) != version:
                raise ValueError('PACKAGE_FINDING_MISMATCH')
    changes = {name: (before.get(name), after.get(name)) for name in before.keys() | after.keys()
               if before.get(name) != after.get(name)}
    if after != reference or changes != PATCH or after.get('postgresql-16') != '16.16-1.pgdg13+1':
        raise ValueError('PACKAGE_DRIFT')
    if set(current) != {tuple(row) for row in baseline['images']['db']}:
        raise ValueError('RESIDUAL_DRIFT')
    expected = dict(current)
    for pkg in GLIBC + OPENSSL:
        installed, fixed = PATCH[pkg]
        for cve in (('136270',) if pkg in GLIBC else ('107494', '124709')):
            expected['os-pkgs', 'debian', 'CVE-2026-' + cve, pkg, installed, 'HIGH'] = fixed
    if prior != expected:
        raise ValueError('PATCH_DELTA_DRIFT')
    return dict(status='REVIEW_ONLY', removedHigh=len(prior) - len(current), residuals=counts,
                deploymentApproved=False, publicationApproved=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('previous', type=Path)
    parser.add_argument('candidate', type=Path)
    args = parser.parse_args()
    paths = (args.previous, args.candidate)
    inputs = [read(folder / name) for name in ('db.json', 'db-db-metadata.json')
              for folder in paths]
    print(json.dumps(compare(*inputs)))
