"""One-time, reversible Agent config transition for the already approved coach image.

Run as root on the existing GPU. No provider requests or dialogue DB writes.
"""
import argparse
import copy
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import time

from agent_config import AGENT_ENV, HAIKU, candidate, verify_pair
from contracts import compose_contract, require, runtime_contract
from runner import (DockerHost, atomic, command, exclusive, file_digest, trusted_directory,
                    trusted_file, write_json)

POLICY = Path('/etc/hobbytree/ai-release.json')
RELEASE_ROOT = Path('/var/lib/hobbytree-ai-release')
AGENT_ROOT = Path('/var/lib/hobbytree-agent-activation')
IMAGE = ('494915081306.dkr.ecr.ap-northeast-2.amazonaws.com/hobbytree/ai-coach@sha256:'
         '14a83d0e27d444467a4dd7c4fda5c5d5e0f967993c56beb64303e7b71ac6d785')


def replace_preserving_mode(path, raw):
    mode = stat.S_IMODE(Path(path).stat().st_mode)
    atomic(path, raw)
    os.chmod(path, mode)


def expected_runtime(before):
    """Predict the complete Docker runtime; only three reviewed env values may differ."""
    result = copy.deepcopy(before)
    env = result['Config']['Env']
    require(isinstance(env, list) and len(env) == len(set(env)), 'DUPLICATE_RUNTIME_ENV')
    require(all('=' in row for row in env), 'INVALID_RUNTIME_ENV')
    current = dict(row.split('=', 1) for row in env)
    require(len(current) == len(env), 'DUPLICATE_RUNTIME_ENV_NAME')
    require(current.get('COACH_AGENT_ENABLED') in (None, 'false'), 'AGENT_ALREADY_ENABLED')
    for key, value in AGENT_ENV.items():
        require(current.get(key) in (None, value) if key != 'COACH_AGENT_ENABLED'
                else current.get(key) in (None, 'false'), 'AGENT_RUNTIME_SETTING_DRIFT')
    result['Config']['Env'] = [row for row in env if row.split('=', 1)[0] not in AGENT_ENV]
    result['Config']['Env'] += [key + '=' + value for key, value in AGENT_ENV.items()]
    return runtime_contract(result)


def unresolved_journals(root, *, except_id=None):
    """Share the image runner's fail-closed journal barrier across both executors."""
    blocked = []
    for path in root.glob('*/journal.json'):
        if path.parent.name == except_id:
            continue
        record = json.loads(path.read_bytes())
        if record['stage'] not in ('completed', 'rolled_back', 'rejected') \
                and not (path.parent / 'recovered').is_file():
            blocked.append(path.parent.name)
    return blocked


def proposal(policy, original, before):
    """Pure transition contract; retain every unrelated policy/Compose field."""
    target = policy['services']['coach']
    require(policy['enabled'] is True and target['port'] == 8003, 'COACH_POLICY_REQUIRED')
    require(before['Config']['Image'] == IMAGE and before['State']['Running']
            and before['State'].get('Health', {}).get('Status') == 'healthy', 'COACH_IMAGE_OR_HEALTH')
    require(runtime_contract(before) == target['runtimeContract'], 'COACH_RUNTIME_DRIFT')
    require(compose_contract(original, 'coach') == target['composeContract'], 'COACH_COMPOSE_DRIFT')
    proposed = candidate(original, image=IMAGE, model_id=HAIKU)
    verify_pair(original, proposed, image=IMAGE, model_id=HAIKU)
    new_policy = copy.deepcopy(policy)
    # A resolved Compose file is hashed in full for every managed service in it.
    for name, service in policy['services'].items():
        if service['compose'] == target['compose']:
            require(service['composeContract'] == compose_contract(original, name),
                    'SHARED_COMPOSE_DRIFT')
            new_policy['services'][name]['composeContract'] = compose_contract(proposed, name)
    new_policy['services']['coach']['runtimeContract'] = expected_runtime(before)
    require({key for key in target if target[key] != new_policy['services']['coach'][key]}
            == {'composeContract', 'runtimeContract'}, 'AGENT_POLICY_SCOPE')
    return proposed, new_policy


class Host:
    def __init__(self, work, *, recovery=False):
        self.work = work
        self.policy_path = trusted_file(POLICY)
        self.original_policy_raw = ((work / 'original-policy-bytes').read_bytes()
                                    if recovery and (work / 'original-policy-bytes').is_file()
                                    else self.policy_path.read_bytes())
        self.policy = json.loads(self.original_policy_raw)
        self.docker = DockerHost(self.policy, {'service': 'coach'}, work)
        self.compose = self.docker.compose
        self.original_compose_raw = ((work / 'original-compose-bytes').read_bytes()
                                     if recovery and (work / 'original-compose-bytes').is_file()
                                     else self.compose.read_bytes())
        if recovery and (work / 'peers.json').is_file():
            self.peers_before = json.loads((work / 'peers.json').read_bytes())

    def health(self):
        container_id = self.docker.inspect()['Id']
        code = ('import json,urllib.request; '
                'print(urllib.request.urlopen("http://127.0.0.1:8003/health",timeout=8).read().decode())')
        data = json.loads(command(['docker', 'exec', container_id, 'python', '-c', code], timeout=15))
        require(data.get('status') == 'ok' and data.get('llm_configured') is True
                and data.get('llm_model') == HAIKU, 'HAIKU_HEALTH_REQUIRED')

    def peers(self):
        ids = command(['docker', 'ps', '-q']).decode().split()
        peers = {}
        for cid in ids:
            info = json.loads(command(['docker', 'inspect', cid]))[0]
            name = info['Name'].lstrip('/')
            if name.startswith('hobbytree-') and name != 'hobbytree-ai-gpu-production-coach-1':
                peers[name] = [info['Image'], info['State']['StartedAt']]
        return peers

    def preflight(self):
        require(self.policy['minimumFreeBytes'] >= 2 * 1024**3
                and shutil.disk_usage(self.work).free >= self.policy['minimumFreeBytes'],
                'AGENT_DISK_HEADROOM')
        self.docker.protected()
        before = self.docker.inspect()
        require(before['HostConfig']['Memory'] == 5 * 1024**3
                and before['HostConfig']['MemorySwap'] == 5 * 1024**3
                and before['HostConfig']['ReadonlyRootfs'] is True, 'AGENT_HOST_RUNTIME_GUARD')
        for destination in ('/models', '/state/index'):
            require(any(m['Destination'] == destination and m['RW'] is False
                        for m in before['Mounts']), 'AGENT_ASSET_READONLY_REQUIRED')
        resolved = self.docker.render_config()
        proposed, new_policy = proposal(self.policy, resolved, before)
        self.health()
        self.before_runtime = before
        self.peers_before = self.peers()
        atomic(self.work / 'original-compose-bytes', self.original_compose_raw)
        atomic(self.work / 'original-policy-bytes', self.original_policy_raw)
        write_json(self.work / 'peers.json', self.peers_before)
        write_json(self.work / 'candidate-compose', proposed)
        write_json(self.work / 'candidate-policy', new_policy)
        write_json(self.work / 'preflight.json', {
            'image': IMAGE, 'oldComposeSha256': file_digest(self.compose),
            'oldPolicySha256': file_digest(self.policy_path), 'paidCalls': 0,
            'peerCount': len(self.peers_before)})
        return new_policy

    def guard(self, action):
        command(['python3', str(Path(__file__).with_name('drain.py')), action,
                 self.policy['privateIp'], '8003'], timeout=30)

    def recreate(self, raw):
        command(self.docker.base + ['stop', '-t', '40', 'coach'], timeout=90)
        replace_preserving_mode(self.compose, raw)
        command(self.docker.base + ['up', '-d', '--no-deps', '--no-build', '--pull', 'never',
                                    '--force-recreate', '--wait', '--wait-timeout', '600', 'coach'], timeout=680)

    def verify(self, expected_policy, *, check_peers=True):
        after = self.docker.inspect()
        require(after['Config']['Image'] == IMAGE
                and after['State'].get('Health', {}).get('Status') == 'healthy', 'AGENT_COACH_UNHEALTHY')
        require(runtime_contract(after) == expected_policy['services']['coach']['runtimeContract'],
                'AGENT_RUNTIME_UNEXPECTED')
        if check_peers:
            require(self.peers() == self.peers_before, 'AGENT_PEER_CHANGED')
        self.docker.protected()
        self.health()

    def restore(self):
        original_policy = (self.work / 'original-policy-bytes').read_bytes()
        original_compose = (self.work / 'original-compose-bytes').read_bytes()
        baseline = json.loads((self.work / 'preflight.json').read_bytes())
        require(file_digest(self.work / 'original-policy-bytes') == baseline['oldPolicySha256']
                and file_digest(self.work / 'original-compose-bytes') == baseline['oldComposeSha256'],
                'AGENT_RECOVERY_SNAPSHOT_CHANGED')
        require(self.policy_path.read_bytes() in (original_policy,
                (self.work / 'candidate-policy').read_bytes()), 'AGENT_POLICY_RECOVERY_DRIFT')
        require(self.compose.read_bytes() in (original_compose,
                (self.work / 'candidate-compose').read_bytes()), 'AGENT_COMPOSE_RECOVERY_DRIFT')
        replace_preserving_mode(self.policy_path, original_policy)
        self.recreate(original_compose)
        restored = json.loads(original_policy)
        self.verify(restored, check_peers=False)
        require(self.compose.read_bytes() == original_compose
                and self.policy_path.read_bytes() == original_policy, 'AGENT_RESTORE_BYTES')


def apply(host):
    journal = {'stage': 'preflight', 'createdNs': time.time_ns(), 'paidCalls': 0}
    def save(stage):
        journal['stage'] = stage
        write_json(host.work / 'journal.json', journal)
    def save_failure(stage):
        try:
            save(stage)
        except OSError:
            pass  # Preserve the last durable state and continue rollback.
    save('preflight')
    guarded = False
    try:
        new_policy = host.preflight()
        journal['guardStarted'] = True
        save('guarding')
        guarded = True
        host.guard('close')
        time.sleep(180)
        require(host.policy_path.read_bytes() == host.original_policy_raw
                and host.compose.read_bytes() == host.original_compose_raw, 'AGENT_CONFIG_CHANGED_DURING_DRAIN')
        save('switching')
        host.recreate((host.work / 'candidate-compose').read_bytes())
        host.verify(new_policy)
        replace_preserving_mode(host.policy_path, (host.work / 'candidate-policy').read_bytes())
        installed = host.docker.render_config()
        proposed = json.loads((host.work / 'candidate-compose').read_bytes())
        require(all(compose_contract(installed, name) == service['composeContract']
                    for name, service in new_policy['services'].items()
                    if service['compose'] == host.docker.target['compose'])
                and {name: service.get('image') for name, service in installed['services'].items()}
                == {name: service.get('image') for name, service in proposed['services'].items()},
                'AGENT_INSTALLED_COMPOSE_DRIFT')
        save('verified')
        host.guard('open')
        save('completed')
    except BaseException as error:
        journal['failure'] = type(error).__name__
        save_failure('failed')
        if guarded:
            try:
                host.guard('close')
                host.restore()
                host.guard('open')
                save_failure('rolled_back')
            except BaseException as rollback_error:
                journal['rollbackFailure'] = type(rollback_error).__name__
                save_failure('recovery_required')
        else:
            save_failure('rejected')
        raise
    return journal


def recover(host):
    journal_path = host.work / 'journal.json'
    old = json.loads(journal_path.read_bytes())
    require(old['stage'] in ('preflight', 'guarding', 'switching', 'verified', 'failed',
                             'recovery_required', 'completed', 'rolled_back', 'rejected'),
            'AGENT_RECOVERY_NOT_APPLICABLE')
    for other in host.work.parent.glob('*/journal.json'):
        if other.parent != host.work:
            require(json.loads(other.read_bytes())['createdNs'] < old['createdNs'],
                    'AGENT_RECOVERY_SUPERSEDED')
    already_recovered = (host.work / 'recovered').is_file()
    if old['stage'] == 'completed':
        candidate_policy = (host.work / 'candidate-policy').read_bytes()
        candidate_compose = (host.work / 'candidate-compose').read_bytes()
        installed = (host.policy_path.read_bytes(), host.compose.read_bytes())
        if installed == (candidate_policy, candidate_compose):
            host.verify(json.loads(candidate_policy), check_peers=False)
            host.guard('open')
        elif installed == (host.original_policy_raw, host.original_compose_raw):
            # A failed final journal write may leave "completed" durable even
            # while rollback has restored the files but not the container.
            host.guard('close')
            try:
                host.verify(json.loads(host.original_policy_raw), check_peers=False)
            except Exception:
                host.restore()
            host.guard('open')
        else:
            # The same failure can interrupt rollback between restoring policy
            # and Compose. Each file must still match a preserved endpoint.
            require(installed[0] in (candidate_policy, host.original_policy_raw)
                    and installed[1] in (candidate_compose, host.original_compose_raw),
                    'AGENT_COMPLETED_CONFIG_DRIFT')
            host.guard('close')
            host.restore()
            host.guard('open')
    elif already_recovered or old['stage'] in ('rolled_back', 'rejected') or not old.get('guardStarted'):
        # No traffic guard or config mutation has begun.
        require(host.policy_path.read_bytes() == host.original_policy_raw,
                'AGENT_EARLY_RECOVERY_POLICY_DRIFT')
        require(host.compose.read_bytes() == host.original_compose_raw,
                'AGENT_EARLY_RECOVERY_COMPOSE_DRIFT')
        if already_recovered:
            host.verify(json.loads(host.original_policy_raw), check_peers=False)
    else:
        host.guard('close')
        host.restore()
        host.guard('open')
    if not already_recovered:
        write_json(host.work / ('recovery-' + str(time.time_ns()) + '.json'),
                   {'status': 'recovered', 'paidCalls': 0})
        atomic(host.work / 'recovered', b'true')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--id', required=True)
    parser.add_argument('--recover', action='store_true')
    args = parser.parse_args()
    require(re.fullmatch(r'agent-[0-9]{8}-[a-z0-9-]{1,32}', args.id), 'AGENT_ID')
    require(os.geteuid() == 0, 'ROOT_REQUIRED')
    os.umask(0o077)
    release_root = trusted_directory(RELEASE_ROOT)
    AGENT_ROOT.mkdir(mode=0o700, exist_ok=True)
    agent_root = trusted_directory(AGENT_ROOT)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(InterruptedError()))
    with exclusive(release_root):
        with exclusive(agent_root):
            work = agent_root / args.id
            barrier = release_root / args.id
            if args.recover:
                trusted_directory(work)
                if barrier.exists():
                    trusted_directory(barrier)
                require(not unresolved_journals(release_root, except_id=args.id)
                        and not unresolved_journals(agent_root, except_id=args.id),
                        'OTHER_RELEASE_UNRESOLVED')
                recover(Host(work, recovery=True))
                if barrier.exists():
                    atomic(barrier / 'recovered', b'true')
                status = 'recovered'
            else:
                require(not unresolved_journals(release_root)
                        and not unresolved_journals(agent_root), 'OTHER_RELEASE_UNRESOLVED')
                work.mkdir(mode=0o700, exist_ok=False)
                host = Host(work)
                write_json(work / 'journal.json',
                           {'stage': 'preflight', 'createdNs': time.time_ns(),
                            'paidCalls': 0, 'guardStarted': False})
                barrier.mkdir(mode=0o700, exist_ok=False)
                write_json(barrier / 'journal.json',
                           {'stage': 'agent_transition', 'createdNs': time.time_ns()})
                try:
                    status = apply(host)['stage']
                    atomic(barrier / 'recovered', b'true')
                except BaseException:
                    journal = work / 'journal.json'
                    if journal.is_file() and json.loads(journal.read_bytes())['stage'] in ('rolled_back', 'rejected'):
                        atomic(barrier / 'recovered', b'true')
                    raise
    print(json.dumps({'id': args.id, 'status': status, 'paidCalls': 0}))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(json.dumps({'status': 'FAILED_CHECK_PRIVATE_JOURNAL', 'type': type(error).__name__}))
        raise SystemExit(1)
