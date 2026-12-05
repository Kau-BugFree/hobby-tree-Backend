"""Keep the image-only release and later Agent switch on the same digest."""
import json
from pathlib import Path
import unittest

from agent_activation import IMAGE
from contracts import validate_manifest


RELEASE = Path(__file__).parent / 'releases' / 'coach-main-279ea74-20261205-r2.json'


class SecureCoachReleaseTest(unittest.TestCase):
    def test_agent_switch_requires_the_released_image(self):
        manifest = validate_manifest(json.loads(RELEASE.read_bytes()))
        self.assertEqual(IMAGE, manifest['image'])
        self.assertNotEqual(IMAGE, manifest['previousImage'])
        self.assertEqual(manifest['service'], 'coach')
        self.assertEqual(manifest['sourceSha'], '279ea74ed9d54cd5d6f2548b9779b628dbc43350')


if __name__ == '__main__':
    unittest.main()
