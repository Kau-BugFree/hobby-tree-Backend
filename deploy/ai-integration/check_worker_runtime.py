"""Run a source-bound worker probe without network or production mounts."""
import argparse
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent


def check(image):
    lock = json.loads((ROOT / 'source-lock.json').read_text(encoding='utf8'))
    hashes = {entry['path']: entry['sha256'] for entry in lock['files']
              if entry['path'].startswith('item_recommender/')}
    result = subprocess.run(
        ['docker', 'run', '--rm', '-i', '--network', 'none', '--read-only', '--cap-drop', 'ALL',
         '--security-opt', 'no-new-privileges:true', '--tmpfs', '/tmp:rw,mode=1777',
         '--entrypoint', 'python', image, '-', json.dumps(hashes, separators=(',', ':'))],
        input=(ROOT / 'probe_worker.py').read_text(encoding='utf8'),
        capture_output=True, text=True, encoding='utf8', timeout=120)
    if result.returncode:
        raise ValueError('WORKER_BOUNDARY_PROBE_FAILED')
    report = json.loads(result.stdout)
    if (report.get('status') != 'WORKER_BOUNDARIES_VERIFIED' or report.get('externalCalls') != 0
            or report.get('rateLimit') != 10):
        raise ValueError('WORKER_BOUNDARY_RESULT_INVALID')
    print(json.dumps(report))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--image', required=True)
    check(parser.parse_args().image)
