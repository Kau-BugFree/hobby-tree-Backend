"""Check the canonical-source adapter, unchanged sessions and tamper rejection offline."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

from prepare_trial_index import main
from verify_source import verify


def hashes(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_file()}


def check(source):
    verify(source)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / 'adapted'
        shutil.copytree(source, root)
        before = hashes(root)
        main(root)
        after = hashes(root)
        changed = {name for name in before if before[name] != after[name]}
        assert changed == {'app/retrieval.py', 'app/recipe_dense.py', 'data/coaching_knowledge.jsonl', 'app/main.py'}
        assert set(after) - set(before) == {'gpu-index-adaptation.json'}
        assert after['app/store.py'] == before['app/store.py']
        assert (root / 'app/recipe_dense.py').read_text().count('FROM records NOT INDEXED WHERE') == 2
        receipt = json.loads((root / 'gpu-index-adaptation.json').read_text())
        assert receipt['before'] == {name: before[name] for name in changed}
        try:
            main(root)
        except ValueError:
            pass
        else:
            raise AssertionError('Already adapted source accepted')
        assert hashes(root) == after
        for name in changed:
            candidate = Path(tmp) / ('changed-' + Path(name).name)
            shutil.copytree(source, candidate)
            with (candidate / name).open('ab') as stream:
                stream.write(b'\n# synthetic drift\n')
            original = hashes(candidate)
            try:
                main(candidate)
            except ValueError:
                pass
            else:
                raise AssertionError('Unverified source accepted')
            assert hashes(candidate) == original
    print('READONLY_ADAPTER_PINNED_SOURCE_TAMPER_REJECTION_AND_SESSION_BYTES_PRESERVED')


if __name__ == '__main__':
    check(Path(sys.argv[1]))
