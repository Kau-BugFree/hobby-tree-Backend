"""Linux filesystem-only contracts. No AWS, Docker, network or real host paths."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import rehearsal_scope as scope
from contracts import REGISTRY


class TrialContracts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        for name in ('models', 'index', 'state', 'journal'):
            (self.root / name).mkdir(mode=0o700)
        (self.root / 'env').write_bytes(b'')
        self.image = REGISTRY + '/hobbytree/ai-coach@sha256:'
        self.manifest = dict(version=1, id='test', service='coach', image=self.image + 'b'*64,
                             previousImage=self.image + 'a'*64, sourceSha='c'*40,
                             dataContract='d'*64, reviewedFindings=[], reviewExpiresAt='2099-01-01T00:00:00Z')
        self.compose = {'services': {'coach': dict(image=self.manifest['previousImage'], network_mode='none',
            read_only=True, cap_drop=['ALL'], security_opt=['no-new-privileges:true'],
            mem_limit='128m', pids_limit=32, stop_grace_period='1s', volumes=[
                dict(type='bind', source=str(self.root / name), target=target, read_only=ro,
                     bind={'create_host_path': False}) for name, target, ro in
                [('models', '/models', True), ('index', '/state/index', True), ('state', '/state', False)]])}}
        self.policy = dict(enabled=True, services={'coach': dict(project='ht-ai-rehearsal-'+self.root.name,
            compose=str(self.root / 'compose.json'), envFile=str(self.root / 'env'), port=8003)},
            protectedFiles={str(self.root / 'env'): 'x'}, protectedTrees={str(self.root / 'models'): 'y'})
        # /tmp ownership is intentionally relaxed ONLY in these pure unit fixtures.
        self.patches = [patch.object(scope, 'trusted_directory', side_effect=lambda p: Path(p)),
                        patch.object(scope, 'trusted_file', side_effect=lambda p: Path(p))]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in self.patches:
            item.stop()
        self.temp.cleanup()

    def check(self, recover=False):
        (self.root / 'policy.json').write_text(json.dumps(self.policy))
        (self.root / 'compose.json').write_text(json.dumps(self.compose))
        return scope.validate_trial(self.root, self.manifest, recover)

    def test_valid_offline_trial(self):
        self.check()

    def test_reject_production_mount(self):
        self.compose['services']['coach']['volumes'][0]['source'] = '/opt/hobbytree-ai/models'
        with self.assertRaisesRegex(ValueError, 'TRIAL_PATH_ESCAPE'): self.check()

    def test_reject_path_traversal(self):
        with self.assertRaisesRegex(ValueError, 'ABSOLUTE_TRIAL_PATH'):
            scope.within(self.root, str(self.root / 'state' / '..' / 'models'))

    def test_compose_variable_substitution_is_not_a_literal_path(self):
        for segment in ('$MODEL_PATH', '${MODEL_PATH}', '$$literal'):
            with self.subTest(segment=segment):
                (self.root / segment).mkdir(mode=0o700)
                self.compose['services']['coach']['volumes'][0]['source'] = str(self.root / segment)
                with self.assertRaisesRegex(ValueError, 'TRIAL_SOURCE_INTERPOLATION'): self.check()

    def test_no_keys(self):
        (self.root / 'env').write_text('API_KEY=synthetic')
        with self.assertRaisesRegex(ValueError, 'NO_TRIAL_SECRETS'): self.check()

    def test_no_external_network(self):
        self.compose['services']['coach']['network_mode'] = 'host'
        with self.assertRaisesRegex(ValueError, 'OFFLINE_TRIAL'): self.check()

    def test_no_privileges_or_socket(self):
        for key, value in [('privileged', True), ('env_file', '/etc/secret'), ('ports', ['8003:8003'])]:
            with self.subTest(key=key):
                self.compose['services']['coach'][key] = value
                with self.assertRaisesRegex(ValueError, 'TRIAL_COMPOSE_FIELDS'): self.check()
                del self.compose['services']['coach'][key]

    def test_no_index_writes(self):
        self.compose['services']['coach']['volumes'][1]['read_only'] = False
        with self.assertRaisesRegex(ValueError, 'TRIAL_BIND'): self.check()

    def test_host_bind_still_requires_explicit_no_path_creation(self):
        for value in ({}, {'create_host_path': True}):
            with self.subTest(value=value):
                self.compose['services']['coach']['volumes'][0]['bind'] = value
                with self.assertRaisesRegex(ValueError, 'TRIAL_BIND'): self.check()

    def test_protected_path_must_be_synthetic(self):
        self.policy['protectedFiles'] = {'/etc/hobbytree/ai.properties': 'x'}
        with self.assertRaisesRegex(ValueError, 'TRIAL_PATH_ESCAPE'): self.check()

    def test_wrong_project(self):
        self.policy['services']['coach']['project'] = 'hobbytree-ai-gpu-production'
        with self.assertRaisesRegex(ValueError, 'TRIAL_PROJECT'): self.check()

    def test_wrong_service(self):
        self.manifest['service'] = 'item-api'
        with self.assertRaises(ValueError): self.check()

    def test_bad_candidate_only_for_explicit_recovery(self):
        self.compose['services']['coach']['image'] = self.manifest['image']
        with self.assertRaisesRegex(ValueError, 'TRIAL_PREVIOUS_IMAGE'): self.check()
        self.check(recover=True)

    def test_normalized_compose(self):
        self.compose['name'] = self.policy['services']['coach']['project']
        service = self.compose['services']['coach']
        service.update(command=None, entrypoint=None, mem_limit=134217728)
        del service['volumes'][2]['read_only']
        self.check()

    def test_rendered_memory_bytes_support_next_release_and_recovery(self):
        service = self.compose['services']['coach']
        service['mem_limit'] = '134217728'
        self.check()
        # The first successful replacement becomes the next release's previous image.
        service['image'] = self.manifest['image']
        self.manifest['previousImage'] = service['image']
        self.manifest['image'] = self.image + 'e'*64
        self.check()
        service['image'] = self.manifest['image']
        self.check(recover=True)

    def test_reject_other_memory_limits_and_non_integral_types(self):
        for value in (True, False, 134217728.0, None, 0, 134217727, 134217729,
                      '134217727', '134217729', '256m', '128M', '0.125g',
                      '134217728.0', ' 134217728', '134217728 ', '0134217728'):
            with self.subTest(value=value):
                self.compose['services']['coach']['mem_limit'] = value
                with self.assertRaisesRegex(ValueError, 'TRIAL_LIMITS'): self.check()

    def test_evidence_links_rejected(self):
        if os.name == 'nt': self.skipTest('Linux-only link fixture')
        (self.root / 'link').symlink_to(self.root / 'env')
        with self.assertRaisesRegex(ValueError, 'UNSAFE_EVIDENCE_ENTRY'): scope.inventory(self.root)

    def test_evidence_bytes_and_modes(self):
        before = scope.inventory(self.root)
        (self.root / 'env').write_text('changed')
        self.assertNotEqual(before, scope.inventory(self.root))

    def test_nested_link_back_to_operational_state(self):
        if os.name == 'nt': self.skipTest('Linux-only link fixture')
        (self.root / 'state' / 'link').symlink_to(self.root / 'env')
        with self.assertRaisesRegex(ValueError, 'UNSAFE_EVIDENCE_ENTRY'): self.check()

    def test_hardlink_back_to_operational_state(self):
        os.link(self.root / 'env', self.root / 'state' / 'link')
        with self.assertRaisesRegex(ValueError, 'HARDLINK_EVIDENCE_ENTRY'): self.check()

    def test_namespace_required(self):
        with self.assertRaisesRegex(ValueError, 'PRIVATE_MOUNT_NAMESPACE_REQUIRED'):
            scope.namespace_child(self.root, ['false'], os.readlink('/proc/self/ns/mnt'), -1)


class InstalledRunnerPins(unittest.TestCase):
    def test_current_reviewed_package_is_pinned_and_modified_bytes_fail(self):
        source=Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in scope.RUNNER_HASHES:(root/name).write_bytes((source/name).read_bytes())
            with patch.object(scope,'INSTALLED',root/'runner.py'),patch.object(scope,'trusted_file',side_effect=lambda p:Path(p)):
                scope.verify_installed_runner()
                for name in scope.RUNNER_HASHES:
                    original=(root/name).read_bytes()
                    (root/name).write_bytes(original+b'\n# unreviewed change\n')
                    with self.subTest(name=name),self.assertRaisesRegex(ValueError,'INSTALLED_RUNNER_DRIFT'):
                        scope.verify_installed_runner()
                    (root/name).write_bytes(original)


if __name__ == '__main__':
    unittest.main()
