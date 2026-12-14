"""Fail closed on changed upstream, patched output, or unreviewed build inputs."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from matching import prepare_matching_source as source


class MatchingSource(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.tools, self.upstream, self.output = root / 'tools', root / 'input', root / 'output'
        self.tools.mkdir()
        self.upstream.mkdir()
        original = b'original matching\n'
        (self.upstream / 'item_recommender').mkdir()
        (self.upstream / 'item_recommender/matching.py').write_bytes(original)
        (self.tools / 'matching_fix.py').write_bytes(b'corrected matching\n')
        (self.tools / 'regression.py').write_bytes(b'regression\n')
        (self.tools / 'upstream-lock.json').write_text(json.dumps({
            'revision': 'synthetic-revision', 'files': [{
                'path': 'item_recommender/matching.py',
                'sha256': hashlib.sha256(original).hexdigest(),
            }],
        }))
        self.addCleanup(patch.stopall)
        patch.object(source, 'HERE', self.tools).start()

    def test_prepare_and_verify_leave_upstream_unchanged(self):
        source.prepare(self.upstream, self.output)
        source.verify(self.output)
        self.assertEqual((self.upstream / 'item_recommender/matching.py').read_bytes(), b'original matching\n')
        proof = json.loads((self.output / 'backend-matching.json').read_text())
        self.assertEqual(proof['backendIssue'], 478)
        self.assertEqual(proof['upstreamRevision'], 'synthetic-revision')

    def test_wrong_upstream_writes_nothing(self):
        (self.upstream / 'item_recommender/matching.py').write_bytes(b'different revision')
        with self.assertRaisesRegex(ValueError, 'UPSTREAM_SOURCE_MISMATCH'):
            source.prepare(self.upstream, self.output)
        self.assertFalse(self.output.exists())

    def test_existing_destination_is_preserved(self):
        self.output.mkdir()
        with self.assertRaisesRegex(ValueError, 'DESTINATION_EXISTS'):
            source.prepare(self.upstream, self.output)

    def test_tampered_replacement_or_provenance_is_rejected(self):
        source.prepare(self.upstream, self.output)
        for name in ('item_recommender/matching.py', 'tests/test_backend_matching.py', 'backend-matching.json'):
            with self.subTest(name=name):
                path = self.output / name
                original = path.read_bytes()
                path.write_bytes(b'tampered')
                with self.assertRaisesRegex(ValueError, 'PREPARED_SOURCE_MISMATCH'):
                    source.verify(self.output)
                path.write_bytes(original)

    def test_unreviewed_extra_file_is_rejected(self):
        source.prepare(self.upstream, self.output)
        (self.output / 'unexpected.py').write_bytes(b'unreviewed')
        with self.assertRaisesRegex(ValueError, 'UNREVIEWED_SOURCE_FILE'):
            source.verify(self.output)
