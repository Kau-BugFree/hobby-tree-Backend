import copy
import json
from pathlib import Path
import tempfile
import subprocess
import unittest
from unittest.mock import patch

import data_contract as dc
import check_data_contract as checker


def evidence():
    spec = dc.review()
    result = {role: {'imageId': spec[role]['imageIds'][0], 'source': spec[role]['source'],
                     'files': copy.deepcopy(spec[role]['files'])} for role in ('previous', 'candidate')}
    result['providerStateRoundtrip'] = {'sequence': ['previous', 'candidate', 'previous'],
        'counts': [1, 2, 3], 'integrity': ['ok', 'ok', 'ok'], 'circuits': [[2, 0, 0, 7]] * 3,
        'externalCalls': 0}
    return result


class ItemDataContract(unittest.TestCase):
    def setUp(self):
        # These cases exercise the previously reviewed cb21 image contract. The
        # active 9906 source lock must keep rejecting that historical review.
        self.active_root = dc.ROOT
        self.fixture_dir = tempfile.TemporaryDirectory()
        root = Path(self.fixture_dir.name)
        for name in ('data-contract-review.json', 'source-lock.json', 'entrypoint.py',
                     'import_export.py', 'DATA-CONTRACT.md'):
            (root / name).write_bytes((self.active_root / name).read_bytes())
        (root / 'data-contract-review.json').write_bytes(
            (self.active_root / 'fixtures' / 'data-contract-review-cb21.json').read_bytes())
        spec = json.loads((root / 'data-contract-review.json').read_text(encoding='utf8'))
        lock = json.loads((root / 'source-lock.json').read_text(encoding='utf8'))
        lock['revision'] = spec['candidate']['source']
        for row in lock['files']:
            path = '/app/' + row['path']
            if path in spec['candidate']['files']:
                row['sha256'] = spec['candidate']['files'][path]
        (root / 'source-lock.json').write_text(json.dumps(lock), encoding='utf8')
        self.root_patch = patch.object(dc, 'ROOT', root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.addCleanup(self.fixture_dir.cleanup)
        self.inputs = evidence()
        self.artifact = dc.prepare(self.inputs)
        self.policy = {'enabled': False, 'services': {
            'item-api': {'dataContract': None, 'runtimeContract': 'keep-runtime', 'initialImage': 'keep-image'},
            'coach': {'dataContract': 'keep-coach'}}, 'protectedFiles': {'file': 'keep-hash'}}

    def test_active_source_cannot_reuse_historical_contract(self):
        (dc.ROOT / 'source-lock.json').write_bytes(
            (self.active_root / 'source-lock.json').read_bytes())
        with self.assertRaisesRegex(ValueError, 'DATA_SOURCE_REVISION_CHANGED'):
            dc.review()

    def test_active_source_accepts_only_reviewed_9906_ecr_evidence(self):
        artifact = json.loads((self.active_root / 'fixtures' /
                               'data-contract-9906-evidence.json').read_text(encoding='utf8'))
        with patch.object(dc, 'ROOT', self.active_root):
            self.assertEqual(dc.verify_artifact(artifact),
                             '88b08b6733768e48fabcc5843c44eea95d8a56ae5fcaa18e30bb2a89a8a31bb9')
            self.assertEqual(dc.review()['candidate']['source'],
                             '9906ade78c5740f658d2333ef3d773c3d6d2675c')
            old_policy = copy.deepcopy(self.policy)
            old_policy['services']['item-api']['dataContract'] = self.artifact['dataContract']
            with self.assertRaisesRegex(ValueError, 'EXISTING_DATA_CONTRACT_REVIEW_REQUIRED'):
                dc.candidate_policy(old_policy, artifact)

    def test_active_candidate_accepts_only_reviewed_ecr_child_image(self):
        with patch.object(dc, 'ROOT', self.active_root):
            candidate = dc.review()['candidate']
            security = json.loads((self.active_root / 'ecr-security-review.json').read_text(encoding='utf8'))
            child_id = security['roleReviews']['api']['manifestDigest']
            self.assertIn(child_id, candidate['imageIds'])
            observed = {'imageId': child_id, 'source': candidate['source'],
                        'files': copy.deepcopy(candidate['files'])}
            dc.verify_observation(observed, candidate)
            observed['imageId'] = 'sha256:' + '0' * 64
            with self.assertRaisesRegex(ValueError, 'DATA_IMAGE_MISMATCH'):
                dc.verify_observation(observed, candidate)

    def test_existing_contract_transition_is_exact_and_pure(self):
        artifact = json.loads((self.active_root / 'fixtures' /
                               'data-contract-9906-evidence.json').read_text(encoding='utf8'))
        original = copy.deepcopy(self.policy)
        original['services']['item-api']['dataContract'] = (
            'dfcf8da6cddf6cb6b38df5a9c2531a56ee403677dd52d5ed7d23305418f57ffd')
        before = copy.deepcopy(original)
        with patch.object(dc, 'ROOT', self.active_root):
            proposal = dc.candidate_policy_transition(original, artifact)
            self.assertEqual(original, before)
            self.assertEqual(proposal['services']['item-api']['dataContract'],
                             artifact['dataContract'])
            proposal['services']['item-api']['dataContract'] = before['services']['item-api']['dataContract']
            self.assertEqual(proposal, before)
            for wrong in (None, '0' * 64, artifact['dataContract']):
                original['services']['item-api']['dataContract'] = wrong
                with self.subTest(wrong=wrong), self.assertRaisesRegex(
                        ValueError, 'PREVIOUS_DATA_CONTRACT_DRIFT'):
                    dc.candidate_policy_transition(original, artifact)

    def test_transition_review_or_artifact_drift_blocks(self):
        artifact = json.loads((self.active_root / 'fixtures' /
                               'data-contract-9906-evidence.json').read_text(encoding='utf8'))
        policy = copy.deepcopy(self.policy)
        policy['services']['item-api']['dataContract'] = (
            'dfcf8da6cddf6cb6b38df5a9c2531a56ee403677dd52d5ed7d23305418f57ffd')
        for field in ('candidateDataContract', 'previousSource', 'candidateImage', 'databaseImage'):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                for name in ('data-contract-review.json', 'data-contract-transition-review.json',
                             'source-lock.json', 'entrypoint.py', 'import_export.py',
                             'DATA-CONTRACT.md'):
                    (root / name).write_bytes((self.active_root / name).read_bytes())
                transition = json.loads((root / 'data-contract-transition-review.json').read_text())
                transition[field] = 'changed'
                (root / 'data-contract-transition-review.json').write_text(json.dumps(transition))
                with patch.object(dc, 'ROOT', root), self.subTest(field=field), self.assertRaisesRegex(
                        ValueError, 'DATA_TRANSITION_REVIEW_DRIFT'):
                    dc.candidate_policy_transition(policy, artifact)
        altered = copy.deepcopy(artifact)
        altered['dataContract'] = '0' * 64
        with patch.object(dc, 'ROOT', self.active_root), self.assertRaisesRegex(
                ValueError, 'DATA_ARTIFACT_MISMATCH'):
            dc.candidate_policy_transition(policy, altered)

    def test_new_source_changes_only_reviewed_runtime_files(self):
        old = json.loads((self.active_root / 'data-contract-review.json').read_text(encoding='utf8'))
        lock = json.loads((self.active_root / 'source-lock.json').read_text(encoding='utf8'))
        self.assertEqual(lock['revision'], '9906ade78c5740f658d2333ef3d773c3d6d2675c')
        current = {'/app/' + row['path']: row['sha256'] for row in lock['files']
                   if not row['path'].startswith('tests/')}
        previous = {key: value for key, value in old['previous']['files'].items()
                    if key.startswith('/app/')}
        self.assertEqual(set(current), set(previous))
        self.assertEqual({key for key in current if current[key] != previous[key]}, {
            '/app/item_recommender/batch.py',
            '/app/item_recommender/catalog_domain.py',
            '/app/item_recommender/catalog_store.py',
            '/app/item_recommender/cli.py',
            '/app/item_recommender/config.py',
        })

    def test_null_or_invalid_contract_blocks_before_mutation(self):
        original = copy.deepcopy(self.policy)
        for value in (None, '', 'null', 'abc', '0' * 64, 123, [], {}):
            self.policy['services']['item-api']['dataContract'] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                dc.verify_policy(self.policy, self.artifact)
        self.policy['services']['item-api']['dataContract'] = None
        self.assertEqual(original, self.policy)

    def test_candidate_only_changes_one_field_never_enables_or_modifies_input(self):
        original = copy.deepcopy(self.policy)
        candidate = dc.candidate_policy(self.policy, self.artifact)
        self.assertEqual(self.policy, original)
        dc.verify_policy(candidate, self.artifact)
        candidate['services']['item-api']['dataContract'] = None
        self.assertEqual(candidate, original)

    def test_existing_other_contract_is_not_overwritten(self):
        self.policy['services']['item-api']['dataContract'] = 'f' * 64
        with self.assertRaisesRegex(ValueError, 'EXISTING_DATA_CONTRACT_REVIEW_REQUIRED'):
            dc.candidate_policy(self.policy, self.artifact)

    def test_all_runtime_file_changes_or_missing_files_block(self):
        for role in ('previous', 'candidate'):
            for path in self.inputs[role]['files']:
                altered = copy.deepcopy(self.inputs)
                altered[role]['files'][path] = '0' * 64
                with self.subTest(role=role, path=path), self.assertRaisesRegex(ValueError, 'DATA_FILES_MISMATCH'):
                    dc.prepare(altered)
            altered = copy.deepcopy(self.inputs)
            altered[role]['files'].pop(next(iter(altered[role]['files'])))
            with self.assertRaisesRegex(ValueError, 'DATA_FILES_MISMATCH'):
                dc.prepare(altered)

    def test_wrong_image_or_source_or_additional_evidence_blocks(self):
        for role in ('previous', 'candidate'):
            for field, value in (('imageId', 'sha256:' + 'a' * 64), ('source', 'b' * 40), ('extra', True)):
                altered = copy.deepcopy(self.inputs)
                altered[role][field] = value
                with self.subTest(role=role, field=field), self.assertRaises(ValueError):
                    dc.prepare(altered)

    def test_reset_quota_circuit_or_broken_integrity_blocks(self):
        mutations = {'counts': [1, 1, 1], 'circuits': [[0, 0, 0, 0]] * 3,
                     'integrity': ['ok', 'corrupt', 'ok'], 'externalCalls': 1,
                     'sequence': ['candidate'] * 3}
        for field, value in mutations.items():
            altered = copy.deepcopy(self.inputs)
            altered['providerStateRoundtrip'][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'DATA_ROUNDTRIP_REQUIRED'):
                dc.prepare(altered)

    def test_forged_hash_or_deployment_approval_blocks(self):
        for field, value in (('dataContract', 'f' * 64), ('deploymentApproved', True)):
            altered = copy.deepcopy(self.artifact)
            altered[field] = value
            with self.assertRaisesRegex(ValueError, 'DATA_ARTIFACT_MISMATCH'):
                dc.verify_artifact(altered)
        altered = copy.deepcopy(self.artifact)
        altered['contract']['databaseImage'] = 'changed'
        altered['dataContract'] = dc.fingerprint(altered['contract'])
        with self.assertRaisesRegex(ValueError, 'DATA_ARTIFACT_MISMATCH'):
            dc.verify_artifact(altered)

    def test_new_source_lock_cannot_reuse_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('data-contract-review.json', 'source-lock.json', 'entrypoint.py', 'import_export.py'):
                (root / name).write_bytes((dc.ROOT / name).read_bytes())
            lock = json.loads((root / 'source-lock.json').read_text())
            lock['revision'] = '0' * 40
            (root / 'source-lock.json').write_text(json.dumps(lock))
            with patch.object(dc, 'ROOT', root), self.assertRaisesRegex(ValueError, 'DATA_SOURCE_REVISION_CHANGED'):
                dc.review()

    def test_document_newlines_do_not_change_cross_platform_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('data-contract-review.json', 'source-lock.json', 'entrypoint.py',
                         'import_export.py', 'DATA-CONTRACT.md'):
                (root / name).write_bytes((dc.ROOT / name).read_bytes())
            text = (root / 'DATA-CONTRACT.md').read_text(encoding='utf8')
            (root / 'DATA-CONTRACT.md').write_bytes(text.replace('\n', '\r\n').encode('utf8'))
            with patch.object(dc, 'ROOT', root):
                self.assertEqual(dc.prepare(self.inputs), self.artifact)

    def test_container_timeout_removes_named_fixture_and_prohibits_pull(self):
        calls = []

        def execute(args, **kwargs):
            calls.append(args)
            if args[1] == 'run':
                raise subprocess.TimeoutExpired(args, 120)
            return subprocess.CompletedProcess(args, 0, '', '')

        with patch.object(checker.subprocess, 'run', side_effect=execute):
            with self.assertRaises(subprocess.TimeoutExpired):
                checker.run_fixture('--network', 'none', 'sha256:fixture')
        self.assertIn('--pull=never', calls[0])
        name = calls[0][calls[0].index('--name') + 1]
        self.assertTrue(name.startswith('item-contract-'))
        self.assertEqual(calls[1], ['docker', 'rm', '-f', name])

    def test_cleanup_failure_does_not_mask_original_failure(self):
        failure = subprocess.CompletedProcess(['docker'], 1, '', 'daemon unavailable')
        with patch.object(checker, 'docker', side_effect=ValueError('PRIMARY_FAILURE')):
            with patch.object(checker.subprocess, 'run', return_value=failure):
                with patch.object(checker.sys, 'stderr') as stderr:
                    with self.assertRaisesRegex(ValueError, 'PRIMARY_FAILURE'):
                        checker.run_fixture('fixture')
                    self.assertTrue(stderr.write.called)
        with patch.object(checker.subprocess, 'run', return_value=failure):
            with self.assertRaisesRegex(ValueError, 'DATA_FIXTURE_CLEANUP_FAILED'):
                checker.cleanup('container', 'item-contract-fixture')

    def test_volume_creation_timeout_is_also_cleaned_up(self):
        calls = []

        def execute(args, **kwargs):
            calls.append(args)
            if args[1:3] == ['volume', 'create']:
                raise subprocess.TimeoutExpired(args, 120)
            return subprocess.CompletedProcess(args, 0, '', '')

        with patch.object(checker, 'observe', return_value={}):
            with patch.object(checker.subprocess, 'run', side_effect=execute):
                with self.assertRaises(subprocess.TimeoutExpired):
                    checker.check('previous', 'candidate')
        self.assertEqual(calls[1], ['docker', 'volume', 'rm', calls[0][3]])


if __name__ == '__main__':
    unittest.main()
