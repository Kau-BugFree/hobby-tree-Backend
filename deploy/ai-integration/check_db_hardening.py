"""Local DB hardening evidence only. Never publish or switch a database."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess

import check_db_runtime
import check_security_surface
from check_db_patch import ROOT, inventory, read
from check_scan_freshness import validate as fresh
from check_vulnerabilities import validate as reviewed

BASE = read(ROOT / 'security-refresh-20261214.json')['roles']['db']['imageId']
SITE = '/usr/local/share/perl/5.40.1/'
MODULES = {
    'File/Path.pm': ('2.23', 'b1207a311f374105424c25a058334c69a03491d15f370a4903566e6ef293ac75'),
    'Module/Load.pm': ('0.40', '9e5fdc4a9afe31243056c69a9bd1e6b642181697c9ea54e4c2f04b4d6d5f35a8'),
    'CPAN/Meta/YAML.pm': ('0.022', 'e4e012a98ea2ba40b6fabb3c40e0a85009da5530bf934f44c4f6c50988ce72d9'),
}


def verify_reports(parent, candidate, report, metadata, now=None):
    now = now or datetime.now(timezone.utc)
    layers = candidate['RootFS']['Layers']
    if (parent['Id'] != BASE or candidate['Id'] == BASE or not layers
            or layers[:-1] != parent['RootFS']['Layers'] or candidate['Config'] != parent['Config']
            or (candidate['Os'], candidate['Architecture']) != ('linux', 'amd64')):
        raise ValueError('DB_PARENT_OR_RUNTIME_DRIFT')
    if report['Metadata']['DiffIDs'] != layers:
        raise ValueError('DB_LAYER_DRIFT')
    fresh(report, metadata, now)
    baseline = read(ROOT / 'security-review.json')
    counts = reviewed(report, baseline, 'db', candidate['Id'], now.astimezone(timezone.utc).date())
    packages, findings = inventory(report)
    expected = read(ROOT / 'fixtures/db-495-packages.json')
    del expected['less']
    if packages != expected:
        raise ValueError('DB_PACKAGE_DRIFT')
    if set(findings) != {tuple(row) for row in baseline['images']['db']}:
        raise ValueError('DB_RESIDUAL_DRIFT')
    return counts


def probe(image, *args):
    return subprocess.check_output([
        'docker', 'run', '--rm', '--pull', 'never', '--network', 'none', '--read-only',
        '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges:true', '--user', '999:999',
        '--entrypoint', args[0], image, *args[1:]], text=True, timeout=60)


def verify_runtime(image, run=probe):
    run(image, 'sh', '-ec', """
        test -f /usr/bin/login
        test "$(stat -c '%u:%g:%a' /usr/bin/login)" = 0:0:0
        test "$(dpkg-statoverride --list /usr/bin/login)" = 'root root 0 /usr/bin/login'
        test ! -e /usr/bin/less
        if command -v less >/dev/null; then exit 1; fi
        psql --version
        pg_isready --version
    """)
    for path, (version, digest) in MODULES.items():
        name = path[:-3].replace('/', '::')
        # Validate the loaded file, not just the distribution's version string.
        script = 'print $' + name + '::VERSION, " ", $INC{"' + path + '"}'
        for flags in ([], ['-T']):
            result = run(image, 'perl', *flags, '-M' + name, '-e', script)
            if result != version + ' ' + SITE + path:
                raise ValueError('DB_MODULE_LOAD_DRIFT')
        if run(image, 'sha256sum', SITE + path).strip() != digest + '  ' + SITE + path:
            raise ValueError('DB_MODULE_HASH_DRIFT')


def inspect(image):
    return json.loads(subprocess.check_output(['docker', 'image', 'inspect', image], timeout=30))[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', help='Exact local candidate image ID')
    parser.add_argument('scan', type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r'sha256:[0-9a-f]{64}', args.image):
        parser.error('A full image ID is required')
    candidate = inspect(args.image)
    if candidate['Id'] != args.image:
        raise ValueError('DB_IMAGE_DRIFT')
    counts = verify_reports(inspect(BASE), candidate, read(args.scan / 'db.json'),
                            read(args.scan / 'db-db-metadata.json'))
    check_db_runtime.check(args.image, probe)
    verify_runtime(args.image)
    check_security_surface.check(args.image, 'db')
    print(json.dumps(dict(status='REVIEW_ONLY', image=args.image, residuals=counts,
                          publicationApproved=False, deploymentApproved=False)))


if __name__ == '__main__':
    main()
