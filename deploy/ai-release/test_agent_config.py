"""Synthetic candidate and rollback tests; no Docker, AWS, or provider requests."""
import copy
import unittest

from agent_config import HAIKU, MEMORY_BYTES, candidate, verify_pair

IMAGE = 'example.invalid/coach@sha256:' + 'a' * 64


def baseline():
    return {'services': {
        'coach': {'image': IMAGE, 'read_only': True, 'cap_drop': ['ALL'],
                  'security_opt': ['no-new-privileges:true'], 'mem_limit': MEMORY_BYTES,
                  'memswap_limit': MEMORY_BYTES,
                  'environment': {'COACH_LLM_ENABLED': 'true', 'KEEP': 'same'},
                  'volumes': [{'target': '/models', 'read_only': True},
                              {'target': '/state/index', 'read_only': True},
                              {'target': '/state', 'read_only': False}]},
        'recommender': {'image': 'preserve-peer'}},
        'secrets': {'coach_service_token': {'file': '/synthetic/token'}}}


class AgentConfig(unittest.TestCase):
    def test_exact_candidate_and_rollback_preserve_every_other_field(self):
        old = baseline()
        untouched = copy.deepcopy(old)
        new = candidate(old, image=IMAGE, model_id=HAIKU)
        self.assertEqual(old, untouched)
        self.assertEqual(new['services']['recommender'], old['services']['recommender'])
        self.assertEqual(new['secrets'], old['secrets'])
        restored = verify_pair(old, new, image=IMAGE, model_id=HAIKU)
        self.assertEqual(restored, old)
        self.assertIsNot(restored, old)

    def test_rejects_unapproved_model_image_llm_and_asset_drift(self):
        for change in ('model', 'image', 'llm', 'memory', 'asset', 'duplicate_mount', 'enabled'):
            old = baseline()
            model = HAIKU
            image = IMAGE
            if change == 'model': model = 'other-model'
            if change == 'image': image = IMAGE[:-1] + 'b'
            if change == 'llm': old['services']['coach']['environment']['COACH_LLM_ENABLED'] = 'false'
            if change == 'memory': old['services']['coach']['mem_limit'] = 6 * 1024**3
            if change == 'asset': old['services']['coach']['volumes'][1]['read_only'] = False
            if change == 'duplicate_mount': old['services']['coach']['volumes'].append(
                {'target': '/models', 'read_only': True})
            if change == 'enabled': old['services']['coach']['environment']['COACH_AGENT_ENABLED'] = 'true'
            with self.subTest(change=change), self.assertRaises(ValueError):
                candidate(old, image=image, model_id=model)

    def test_rejects_unrelated_change_and_timeout_drift(self):
        old = baseline()
        new = candidate(old, image=IMAGE, model_id=HAIKU)
        for field in ('secrets', 'services'):
            altered = copy.deepcopy(new)
            if field == 'secrets': altered['secrets']['extra'] = {'file': '/other'}
            else: altered['services']['recommender']['image'] = 'different'
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'AGENT_UNRELATED_CHANGE'):
                verify_pair(old, altered, image=IMAGE, model_id=HAIKU)
        old['services']['coach']['environment']['COACH_AGENT_TIMEOUT_SECONDS'] = '10'
        with self.assertRaisesRegex(ValueError, 'AGENT_SETTING_DRIFT'):
            candidate(old, image=IMAGE, model_id=HAIKU)


if __name__ == '__main__':
    unittest.main()
