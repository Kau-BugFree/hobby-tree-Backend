"""Offline package checks; no host, Docker, AWS, or paid calls."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'cutover'))
sys.path.insert(0, str(ROOT))
from package import FILES, PLAN_FIELDS, prepare, validate_plan, verify_package  # noqa: E402


class CutoverPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.artifact = json.loads((ROOT / 'fixtures' /
                                   'data-contract-9906-evidence.json').read_text(encoding='utf8'))
        cls.transition = json.loads((ROOT / 'data-contract-transition-review.json').read_text(encoding='utf8'))
        cls.review = json.loads((ROOT / 'ecr-security-review.json').read_text(encoding='utf8'))

    def plan(self):
        return {
            'status': 'PREPARED_NOT_INSTALLED',
            'work': '/var/lib/hobbytree-ai-release/item446-offline-test',
            'instance': 'i-0a85aa3be9f46205b',
            'project': 'hobbytree-items',
            'compose': '/opt/hobbytree-ai/items-reviewed-e5afb61/compose.json',
            'composeSha256': 'a' * 64,
            'policy': '/etc/hobbytree/ai-release.json',
            'policySha256': 'b' * 64,
            'previousImage': self.transition['previousImage'],
            'candidateImage': self.transition['candidateImage'].split('@')[0] + '@' +
            self.review['roleReviews']['api']['manifestDigest'],
            'candidateSource': self.transition['candidateSource'],
            'reviewExpiresExclusive': self.review['roleReviews']['api']['expiresAt'],
            'composeContractBefore': 'c' * 64,
            'composeContractCandidate': 'd' * 64,
            'workerRuntimeBefore': 'e' * 64,
            'workerRuntimeCandidate': 'f' * 64,
        }

    def test_package_is_exact_and_exclusive(self):
        plan = self.plan()
        self.assertEqual(set(plan), PLAN_FIELDS)
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / 'package'
            receipt = prepare(plan, self.artifact, target)
            self.assertEqual(receipt['status'], 'PACKAGE_PREPARED_NOT_INSTALLED')
            self.assertEqual(set(receipt['files']), set(FILES) |
                             {'install-scope.json', 'compatibility.json'})
            self.assertEqual(set(path.name for path in target.iterdir()),
                             set(receipt['files']) | {'receipt.json'})
            self.assertFalse(receipt['operationalChangesPerformed'])
            self.assertEqual(receipt['paidCalls'], 0)
            self.assertEqual(verify_package(target), plan)
            environment = dict(os.environ, PYTHONPATH=str(target))
            subprocess.run([sys.executable, '-c',
                            'import package; package.verify_package(package.HERE)'],
                           cwd=target, env=environment, check=True, capture_output=True)
            (target / 'install.py').write_text('tampered', encoding='utf8')
            with self.assertRaisesRegex(ValueError, 'CUTOVER_PACKAGE_DRIFT'):
                verify_package(target)
            with self.assertRaises(FileExistsError):
                prepare(plan, self.artifact, target)

    def test_rejects_unreviewed_scope_and_image(self):
        for key, value in (
            ('candidateImage', self.transition['candidateImage']),
            ('previousImage', self.transition['candidateImage']),
            ('reviewExpiresExclusive', '2099-01-01T00:00:00Z'),
            ('compose', '/tmp/compose.json'),
            ('workerRuntimeCandidate', 'e' * 64),
        ):
            changed = self.plan()
            changed[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_plan(changed, self.artifact)
        changed = self.plan()
        changed['unexpected'] = True
        with self.assertRaises(ValueError):
            validate_plan(changed, self.artifact)

    def test_rejects_modified_artifact(self):
        changed = copy.deepcopy(self.artifact)
        changed['deploymentApproved'] = True
        with self.assertRaises(ValueError):
            validate_plan(self.plan(), changed)


if __name__ == '__main__':
    unittest.main()
