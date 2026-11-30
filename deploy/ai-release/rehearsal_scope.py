"""Opt-in Linux mount-namespace rehearsal; never swap production policy or journals.

No AWS operation is performed here. The fixed runner still enforces ECR, manifest,
runtime and scan contracts. Host execution requires a separately approved window.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

from contracts import require, validate_manifest
from runner import trusted_directory, trusted_file, write_json

POLICY = Path('/etc/hobbytree/ai-release.json')
JOURNAL = Path('/var/lib/hobbytree-ai-release')
INSTALLED = Path('/opt/hobbytree-ai-release/runner.py')
SCOPES = Path('/var/lib/hobbytree-ai-rehearsal')
RUNNER_HASHES = {
    'runner.py': 'afe91bb9f0e287713af0764ed6485d2f6673423c5a79904443db4144318ebde3',
    'contracts.py': 'c8ea8afa4ce13bac208ae5db68d989acc0b8c4edd0dd087a71c547d5e74e89f2',
    'drain.py': '17438ffbdaf3f7f3f5790d5458e76b0d803979e5d022de197fc39ba046430a66',
}


def verify_installed_runner():
    """Fixed reviewed bytes only; no auto-adoption of a newly installed runner."""
    for name, expected in RUNNER_HASHES.items():
        installed = trusted_file(INSTALLED.with_name(name))
        require(hashlib.sha256(installed.read_bytes()).hexdigest() == expected, 'INSTALLED_RUNNER_DRIFT')


def inventory(root):
    """Preserve bytes and modes, including failed/unfinished records; reject links."""
    result = {}
    for path in [root, *sorted(root.rglob('*'))] if root.is_dir() else [root]:
        mode = path.lstat().st_mode
        require(stat.S_ISREG(mode) or stat.S_ISDIR(mode), 'UNSAFE_EVIDENCE_ENTRY')
        value = {'mode': stat.S_IMODE(mode)}
        if path.is_file():
            require(path.stat().st_nlink == 1, 'HARDLINK_EVIDENCE_ENTRY')
            value['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
        result[str(path.relative_to(root))] = value
    return result


def within(root, value):
    path = Path(value)
    require(path.is_absolute() and '..' not in path.parts, 'ABSOLUTE_TRIAL_PATH')
    require(path.is_relative_to(root) and path != root, 'TRIAL_PATH_ESCAPE')
    trusted_file(path) if path.is_file() else trusted_directory(path)
    return path


def validate_trial(root, manifest, recover=False):
    """Deliberately narrow synthetic-only input; no production sessions or secrets."""
    trusted_directory(root)
    policy = json.loads(trusted_file(root / 'policy.json').read_bytes())
    require(policy['enabled'] is True and set(policy['services']) == {'coach'}, 'COACH_TRIAL_ONLY')
    target = policy['services']['coach']
    require(target['project'] == 'ht-ai-rehearsal-' + root.name, 'TRIAL_PROJECT')
    env = within(root, target['envFile'])
    require(env.read_bytes() == b'', 'NO_TRIAL_SECRETS')
    compose = json.loads(within(root, target['compose']).read_bytes())
    require(set(compose) <= {'services', 'name'} and 'services' in compose, 'SYNTHETIC_COMPOSE_ONLY')
    require(compose.get('name', target['project']) == target['project'], 'TRIAL_PROJECT')
    require(set(compose['services']) == {'coach'}, 'COACH_TRIAL_ONLY')
    service = compose['services']['coach']
    allowed = {'image', 'network_mode', 'read_only', 'cap_drop', 'security_opt', 'volumes',
               'mem_limit', 'pids_limit', 'stop_grace_period'}
    require(allowed <= set(service) and set(service) <= allowed | {'command', 'entrypoint'},
            'TRIAL_COMPOSE_FIELDS')
    require(service.get('command') is None and service.get('entrypoint') is None, 'TRIAL_ENTRYPOINT')
    require(service['network_mode'] == 'none' and service['read_only'] is True,
            'OFFLINE_TRIAL_REQUIRED')
    require(service['cap_drop'] == ['ALL'] and service['security_opt'] == ['no-new-privileges:true'],
            'TRIAL_PRIVILEGES')
    # Compose may persist bytes as a decimal string after the first image-only edit.
    # Accept only the same bounded value; never coerce floats, bools or other units.
    memory = service['mem_limit']
    require(((type(memory) is int and memory == 134217728)
             or (type(memory) is str and memory in ('128m', '134217728')))
            and service['pids_limit'] == 32
            and service['stop_grace_period'] == '1s', 'TRIAL_LIMITS')
    mounts = service['volumes']
    require(len(mounts) == 3, 'TRIAL_MOUNTS')
    expected = {'/models': True, '/state/index': True, '/state': False}
    require({m['target'] for m in mounts} == set(expected), 'TRIAL_MOUNTS')
    for mount in mounts:
        require({'type', 'source', 'target', 'bind'} <= set(mount)
                and set(mount) <= {'type', 'source', 'target', 'read_only', 'bind'}, 'TRIAL_MOUNT_FIELDS')
        require(mount['type'] == 'bind' and mount.get('read_only', False) is expected[mount['target']]
                and mount['bind'] == {'create_host_path': False}, 'TRIAL_BIND')
        require('$' not in mount['source'], 'TRIAL_SOURCE_INTERPOLATION')
        within(root, mount['source'])
        inventory(Path(mount['source']))  # No nested links back into production state.
    require(policy['protectedTrees'] and policy['protectedFiles'], 'TRIAL_PROTECTION_REQUIRED')
    for value in [*policy['protectedFiles'], *policy['protectedTrees']]:
        within(root, value)
    validate_manifest(manifest)
    require(manifest['service'] == 'coach', 'COACH_TRIAL_ONLY')
    allowed_images = {manifest['previousImage'], manifest['image']} if recover else {manifest['previousImage']}
    require(service['image'] in allowed_images, 'TRIAL_PREVIOUS_IMAGE')
    require(target['port'] == 8003, 'COACH_PORT_ONLY')
    trusted_directory(root / 'journal')
    return policy


def namespace_child(root, command, original_namespace, lock_fd):
    """Only called after unshare. A crash needs no host-file rollback."""
    require(os.readlink('/proc/self/ns/mnt') != original_namespace, 'PRIVATE_MOUNT_NAMESPACE_REQUIRED')
    for source, destination in ((root / 'policy.json', POLICY), (root / 'journal', JOURNAL)):
        subprocess.run(['mount', '--bind', str(source), str(destination)], check=True, capture_output=True)
    subprocess.run(['mount', '-o', 'remount,bind,ro', str(POLICY)], check=True, capture_output=True)
    # Inherit the production lock even when the supervising process is killed.
    return subprocess.run(command, pass_fds=(lock_fd,), check=False).returncode


def isolated_command(root, command):
    """Library entry point for tests; CLI exposes only the installed fixed runner."""
    trusted_directory(root)
    trusted_file(POLICY)
    trusted_directory(JOURNAL)
    require(json.loads(POLICY.read_bytes())['enabled'] is False, 'PRODUCTION_MUST_STAY_DISABLED')
    # Provision an empty release.lock in the approved setup, never silently create it here.
    trusted_file(JOURNAL / 'release.lock')
    with (JOURNAL / 'release.lock').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        before = {'policy': inventory(POLICY), 'journal': inventory(JOURNAL)}
        stamp = str(time.time_ns())
        write_json(root / ('before-' + stamp + '.json'), before)
        code = ('import sys; from pathlib import Path; import rehearsal_scope as r; '
                'sys.exit(r.namespace_child(Path(sys.argv[1]), __import__("json").loads(sys.argv[2]), '
                'sys.argv[3], int(sys.argv[4])))')
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parent))
        result = subprocess.run(['unshare', '--mount', '--propagation', 'private', sys.executable,
                                 '-c', code, str(root), json.dumps(command),
                                 os.readlink('/proc/self/ns/mnt'), str(lock.fileno())],
                                env=env, pass_fds=(lock.fileno(),), check=False)
        after = {'policy': inventory(POLICY), 'journal': inventory(JOURNAL)}
        unchanged = before == after
        write_json(root / ('after-' + stamp + '.json'),
                   {'productionUnchanged': unchanged, 'exitCode': result.returncode, 'evidence': after})
        require(unchanged, 'PRODUCTION_EVIDENCE_CHANGED_STOP')
        return result.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--id', required=True)
    parser.add_argument('--manifest', required=True)
    parser.add_argument('--recover', action='store_true')
    parser.add_argument('--approved-host-trial', action='store_true')
    args = parser.parse_args()
    require(args.approved_host_trial, 'HOST_TRIAL_APPROVAL_REQUIRED')
    require(re.fullmatch(r'[a-z0-9][a-z0-9-]{0,39}', args.id), 'TRIAL_ID')
    root = SCOPES / args.id
    manifest_file = within(root, args.manifest)
    manifest = validate_manifest(json.loads(manifest_file.read_bytes()))
    validate_trial(root, manifest, args.recover)
    verify_installed_runner()
    import base64
    os.environ['SSM_Manifest'] = base64.b64encode(manifest_file.read_bytes()).decode()
    return isolated_command(root, [sys.executable, str(INSTALLED)] + (['--recover'] if args.recover else []))


if __name__ == '__main__':
    sys.exit(main())
