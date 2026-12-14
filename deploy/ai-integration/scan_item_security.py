"""Fresh pinned Trivy scan with retained raw evidence; no publication or deployment."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys


SCANNER = 'aquasec/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36'
HERE = Path(__file__).resolve().parent


def scan(image, role, output, cache):
    output, cache = output.resolve(), cache.resolve()
    output.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    subprocess.run(['docker', 'run', '--rm',
                    '-v', '/var/run/docker.sock:/var/run/docker.sock:ro',
                    '-v', f'{output}:/out', '-v', f'{cache}:/root/.cache/trivy',
                    SCANNER, 'image', '--image-src', 'docker', '--ignorefile', '/dev/null',
                    '--scanners', 'vuln', '--list-all-pkgs', '--format', 'json',
                    '--output', f'/out/{role}.json', image], check=True, timeout=600)
    # Keep DB timestamp evidence for this scan, rather than silently reusing old reports.
    metadata = output / f'{role}-db-metadata.json'
    shutil.copyfile(cache / 'db/metadata.json', metadata)
    image_id = subprocess.run(['docker', 'image', 'inspect', '--format', '{{.Id}}', image],
                              check=True, capture_output=True, text=True, timeout=30).stdout.strip()
    subprocess.run([sys.executable, str(HERE / 'check_vulnerabilities.py'),
                    str(output / f'{role}.json'), '--role', role, '--image-id', image_id,
                    '--db-metadata', str(metadata)], check=True, timeout=30)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', required=True)
    parser.add_argument('--role', choices=('api', 'db', 'matching'), required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--cache', type=Path, required=True)
    args = parser.parse_args()
    scan(args.image, args.role, args.output, args.cache)
