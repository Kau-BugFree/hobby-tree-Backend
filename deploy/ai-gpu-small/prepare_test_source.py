"""Canonical test-only export; restore one frozen fixture's reviewed CRLF bytes."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from prepare_source import PREFIX, REVISION, export

FIXTURE = 'data/recipe_eval_cases.jsonl'
GIT_LF_SHA256 = 'e3c928878bcaec152f31b44378ec6d0899ac16ba21cb8bd0340858f0ba4a3f7a'
FROZEN_CRLF_SHA256 = 'e0a508e030d5ae094180a791c89faaf53c70b2b2aaa7945a4b13811ff96f5122'


def restore_fixture(raw):
    digest = hashlib.sha256(raw).hexdigest()
    if digest == FROZEN_CRLF_SHA256:
        return raw
    if digest != GIT_LF_SHA256:
        raise ValueError('UNREVIEWED_EVALUATION_FIXTURE')
    restored = raw.replace(b'\n', b'\r\n')
    if hashlib.sha256(restored).hexdigest() != FROZEN_CRLF_SHA256:
        raise ValueError('FROZEN_FIXTURE_RESTORATION_FAILED')
    return restored


def prepare(repository, destination):
    destination = Path(destination)
    export(repository, destination)
    original = destination / 'source.json'
    original.rename(destination / 'runtime-source.original.json')
    def git(*args):
        return subprocess.check_output(['git', '-C', str(repository), *args])
    names = git('ls-tree', '-r', '--name-only', REVISION, PREFIX).decode().splitlines()
    for name in names:
        relative = name[len(PREFIX):]
        if not relative.startswith(('tests/', 'scripts/')) or not relative.endswith('.py'):
            continue
        if '\\' in relative or any(part in ('', '.', '..') for part in relative.split('/')):
            raise ValueError('TEST_SOURCE_PATH')
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(git('show', REVISION + ':' + name))
    fixture = destination / FIXTURE
    fixture.write_bytes(restore_fixture(fixture.read_bytes()))
    files = {p.relative_to(destination).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in destination.rglob('*') if p.is_file()}
    receipt = {'revision': REVISION, 'testOnly': True, 'files': files,
               'restoredFixture': FIXTURE, 'fixtureSha256': FROZEN_CRLF_SHA256,
               'productionBuildSourceChanged': False}
    (destination / 'test-source.json').write_text(json.dumps(receipt, sort_keys=True), encoding='utf-8')
    return {'revision': REVISION, 'testOnly': True, 'files': len(files), 'fixtureSha256': FROZEN_CRLF_SHA256}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('repository', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    print(json.dumps(prepare(args.repository, args.destination)))
