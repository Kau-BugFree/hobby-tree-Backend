"""Frozen upstream fixture is restored exactly; body drift is never accepted."""
import hashlib
from pathlib import Path
import unittest

import app
from prepare_test_source import FROZEN_CRLF_SHA256, GIT_LF_SHA256, restore_fixture


class FrozenFixture(unittest.TestCase):
    def setUp(self):
        self.raw = (Path(app.__file__).parent.parent / 'data/recipe_eval_cases.jsonl').read_bytes()

    def test_canonical_source_and_original_fixture_hashes_both_match(self):
        self.assertIn(hashlib.sha256(self.raw).hexdigest(), (GIT_LF_SHA256, FROZEN_CRLF_SHA256))
        restored = restore_fixture(self.raw)
        self.assertEqual(hashlib.sha256(restored).hexdigest(), FROZEN_CRLF_SHA256)
        self.assertEqual(restored.replace(b'\r\n', b'\n'), self.raw.replace(b'\r\n', b'\n'))
        self.assertEqual(restore_fixture(restored), restored)

    def test_body_changes_or_mixed_line_endings_are_rejected(self):
        for raw in (self.raw + b' ', b'{}\n', self.raw.replace(b'\n', b'\r\n', 1) + b'\n'):
            with self.subTest(size=len(raw)), self.assertRaisesRegex(ValueError, 'UNREVIEWED_EVALUATION_FIXTURE'):
                restore_fixture(raw)
