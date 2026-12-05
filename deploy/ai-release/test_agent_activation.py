"""Offline Agent activation contracts and rollback tests; no Docker or provider calls."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent_activation import (IMAGE, apply, expected_runtime, proposal, recover,
                              require_pending_recovery, unresolved_journals)
from contracts import compose_contract, runtime_contract
from test_agent_config import baseline


def before_container():
    return {'Config': {'Image': IMAGE, 'Env': ['COACH_LLM_ENABLED=true', 'OTHER=same'],
                       'User': '10001:10001', 'Entrypoint': ['python'], 'Cmd': ['app'],
                       'WorkingDir': '/service', 'Healthcheck': {'Test': ['CMD', 'true']}},
            'State': {'Running': True, 'Health': {'Status': 'healthy'}},
            'Mounts': [{'Type': 'bind', 'Source': '/models', 'Destination': '/models', 'RW': False},
                       {'Type': 'bind', 'Source': '/index', 'Destination': '/state/index', 'RW': False}],
            'HostConfig': {'ReadonlyRootfs': True, 'Privileged': False, 'CapDrop': ['ALL'],
                           'CapAdd': [], 'SecurityOpt': ['no-new-privileges:true'],
                           'Memory': 5 * 1024**3, 'MemorySwap': 5 * 1024**3,
                           'PortBindings': {}, 'NanoCpus': 0, 'PidsLimit': 256,
                           'DeviceRequests': [], 'RestartPolicy': {'Name': 'unless-stopped'},
                           'NetworkMode': 'bridge'},
            'NetworkSettings': {'Networks': {'default': {}}}}


def inputs():
    old = baseline()
    old['services']['coach']['image'] = IMAGE
    old['services']['coach']['environment']['COACH_LLM_ENABLED'] = 'true'
    before = before_container()
    policy = {'enabled': True, 'services': {'coach': {'port': 8003, 'compose': '/same/compose',
              'composeContract': compose_contract(old, 'coach'),
              'runtimeContract': runtime_contract(before), 'image': IMAGE},
              'recommender': {'compose': '/same/compose',
                              'composeContract': compose_contract(old, 'recommender'),
                              'runtimeContract': 'peer-runtime-unchanged'}},
              'protectedFiles': {'/model': 'unchanged'}}
    return policy, old, before


class AgentActivationContract(unittest.TestCase):
    def test_only_agent_env_and_two_policy_contracts_change(self):
        policy, old, before = inputs()
        old_copy, policy_copy = copy.deepcopy(old), copy.deepcopy(policy)
        new, new_policy = proposal(policy, old, before)
        self.assertEqual(old, old_copy)
        self.assertEqual(policy, policy_copy)
        self.assertEqual(new['services']['recommender'], old['services']['recommender'])
        self.assertEqual(new['secrets'], old['secrets'])
        self.assertEqual(new['services']['coach']['environment']['COACH_AGENT_ENABLED'], 'true')
        self.assertEqual(new_policy['services']['coach']['runtimeContract'], expected_runtime(before))
        self.assertEqual(new_policy['services']['coach']['composeContract'], compose_contract(new, 'coach'))
        self.assertEqual(new_policy['services']['recommender']['composeContract'],
                         compose_contract(new, 'recommender'))
        self.assertEqual(new_policy['services']['recommender']['runtimeContract'],
                         'peer-runtime-unchanged')
        self.assertEqual(new_policy['protectedFiles'], policy['protectedFiles'])

    def test_image_health_runtime_and_compose_drift_fail_closed(self):
        for fault in ('image', 'health', 'runtime', 'compose', 'disabled'):
            policy, old, before = inputs()
            if fault == 'image': before['Config']['Image'] = IMAGE[:-1] + '0'
            if fault == 'health': before['State']['Health']['Status'] = 'unhealthy'
            if fault == 'runtime': before['Config']['Env'].append('DRIFT=yes')
            if fault == 'compose': old['services']['coach']['environment']['KEEP'] = 'changed'
            if fault == 'disabled': policy['enabled'] = False
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                proposal(policy, old, before)

    def test_duplicate_env_name_rejected(self):
        before = before_container()
        before['Config']['Env'].append('OTHER=different')
        with self.assertRaisesRegex(ValueError, 'DUPLICATE_RUNTIME_ENV_NAME'):
            expected_runtime(before)

    def test_shared_compose_policy_drift_rejected(self):
        policy, old, before = inputs()
        policy['services']['recommender']['composeContract'] = 'stale'
        with self.assertRaisesRegex(ValueError, 'SHARED_COMPOSE_DRIFT'):
            proposal(policy, old, before)

    def test_image_runner_barrier_remains_until_resolution_marker(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            work = root / 'agent-20261205-01'
            work.mkdir()
            (work / 'journal.json').write_text(json.dumps(
                {'stage': 'agent_transition', 'createdNs': 1}))
            self.assertEqual(unresolved_journals(root), ['agent-20261205-01'])
            self.assertEqual(unresolved_journals(root, except_id=work.name), [])
            (work / 'recovered').write_text('true')
            self.assertEqual(unresolved_journals(root), [])


class FakeHost:
    def __init__(self, directory, fail_at=None):
        self.work = Path(directory) / 'work'
        self.work.mkdir()
        self.policy_path = Path(directory) / 'policy'
        self.compose = Path(directory) / 'compose'
        self.original_policy_raw = b'old-policy'
        self.original_compose_raw = b'old-compose'
        self.policy_path.write_bytes(self.original_policy_raw)
        self.compose.write_bytes(self.original_compose_raw)
        self.fail_at = fail_at
        self.calls = []
        self.proposed = {'services': {'coach': {'image': IMAGE, 'environment':
                         {'COACH_AGENT_ENABLED': 'true'}}}}
        self.docker = type('FakeDocker', (), {'render_config': lambda _: self.proposed,
                                             'target': {'compose': '/same/compose'}})()

    def preflight(self):
        self.calls.append('preflight')
        if self.fail_at == 'preflight':
            raise ValueError('PREFLIGHT_FAIL')
        (self.work / 'candidate-compose').write_bytes(json.dumps(self.proposed).encode())
        (self.work / 'candidate-policy').write_bytes(b'new-policy')
        return {'services': {'coach': {'compose': '/same/compose', 'composeContract':
                compose_contract(self.proposed, 'coach')}}}

    def guard(self, action):
        self.calls.append('guard-' + action)

    def recreate(self, raw):
        self.calls.append('recreate-' + raw.decode())
        self.compose.write_bytes(raw)

    def verify(self, policy, *, check_peers=True):
        self.calls.append('verify')
        if self.fail_at == 'verify':
            raise ValueError('VERIFY_FAIL')

    def restore(self):
        self.calls.append('restore')
        self.policy_path.write_bytes(self.original_policy_raw)
        self.compose.write_bytes(self.original_compose_raw)


class AgentActivationFlow(unittest.TestCase):
    @staticmethod
    def local_json(path, value):
        Path(path).write_text(json.dumps(value))

    def test_verify_failure_restores_and_opens_guard(self):
        with tempfile.TemporaryDirectory() as directory, patch('agent_activation.time.sleep'), \
                patch('agent_activation.write_json', side_effect=self.local_json):
            host = FakeHost(directory, 'verify')
            with self.assertRaisesRegex(ValueError, 'VERIFY_FAIL'):
                apply(host)
            self.assertEqual(host.policy_path.read_bytes(), b'old-policy')
            self.assertEqual(host.compose.read_bytes(), b'old-compose')
            self.assertEqual(json.loads((host.work / 'journal.json').read_bytes())['stage'], 'rolled_back')
            self.assertEqual(host.calls[-3:], ['guard-close', 'restore', 'guard-open'])

    def test_preflight_failure_does_not_touch_guard_or_service(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch('agent_activation.write_json', side_effect=self.local_json):
            host = FakeHost(directory, 'preflight')
            with self.assertRaisesRegex(ValueError, 'PREFLIGHT_FAIL'):
                apply(host)
            self.assertEqual(host.calls, ['preflight'])
            self.assertEqual(json.loads((host.work / 'journal.json').read_bytes())['stage'], 'rejected')

    def test_success_records_completion_and_preserves_other_services(self):
        with tempfile.TemporaryDirectory() as directory, patch('agent_activation.time.sleep'), \
                patch('agent_activation.write_json', side_effect=self.local_json), \
                patch('agent_activation.replace_preserving_mode',
                      side_effect=lambda path, raw: Path(path).write_bytes(raw)):
            host = FakeHost(directory)
            result = apply(host)
            self.assertEqual(result['stage'], 'completed')
            self.assertEqual(host.policy_path.read_bytes(), b'new-policy')
            self.assertEqual(host.calls, ['preflight', 'guard-close', 'recreate-' +
                             json.dumps(host.proposed), 'verify', 'guard-open'])

    def test_recovery_keeps_failure_journal_and_writes_receipt(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch('agent_activation.write_json', side_effect=self.local_json), \
                patch('agent_activation.atomic', side_effect=lambda path, raw:
                      Path(path).write_bytes(raw)):
            host = FakeHost(directory)
            host.original_policy_raw = b'{}'
            host.policy_path.write_bytes(b'{}')
            self.local_json(host.work / 'journal.json',
                            {'stage': 'failed', 'createdNs': 1, 'guardStarted': True})
            original = (host.work / 'journal.json').read_bytes()
            recover(host)
            self.assertEqual((host.work / 'journal.json').read_bytes(), original)
            self.assertEqual((host.work / 'recovered').read_bytes(), b'true')
            self.assertEqual(host.calls, ['guard-close', 'restore', 'guard-open'])
            recover(host)  # image-release barrier may not have been marked yet
            self.assertEqual(host.calls[-1], 'verify')
            self.assertEqual((host.work / 'journal.json').read_bytes(), original)

    def test_recovery_before_guard_does_not_recreate_coach(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch('agent_activation.write_json', side_effect=self.local_json), \
                patch('agent_activation.atomic', side_effect=lambda path, raw:
                      Path(path).write_bytes(raw)):
            host = FakeHost(directory)
            self.local_json(host.work / 'journal.json', {'stage': 'failed', 'createdNs': 1})
            recover(host)
            self.assertEqual(host.calls, [])

    def test_recovery_of_preinitialized_journal_needs_no_snapshot(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch('agent_activation.write_json', side_effect=self.local_json), \
                patch('agent_activation.atomic', side_effect=lambda path, raw:
                      Path(path).write_bytes(raw)):
            host = FakeHost(directory)
            self.local_json(host.work / 'journal.json',
                            {'stage': 'preflight', 'createdNs': 1, 'guardStarted': False})
            recover(host)
            self.assertEqual(host.calls, [])
            self.assertTrue((host.work / 'recovered').exists())

    def test_completed_journal_after_rollback_recovers_barrier(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch('agent_activation.write_json', side_effect=self.local_json), \
                patch('agent_activation.atomic', side_effect=lambda path, raw:
                      Path(path).write_bytes(raw)):
            host = FakeHost(directory)
            host.original_policy_raw = b'{}'
            host.policy_path.write_bytes(b'{}')
            (host.work / 'candidate-policy').write_bytes(b'{"enabled": true}')
            (host.work / 'candidate-compose').write_bytes(b'new-compose')
            self.local_json(host.work / 'journal.json',
                            {'stage': 'completed', 'createdNs': 1, 'guardStarted': True})
            recover(host)
            self.assertEqual(host.calls, ['guard-close', 'restore', 'guard-open'])
            self.assertTrue((host.work / 'recovered').exists())

    def test_completed_journal_with_original_files_finishes_container_restore(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch('agent_activation.write_json', side_effect=self.local_json), \
                patch('agent_activation.atomic', side_effect=lambda path, raw:
                      Path(path).write_bytes(raw)):
            host = FakeHost(directory)
            host.original_policy_raw = b'{}'
            host.policy_path.write_bytes(b'{}')
            (host.work / 'candidate-policy').write_bytes(b'{"enabled": true}')
            (host.work / 'candidate-compose').write_bytes(b'new-compose')
            self.local_json(host.work / 'journal.json',
                            {'stage': 'completed', 'createdNs': 1, 'guardStarted': True})
            recover(host)
            self.assertEqual(host.calls, ['guard-close', 'restore', 'guard-open'])
            self.assertTrue((host.work / 'recovered').exists())

    def test_completed_journal_with_candidate_reopens_guard(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch('agent_activation.write_json', side_effect=self.local_json), \
                patch('agent_activation.atomic', side_effect=lambda path, raw:
                      Path(path).write_bytes(raw)):
            host = FakeHost(directory)
            host.original_policy_raw = b'{}'
            host.policy_path.write_bytes(b'{"enabled": true}')
            host.compose.write_bytes(b'new-compose')
            (host.work / 'candidate-policy').write_bytes(b'{"enabled": true}')
            (host.work / 'candidate-compose').write_bytes(b'new-compose')
            self.local_json(host.work / 'journal.json',
                            {'stage': 'completed', 'createdNs': 1, 'guardStarted': True})
            recover(host)
            self.assertEqual(host.calls, ['guard-close', 'restore', 'guard-open'])

    def test_completed_journal_with_partial_rollback_finishes_restore(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch('agent_activation.write_json', side_effect=self.local_json), \
                patch('agent_activation.atomic', side_effect=lambda path, raw:
                      Path(path).write_bytes(raw)):
            host = FakeHost(directory)
            host.original_policy_raw = b'{}'
            host.policy_path.write_bytes(b'{}')
            host.compose.write_bytes(b'new-compose')
            (host.work / 'candidate-policy').write_bytes(b'{"enabled": true}')
            (host.work / 'candidate-compose').write_bytes(b'new-compose')
            self.local_json(host.work / 'journal.json',
                            {'stage': 'completed', 'createdNs': 1, 'guardStarted': True})
            recover(host)
            self.assertEqual(host.calls, ['guard-close', 'restore', 'guard-open'])
            self.assertEqual(host.compose.read_bytes(), b'old-compose')
            self.assertTrue((host.work / 'recovered').exists())

    def test_completed_activation_cannot_be_recovered_after_barrier_resolution(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            work = root / 'agent'
            barrier = root / 'image-release'
            work.mkdir()
            barrier.mkdir()
            self.local_json(work / 'journal.json', {'stage': 'completed'})
            (barrier / 'recovered').write_bytes(b'true')
            with self.assertRaisesRegex(ValueError, 'AGENT_COMPLETION_ALREADY_RESOLVED'):
                require_pending_recovery(work, barrier)
            (barrier / 'recovered').unlink()
            require_pending_recovery(work, barrier)


if __name__ == '__main__':
    unittest.main()
