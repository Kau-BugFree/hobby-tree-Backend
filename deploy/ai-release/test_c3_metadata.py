"""Reject all runtime/filesystem changes in the label-only C3 candidate."""
import copy
import unittest
import c3_metadata as c3

REVISION = 'a' * 40


def base():
    return {'Id': c3.BASE_INDEX, 'RepoDigests': [c3.REGISTRY + '@' + c3.BASE_AMD64],
            'Os': 'linux', 'Architecture': 'amd64', 'RootFS': {'Type': 'layers', 'Layers': ['sha256:' + 'b' * 64]},
            'Config': {'User': '10001:10001', 'Env': ['COACH_LLM_ENABLED=false'], 'Cmd': None,
                       'Entrypoint': ['python', '/service/gpu_launcher.py'], 'WorkingDir': '/service',
                       'Healthcheck': {'Test': ['CMD', 'python', '-c', 'health-only']},
                       'Labels': {'org.opencontainers.image.revision': c3.AI_SOURCE,
                                  'org.opencontainers.image.source': 'https://github.com/Kau-BugFree/hobby-tree-AI'}}}


def candidate(original):
    value = copy.deepcopy(original); value['Id'] = 'sha256:' + 'c' * 64
    value['Config']['Labels'].update(c3.labels(REVISION))
    return value


class MetadataTests(unittest.TestCase):
    def test_label_only_candidate_preserves_real_ai_revision_and_is_not_deployable(self):
        old = base(); new = candidate(old); result = c3.verify_candidate(old, new, REVISION)
        self.assertTrue(result['filesystemUnchanged']); self.assertIsNone(result['ecrDigest'])
        self.assertFalse(result['readyForDeployment']); self.assertFalse(result['ecrPublished'])
        self.assertEqual(result['manifestInputs']['sourceSha'], c3.AI_SOURCE)
        self.assertNotIn('image', result['manifestInputs'])

    def test_non_label_runtime_changes_are_rejected(self):
        for key, value in {'Env': ['COACH_LLM_ENABLED=true'], 'User': 'root', 'WorkingDir': '/new',
                           'Entrypoint': ['sh'], 'Cmd': ['new'], 'Healthcheck': {'Test': ['CMD', 'paid']},
                           'Volumes': {'/new': {}}}.items():
            with self.subTest(key=key):
                old = base(); new = candidate(old); new['Config'][key] = value
                with self.assertRaisesRegex(ValueError, 'NON_LABEL_RUNTIME_CHANGE'): c3.verify_candidate(old, new, REVISION)

    def test_new_layer_or_platform_is_rejected(self):
        for key, value in [('RootFS', {'Type': 'layers', 'Layers': ['new']}), ('Architecture', 'arm64'), ('Os', 'windows')]:
            old = base(); new = candidate(old); new[key] = value
            with self.assertRaisesRegex(ValueError, 'FILESYSTEM_OR_PLATFORM_CHANGED'): c3.verify_candidate(old, new, REVISION)

    def test_extra_removed_or_fake_source_labels_are_rejected(self):
        for change in ['extra', 'removed', 'revision']:
            old = base(); new = candidate(old)
            if change == 'extra': new['Config']['Labels']['arbitrary'] = 'unreviewed'
            elif change == 'removed': del new['Config']['Labels']['org.opencontainers.image.source']
            else: new['Config']['Labels']['org.opencontainers.image.revision'] = REVISION
            with self.assertRaisesRegex(ValueError, 'NON_LABEL_RUNTIME_CHANGE'): c3.verify_candidate(old, new, REVISION)

    def test_unapproved_base_or_missing_registry_provenance_is_rejected(self):
        old = base(); old['Id'] = 'sha256:' + 'f' * 64
        with self.assertRaisesRegex(ValueError, 'BASE_IDENTITY'): c3.verify_base(old)
        old = base(); old['RepoDigests'] = []
        with self.assertRaisesRegex(ValueError, 'BASE_PROVENANCE'): c3.verify_base(old)

    def test_existing_metadata_cannot_be_relabelled_as_a_new_original(self):
        old = base(); old['Config']['Labels'].update(c3.labels(REVISION))
        with self.assertRaisesRegex(ValueError, 'ALREADY_RELABELED'): c3.verify_base(old)

    def test_same_or_invalid_local_id_is_rejected(self):
        for image_id in [c3.BASE_INDEX, '', 'fake']:
            old = base(); new = candidate(old); new['Id'] = image_id
            with self.assertRaisesRegex(ValueError, 'NEW_LOCAL_ID_REQUIRED'): c3.verify_candidate(old, new, REVISION)

    def test_build_usage_metadata_may_change_but_base_bytes_may_not(self):
        old = base(); observed = copy.deepcopy(old)
        observed['Metadata'] = {'LastTagTime': 'updated by Docker build'}
        c3.verify_base_unchanged(old, observed)
        for field in ('Id', 'RootFS', 'Config'):
            changed = copy.deepcopy(observed); changed[field] = 'unexpected'
            with self.assertRaisesRegex(ValueError, 'LOCAL_BASE_CHANGED'): c3.verify_base_unchanged(old, changed)

    def test_recipe_allows_only_from_and_three_reviewed_labels(self):
        recipe = c3.dockerfile('hobbytree/coach-gpu:readonly347-local', REVISION).splitlines()
        self.assertEqual(len(recipe), 4); self.assertTrue(recipe[0].startswith('FROM '))
        self.assertTrue(all(row.startswith('LABEL ' + c3.LABEL_PREFIX) for row in recipe[1:]))

    def test_untrusted_recipe_inputs_are_rejected(self):
        for reference in ['tag\nRUN bad', 'tag latest', 'tag`bad`', '']:
            with self.assertRaisesRegex(ValueError, 'LOCAL_BASE_REFERENCE'): c3.dockerfile(reference, REVISION)
        for revision in ['main', 'a' * 39, 'a' * 40 + '\n']:
            with self.assertRaisesRegex(ValueError, 'REVIEWED_REVISION'): c3.labels(revision)


if __name__ == '__main__':
    unittest.main()
