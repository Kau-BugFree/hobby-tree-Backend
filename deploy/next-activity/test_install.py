"""Check deployment inputs with Docker Compose rendering only."""
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from check_install import validate

HERE = Path(__file__).resolve().parent
DIGEST = "sha256:" + "a" * 64
REPOSITORY = "registry.example/next-activity"
IMAGE = f"{REPOSITORY}@{DIGEST}"


class InstallTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.token = Path(temp.name) / "token"
        self.token.touch()

    def render(self, ip="127.0.0.1", image=IMAGE):
        env = dict(os.environ, NEXT_ACTIVITY_BIND_IP=ip, NEXT_ACTIVITY_IMAGE=image,
                   NEXT_ACTIVITY_TOKEN_FILE=str(self.token))
        return json.loads(subprocess.check_output(
            ["docker", "compose", "-f", str(HERE / "compose.yml"), "config", "--format", "json"], env=env))

    def test_private_install(self):
        for ip in ("127.0.0.1", "10.0.0.25"):
            with self.subTest(ip=ip):
                self.assertEqual(IMAGE, validate(self.render(ip), REPOSITORY, DIGEST))

    def test_unsafe_binding_or_unapproved_image(self):
        for config in (self.render("0.0.0.0"), self.render("8.8.8.8"),
                       self.render(image=f"{REPOSITORY}:latest"),
                       self.render(image="other.example/image@" + DIGEST)):
            with self.assertRaises(ValueError):
                validate(config, REPOSITORY, DIGEST)

    def test_missing_secret_file(self):
        config = self.render()
        self.token.unlink()
        with self.assertRaises(ValueError):
            validate(config, REPOSITORY, DIGEST)


if __name__ == "__main__":
    unittest.main()
