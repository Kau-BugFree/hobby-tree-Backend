"""Verify a prepared AI build context; no network or runtime configuration reads."""
import hashlib
import json
from pathlib import Path
import sys

REVISION = "279ea74ed9d54cd5d6f2548b9779b628dbc43350"
MANIFEST_SHA256 = "a851726a159e0dd8439a27eff24363233b21f37f20c139693954e12e57399c26"


def verify(root):
    root = Path(root)
    raw = (root / "source.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != MANIFEST_SHA256:
        raise ValueError("AI_SOURCE_MANIFEST")
    manifest = json.loads(raw)
    if manifest["revision"] != REVISION:
        raise ValueError("AI_SOURCE_REVISION")
    expected = manifest["files"]
    actual = {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}
    if actual != set(expected) | {"source.json"}:
        raise ValueError("AI_SOURCE_FILES")
    for relative, digest in expected.items():
        path = root / relative
        if (not relative or "\\" in relative or any(p in ("", ".", "..") for p in relative.split("/"))
                or Path(relative).is_absolute() or path.is_symlink()
                or not path.resolve().is_relative_to(root.resolve())):
            raise ValueError("AI_SOURCE_PATH")
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("AI_SOURCE_HASH")
    return len(expected)


if __name__ == "__main__":
    print(json.dumps({"source_verified": True, "files": verify(sys.argv[1])}))
