"""Real local Compose success/failure with prepared images; ECR/firewall remain mocked."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import uuid
from unittest.mock import patch

from integration import IsolatedHost
from runner import command, execute, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--images', required=True)
    args = parser.parse_args()
    info = json.loads(Path(args.images).read_text())
    rows = info['images']
    tags = {r['variant']: r['tag'] for r in rows}
    for row in rows:
        actual = json.loads(command(['docker', 'image', 'inspect', row['tag']]))[0]
        assert actual['Id'] == row['imageId']
        assert actual['Config']['Labels']['org.opencontainers.image.revision'] == info['sourceSha']
    project = 'ht-ai-rehearsal-local-' + uuid.uuid4().hex[:10]
    with tempfile.TemporaryDirectory(prefix='ht-ai-rehearsal-') as directory:
        root = Path(directory)
        compose = root / 'compose.json'
        write_json(compose, {'services': {'coach': dict(image=tags['old'], network_mode='none',
            read_only=True, cap_drop=['ALL'], security_opt=['no-new-privileges:true'],
            mem_limit='128m', pids_limit=32, stop_grace_period='1s',
            volumes=['models:/models:ro', 'index:/state/index:ro', 'sessions:/state'])},
            'volumes': {'models': {}, 'index': {}, 'sessions': {}}})
        base = ['docker', 'compose', '-p', project, '-f', str(compose)]
        def inside(code):
            cid = command(base + ['ps', '-q', 'coach']).decode().strip()
            return command(['docker', 'exec', cid, 'python', '-c', code]).decode().strip()
        results = []
        try:
            command(base + ['up', '-d', '--no-build', '--pull', 'never', '--wait', '--wait-timeout', '30'])
            inside("from pathlib import Path; Path('/state/dialogue').write_text('original')")
            inside("import errno; from pathlib import Path\ntry: Path('/state/index/probe').touch()\nexcept OSError as e: assert e.errno==errno.EROFS\nelse: raise AssertionError('index writable')")
            def fast(argv, **kwargs):
                return command(['8' if item == '600' else item for item in argv], **kwargs)
            for number, (previous, target) in enumerate([('old', 'new'), ('new', 'bad')]):
                work = root / ('attempt-' + str(number))
                work.mkdir()
                host = IsolatedHost(work, compose, project, tags[previous], tags[target])
                with patch('runner.command', side_effect=fast):
                    try: execute(host, work, host.m)
                    except ValueError:
                        if target != 'bad': raise
                    else:
                        assert target != 'bad', 'Unhealthy image accepted'
                journal = json.loads((work / 'journal.json').read_bytes())
                assert journal['stage'] == ('completed' if target == 'new' else 'rolled_back')
                assert not host.guard
                assert inside("from pathlib import Path; print(Path('/state/dialogue').read_text())") == (
                    'original' if target == 'new' else 'new dialogue')
                if target == 'new':
                    inside("from pathlib import Path; Path('/state/dialogue').write_text('new dialogue')")
                results.append(journal)
            # Keep evidence outside disposable Compose workspace; never archive tokens.
            destination = Path(args.images).resolve().parent / 'local-compose-result.json'
            destination.write_text(json.dumps(dict(passed=True, realCompose=True, readonlyIndex=True,
                dialoguePreserved=True, journals=results, ecrAndFirewall='mocked', paidCalls=0), indent=2))
            print(destination.read_text())
        finally:
            subprocess.run(base + ['down', '--volumes'], capture_output=True, timeout=60, check=True)


if __name__ == '__main__':
    main()
