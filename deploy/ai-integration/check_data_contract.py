"""Observe two pinned images and exercise synthetic SQLite old -> new -> old, offline."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import uuid

from data_contract import prepare, require, review


def docker(*args, data=None):
    r = subprocess.run(['docker', *args], input=data, capture_output=True, text=True,
                       encoding='utf8', timeout=120)
    require(r.returncode == 0, 'DATA_CONTRACT_DOCKER_FAILED')
    return r.stdout


def cleanup(kind, name):
    """Remove only this invocation's fixture; never mask the primary failure."""
    primary_failure = sys.exc_info()[0] is not None
    args = ('rm', '-f', name) if kind == 'container' else ('volume', 'rm', name)
    try:
        result = subprocess.run(['docker', *args], capture_output=True, text=True,
                                encoding='utf8', timeout=30)
        absent = ('No such container:' if kind == 'container' else 'no such volume')
        require(result.returncode == 0 or absent.lower() in result.stderr.lower(),
                'DATA_FIXTURE_CLEANUP_FAILED')
    except (OSError, subprocess.SubprocessError, ValueError):
        if not primary_failure:
            raise
        print('DATA_FIXTURE_CLEANUP_FAILED: ' + name, file=sys.stderr)


def run_fixture(*args):
    name = 'item-contract-' + uuid.uuid4().hex
    try:
        return docker('run', '--name', name, '--pull=never', *args)
    finally:
        cleanup('container', name)


def observe(image, expected):
    info = json.loads(docker('image', 'inspect', image))[0]
    require(info['Id'] in expected['imageIds'], 'DATA_IMAGE_MISMATCH')
    require(info['Os'] == 'linux' and info['Architecture'] == 'amd64', 'DATA_IMAGE_PLATFORM')
    source = info['Config'].get('Labels', {}).get('org.opencontainers.image.revision')
    require(source == expected['source'], 'DATA_SOURCE_MISMATCH')
    program = """import hashlib,json,sys
from pathlib import Path
files=json.loads(sys.argv[1]);result={}
for name in files:
 p=Path(name)
 if p.is_symlink() or not p.is_file():raise ValueError('SOURCE_FILE_INVALID')
 result[name]=hashlib.sha256(p.read_bytes()).hexdigest()
print(json.dumps(result))
"""
    hashes = json.loads(run_fixture('--network', 'none', '--read-only', '--cap-drop', 'ALL',
                              '--security-opt', 'no-new-privileges:true', '--entrypoint', 'python',
                              info['Id'], '-c', program, json.dumps(sorted(expected['files']))))
    require(hashes == expected['files'], 'DATA_FILES_MISMATCH')
    return {'imageId': info['Id'], 'source': source, 'files': hashes}


def check(previous, candidate):
    spec = review()
    observations = {role: observe(image, spec[role]) for role, image in
                    (('previous', previous), ('candidate', candidate))}
    volume = 'item-contract-' + uuid.uuid4().hex[:16]
    try:
        docker('volume', 'create', volume)
        run_fixture('--network', 'none', '--read-only', '--user', '0:0',
               '-v', volume + ':/fixture', '--entrypoint', 'python', observations['previous']['imageId'],
               '-c', "import os;os.chown('/fixture',10001,10001)")
        counts, integrity, circuits = [], [], []
        program = """import json,sqlite3,sys
from pathlib import Path
from item_recommender.provider_state import ProviderState
p=Path('/fixture/state.sqlite3');s=ProviderState(p,'a'*64,6,3,60,10)
s.reserve(1000.0)
with sqlite3.connect(p) as c:
 if sys.argv[1]=='0':c.execute('UPDATE provider_circuits SET failures=2,generation=7')
 row=c.execute('SELECT failures,open_until,probe_until,generation FROM provider_circuits').fetchone()
 print(json.dumps({'count':c.execute('SELECT count(*) FROM provider_calls').fetchone()[0],
  'integrity':c.execute('PRAGMA integrity_check').fetchone()[0],'circuit':row}))
"""
        for index, role in enumerate(('previous', 'candidate', 'previous')):
            result = json.loads(run_fixture('--network', 'none', '--read-only', '--cap-drop', 'ALL',
                                       '--security-opt', 'no-new-privileges:true', '-v', volume + ':/fixture',
                                       '--entrypoint', 'python', observations[role]['imageId'],
                                       '-c', program, str(index)))
            counts.append(result['count']); integrity.append(result['integrity']); circuits.append(result['circuit'])
        observations['providerStateRoundtrip'] = {'sequence': ['previous', 'candidate', 'previous'],
            'counts': counts, 'integrity': integrity, 'circuits': circuits, 'externalCalls': 0}
        return prepare(observations)
    finally:
        # Only the random synthetic volume created by this invocation. No prune or host mount.
        cleanup('volume', volume)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--previous-image', required=True)
    parser.add_argument('--candidate-image', required=True)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    try:
        require(not args.output.exists(), 'DATA_EVIDENCE_ALREADY_EXISTS')
        result = check(args.previous_image, args.candidate_image)
        with args.output.open('x', encoding='utf8') as f:
            json.dump(result, f, indent=2)
        print(json.dumps({'status': 'DATA_COMPATIBILITY_VERIFIED', 'dataContract': result['dataContract'],
                          'externalCalls': 0, 'deploymentApproved': False}))
    except (ValueError, KeyError, OSError, subprocess.SubprocessError):
        raise SystemExit('DATA_COMPATIBILITY_CHECK_FAILED') from None
