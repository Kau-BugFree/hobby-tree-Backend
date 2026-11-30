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
import rehearsal_scope as scope
from contracts import REGISTRY


def check_rendered_scope(root):
    """Use real Compose output for sequential scope validation, without host paths."""
    root.mkdir(mode=0o700)
    for name in ('models', 'index', 'state', 'journal'):
        (root / name).mkdir(mode=0o700)
    (root / 'env').write_bytes(b'')
    image = REGISTRY + '/hobbytree/ai-coach@sha256:'
    manifest = dict(version=1, id='rendered', service='coach', image=image+'b'*64,
                    previousImage=image+'a'*64, sourceSha='c'*40, dataContract='d'*64,
                    reviewedFindings=[], reviewExpiresAt='2099-01-01T00:00:00Z')
    project = 'ht-ai-rehearsal-' + root.name
    compose = dict(name=project, services={'coach': dict(image=manifest['previousImage'],
        network_mode='none', read_only=True, cap_drop=['ALL'],
        security_opt=['no-new-privileges:true'], mem_limit='128m', pids_limit=32,
        stop_grace_period='1s', volumes=[dict(type='bind', source=str(root/name),
            target=target, read_only=ro, bind={'create_host_path': False})
            for name, target, ro in [('models','/models',True),
                ('index','/state/index',True),('state','/state',False)]])})
    path = root / 'compose.json'
    write_json(path, compose)
    write_json(root/'policy.json', dict(enabled=True, services={'coach': dict(project=project,
        compose=str(path), envFile=str(root/'env'), port=8003)},
        protectedFiles={str(root/'env'):'fixture'}, protectedTrees={str(root/'models'):'fixture'}))
    # CI runs as an unprivileged user. Relax ownership only for this generated fixture;
    # every production path, mount and privilege restriction remains in validate_trial.
    with patch.object(scope, 'trusted_directory', side_effect=lambda p: Path(p)), \
            patch.object(scope, 'trusted_file', side_effect=lambda p: Path(p)):
        for recover in (False, False, True):
            rendered = json.loads(command(['docker','compose','--env-file',str(root/'env'),
                '-p',project,'-f',str(path),'config','--format','json']))
            assert str(rendered['services']['coach']['mem_limit']) == '134217728'
            # Some older CI renderers omit the false bind option. Restate it only
            # in this generated fixture; host scope still requires explicit false.
            for mount in rendered['services']['coach']['volumes']:
                assert mount['bind'] in ({}, {'create_host_path': False}), mount['bind']
                mount['bind'] = {'create_host_path': False}
            write_json(path, rendered)
            scope.validate_trial(root, manifest, recover=recover)
            if not recover:
                rendered['services']['coach']['image'] = manifest['image']
                write_json(path, rendered)
                # First image becomes next release baseline; the second stays the
                # candidate so the third pass exercises explicit recovery validation.
                if manifest['previousImage'] == image+'a'*64:
                    manifest['previousImage'] = manifest['image']
                    manifest['image'] = image+'e'*64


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
        check_rendered_scope(root / 'rendered-scope')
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
                dialoguePreserved=True, sequentialRenderedScope=True, journals=results,
                ecrAndFirewall='mocked', paidCalls=0), indent=2))
            print(destination.read_text())
        finally:
            subprocess.run(base + ['down', '--volumes'], capture_output=True, timeout=60, check=True)


if __name__ == '__main__':
    main()
