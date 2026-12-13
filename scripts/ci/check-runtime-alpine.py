"""Fail closed on the reviewed Alpine package/JRE baseline, without network access."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

POLICY = Path('/usr/local/lib/hobbytree/runtime-packages-alpine.json')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def installed_packages(raw):
    packages = {}
    for block in raw.split('\n\n'):
        if not block.strip():
            continue
        names = [line[2:] for line in block.splitlines() if line.startswith('P:')]
        versions = [line[2:] for line in block.splitlines() if line.startswith('V:')]
        require(len(names) == len(versions) == 1 and names[0] and versions[0], 'Malformed APK inventory')
        require(names[0] not in packages, 'Duplicate installed package')
        packages[names[0]] = versions[0]
    require(bool(packages), 'Empty APK inventory')
    return packages


def compare_versions(installed, minimum):
    for value in (installed, minimum):
        require(re.fullmatch(r'[0-9][0-9A-Za-z._+~-]*', value), 'Invalid APK version')
    result = subprocess.run(['/sbin/apk', '--no-network', 'version', '-t', installed, minimum],
                            capture_output=True, text=True, timeout=10)
    value = result.stdout.strip()
    require(result.returncode == 0 and value in ('<', '=', '>'), 'APK comparison failed')
    return value


def validate_distro(raw, branch):
    values = dict(line.split('=', 1) for line in raw.splitlines() if '=' in line)
    require(values.get('ID', '').strip('"') == 'alpine', 'Alpine runtime required')
    version = values.get('VERSION_ID', '').strip('"')
    require(re.fullmatch(r'\d+\.\d+\.\d+', version) and version.rsplit('.', 1)[0] == branch,
            'Unreviewed Alpine release branch')


def validate_java(output, minimum):
    match = re.search(r'version "(\d+(?:\.\d+){1,3})"', output)
    require(match is not None and 'Temurin' in output, 'Stable Temurin runtime required')
    actual = tuple(int(x) for x in match[1].split('.'))
    expected = tuple(int(x) for x in minimum.split('.'))
    require(actual[0] == expected[0] == 21 and actual >= expected, 'Java 21 security baseline not met')


def validate_packages(floors, packages):
    require(isinstance(floors, dict) and bool(floors), 'Package policy required')
    for package, minimum in floors.items():
        require(re.fullmatch(r'[a-z0-9][a-z0-9+_.-]*', package), 'Invalid package name')
        require(package in packages, 'Required package absent: ' + package)
        require(compare_versions(packages[package], minimum) in ('=', '>'), 'Package below reviewed floor: ' + package)



NATIVE_LOCK_HASHES = {'source-lock.json': '95f683b4094471c87b84d1a189ccabc7cb4abf137005e2f35f7191eeb779267a', 'curl-source-lock.json': '51cf3bd71f70b4d060b47d4c3cf6e5ad42a907fa3515ae421586143f7681b257', 'backport-adjustment.json': 'fa0dc3bf2a5fdb3ba9534863a5f1370ce9e78e9bf5cfaf11117855ba1ff8593f', 'SHA256SUMS': '353582e107b13ee272ef57cb2e8be4334d5a40a5668a8761062d27bb73af8e25'}


def validate_native(base=Path('/usr/share/hobbytree/native-security'), files=None):
    for name, digest in NATIVE_LOCK_HASHES.items():
        require(hashlib.sha256((base / name).read_bytes()).hexdigest() == digest,
                'Native source provenance changed: ' + name)
    targets = files or {'curl': Path('/usr/bin/curl'),
                        'libcurl.so.4.8.0': Path('/usr/lib/libcurl.so.4.8.0'),
                        'libexpat.so.1.14.0': Path('/usr/lib/libexpat.so.1.14.0')}
    lines = (base / 'BINARY-SHA256SUMS').read_text().splitlines()
    recorded = {}
    for line in lines:
        digest, name = line.split('  ', 1)
        require(re.fullmatch('[0-9a-f]{64}', digest) and name in targets and name not in recorded,
                'Invalid native binary inventory')
        recorded[name] = digest
    require(recorded.keys() == targets.keys(), 'Incomplete native binary inventory')
    for name, path in targets.items():
        require(hashlib.sha256(path.read_bytes()).hexdigest() == recorded[name],
                'Native patched binary changed: ' + name)


def main():
    require(len(sys.argv) == 1, 'Policy overrides prohibited')
    policy = json.loads(POLICY.read_text(encoding='utf-8'))
    require(policy.get('format') == 1, 'Unsupported policy format')
    validate_distro(Path('/etc/os-release').read_text(), policy['alpineBranch'])
    packages = installed_packages(Path('/lib/apk/db/installed').read_text())
    validate_packages(policy['packages'], packages)
    require(not any(name.startswith(('gnupg', 'gpg')) for name in packages), 'Unneeded GnuPG present')
    validate_native()
    require(Path('/usr/lib/libcurl.so.4').resolve() == Path('/usr/lib/libcurl.so.4.8.0'), 'Unexpected curl ABI path')
    require(Path('/usr/lib/libexpat.so.1').resolve() == Path('/usr/lib/libexpat.so.1.14.0'), 'Unexpected Expat ABI path')
    curl = subprocess.run(['curl', '--version'], capture_output=True, text=True, timeout=10)
    require(curl.returncode == 0 and curl.stdout.startswith('curl 8.24.0 ') and 'libcurl/8.24.0' in curl.stdout, 'Patched curl unavailable')
    result = subprocess.run(['java', '-version'], capture_output=True, text=True, timeout=20)
    require(result.returncode == 0, 'Java runtime unavailable')
    validate_java(result.stdout + result.stderr, policy['javaMinimum'])
    for name in policy['packages']:
        print(name + ' ' + packages[name])
    print('Temurin Java 21 security baseline verified')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print('RUNTIME_ALPINE_REJECTED: ' + str(exc), file=sys.stderr)
        raise SystemExit(1)
