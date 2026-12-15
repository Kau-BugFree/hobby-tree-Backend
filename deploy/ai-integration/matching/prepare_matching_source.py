"""Export a pinned upstream module with a reviewed backend-only matching replacement."""
import argparse
import hashlib
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent


def reviewed_files():
    lock = json.loads((HERE / 'upstream-lock.json').read_text())
    return lock, {item['path']: item['sha256'] for item in lock['files']}


def read_file(root, name):
    path = root / name
    if path.is_symlink() or not path.is_file() or path.resolve() != path.absolute():
        raise ValueError('SOURCE_PATH_INVALID')
    return path.read_bytes()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def corrected_files():
    return {
        'item_recommender/matching.py': (HERE / 'matching_fix.py').read_bytes(),
        'tests/test_backend_matching.py': (HERE / 'regression.py').read_bytes(),
    }


def provenance(lock):
    return (json.dumps({
        'upstreamRevision': lock['revision'],
        'backendIssue': 478,
        'matchingFix': 'backend-478-v1',
        'upstreamLockSha256': digest((HERE / 'upstream-lock.json').read_bytes()),
        'overrides': {name: digest(raw) for name, raw in corrected_files().items()},
    }, sort_keys=True, indent=2) + '\n').encode()


def prepare(source, destination):
    source, destination = Path(source).absolute(), Path(destination).absolute()
    lock, expected = reviewed_files()
    if destination.exists():
        raise ValueError('DESTINATION_EXISTS')
    # Validate every input before creating output. Never alter the upstream checkout.
    contents = {name: read_file(source, name) for name in expected}
    if any(digest(contents[name]) != sha for name, sha in expected.items()):
        raise ValueError('UPSTREAM_SOURCE_MISMATCH')
    contents.update(corrected_files())
    contents['backend-matching.json'] = provenance(lock)
    for name, raw in contents.items():
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)


def verify(source):
    source = Path(source).absolute()
    lock, expected = reviewed_files()
    expected.update({name: digest(raw) for name, raw in corrected_files().items()})
    expected['backend-matching.json'] = digest(provenance(lock))
    if any(digest(read_file(source, name)) != sha for name, sha in expected.items()):
        raise ValueError('PREPARED_SOURCE_MISMATCH')
    actual = {p.relative_to(source).as_posix() for p in source.rglob('*') if p.is_file()}
    if actual != set(expected):
        raise ValueError('UNREVIEWED_SOURCE_FILE')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify', action='store_true')
    parser.add_argument('source')
    parser.add_argument('destination', nargs='?')
    args = parser.parse_args()
    if args.verify:
        if args.destination:
            parser.error('--verify accepts source only')
        verify(args.source)
    else:
        if not args.destination:
            parser.error('destination is required')
        prepare(args.source, args.destination)
