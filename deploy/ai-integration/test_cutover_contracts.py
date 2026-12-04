import copy
from datetime import datetime
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'ai-release'))
from contracts import runtime_contract
from cutover_contracts import candidate_collection, candidate_worker_runtime, require_cutover_window


OLD = 'example.test/ai-items@sha256:' + 'a' * 64
NEW = 'example.test/ai-items@sha256:' + 'b' * 64


class CutoverContractTests(unittest.TestCase):
    def test_collection_window_reserves_install_and_recovery(self):
        for hour, minute, allowed in ((1, 29, True), (1, 30, False),
                                      (1, 59, False), (2, 0, False),
                                      (4, 59, False), (5, 0, True)):
            now = datetime(2026, 12, 5, hour, minute)
            with self.subTest(hour=hour, minute=minute):
                if allowed:
                    self.assertIsNone(require_cutover_window(now))
                else:
                    with self.assertRaisesRegex(ValueError,
                                                'COLLECTION_OR_APPROACHING_WINDOW'):
                        require_cutover_window(now)

    def setUp(self):
        self.config = {'services': {
            'item-api': {'image': OLD, 'environment': {'MODE': 'api'}},
            'item-worker': {'image': OLD, 'environment': {
                'ADPICK_RATE_LIMIT_PER_MINUTE': '6', 'MODE': 'worker'}},
            'catalog-db': {'image': 'example.test/db@sha256:' + 'c' * 64},
            'item-sync': {'image': OLD, 'environment': {'MODE': 'sync'}},
        }}

    def test_only_two_images_and_one_rate_change(self):
        before = copy.deepcopy(self.config)
        with patch('cutover_contracts.verify') as validator:
            candidate = candidate_collection(self.config, OLD, NEW, '/provider/state')
        self.assertEqual(self.config, before)
        self.assertEqual(candidate['services']['catalog-db'], before['services']['catalog-db'])
        self.assertEqual(candidate['services']['item-sync'], before['services']['item-sync'])
        self.assertEqual(candidate['services']['item-api']['image'], NEW)
        self.assertEqual(candidate['services']['item-worker']['image'], NEW)
        self.assertEqual(candidate['services']['item-worker']['environment'], {
            'ADPICK_RATE_LIMIT_PER_MINUTE': '10', 'MODE': 'worker'})
        self.assertEqual(validator.call_count, 2)
        for call in validator.call_args_list:
            self.assertEqual(call.kwargs, {'collection': True,
                                           'provider_state_dir': '/provider/state'})

    def test_previous_image_and_rate_drift_rejected(self):
        for role in ('item-api', 'item-worker'):
            altered = copy.deepcopy(self.config)
            altered['services'][role]['image'] = NEW
            with self.subTest(role=role), self.assertRaisesRegex(
                    ValueError, 'ITEM_PREVIOUS_IMAGE_DRIFT'):
                candidate_collection(altered, OLD, NEW, '/provider/state')
        altered = copy.deepcopy(self.config)
        altered['services']['item-worker']['environment']['ADPICK_RATE_LIMIT_PER_MINUTE'] = '10'
        with self.assertRaisesRegex(ValueError, 'WORKER_PREVIOUS_RATE_DRIFT'):
            candidate_collection(altered, OLD, NEW, '/provider/state')

    def test_full_validator_rejects_unreviewed_peer_change(self):
        altered = copy.deepcopy(self.config)
        altered['services']['item-sync']['image'] = NEW
        def reject_if_peer_changed(config, **kwargs):
            if config['services']['item-sync']['image'] != OLD:
                raise ValueError('PEER_DRIFT')
        with patch('cutover_contracts.verify', side_effect=reject_if_peer_changed):
            with self.assertRaisesRegex(ValueError, 'PEER_DRIFT'):
                candidate_collection(altered, OLD, NEW, '/provider/state')

    def test_worker_runtime_hash_changes_only_for_reviewed_rate(self):
        current = {'Config': {'Env': ['ADPICK_RATE_LIMIT_PER_MINUTE=6', 'MODE=worker']},
                   'Mounts': [], 'HostConfig': {}, 'NetworkSettings': {'Networks': {}}}
        before = copy.deepcopy(current)
        candidate_hash = candidate_worker_runtime(current)
        self.assertEqual(current, before)
        self.assertNotEqual(candidate_hash, runtime_contract(current))
        changed = copy.deepcopy(current)
        changed['Config']['Env'][0] = 'ADPICK_RATE_LIMIT_PER_MINUTE=10'
        self.assertEqual(candidate_hash, runtime_contract(changed))
        for env in (['MODE=worker'], ['ADPICK_RATE_LIMIT_PER_MINUTE=6'] * 2):
            changed = copy.deepcopy(current)
            changed['Config']['Env'] = env
            with self.subTest(env=env), self.assertRaisesRegex(
                    ValueError, 'WORKER_PREVIOUS_RATE_DRIFT'):
                candidate_worker_runtime(changed)


if __name__ == '__main__':
    unittest.main()
