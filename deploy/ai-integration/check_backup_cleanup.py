"""Real disposable Docker backup/process checks; never AWS or an external provider."""
import json
from pathlib import Path
import signal
import subprocess
import tempfile
from unittest.mock import patch

from install_safety import owned_container_output


def docker(*args):
    return subprocess.run(['docker', *args], check=True, capture_output=True, timeout=30).stdout


def check(image, db, fixtures):
    before = docker('ps', '-aq', '--filter', 'label=hobbytree.backup-owner').split()
    db_id = json.loads(docker('inspect', db))[0]['Id']
    options = ['--network', 'container:' + db_id, '--read-only', '--cap-drop', 'ALL',
               '--cap-add', 'DAC_READ_SEARCH',
               '--security-opt', 'no-new-privileges', '--user', '0:0',
               '-v', fixtures + ':/run/secrets:ro', '--entrypoint', '/bin/sh']
    command = ['-eu', '-c', 'PGPASSWORD="$(cat /run/secrets/catalog_admin_password)"; '
               'export PGPASSWORD; exec pg_dump -h 127.0.0.1 -U postgres -d hobbytree_items -Fc']
    with tempfile.TemporaryDirectory(prefix='isolated-backup-') as directory:
        target = Path(directory) / 'catalog.dump'
        owned_container_output(image, options, command, target)
        assert target.read_bytes().startswith(b'PGDMP'), 'DUMP_FORMAT'
        # Validate the dump with the same PostgreSQL binary, using only fixture data.
        result = subprocess.run(['docker', 'exec', '-i', db, 'pg_restore', '--list'],
                                input=target.read_bytes(), capture_output=True, timeout=30)
        assert result.returncode == 0 and b'TABLE DATA item_recommender catalog_snapshots' in result.stdout
        try:
            owned_container_output(image, options, ['-c', 'exec sleep 60'],
                                   Path(directory) / 'timeout.dump', timeout=1)
        except subprocess.TimeoutExpired:
            pass
        else:
            raise AssertionError('TIMEOUT_NOT_EXERCISED')
        if hasattr(signal, 'SIGALRM'):
            def interrupted(signum, frame):
                raise TimeoutError('ISOLATED_INSTALL_INTERRUPTION')
            previous = signal.signal(signal.SIGALRM, interrupted)
            popen = subprocess.Popen
            def start_then_alarm(*args, **kwargs):
                process = popen(*args, **kwargs)
                if args[0][:3] == ['docker', 'start', '-a']:
                    signal.alarm(1)  # Do not accidentally test an interrupted create instead.
                return process
            try:
                try:
                    with patch('install_safety.subprocess.Popen', side_effect=start_then_alarm):
                        owned_container_output(image, options, ['-c', 'exec sleep 60'],
                                               Path(directory) / 'interrupted.dump', timeout=30)
                except TimeoutError:
                    pass
                else:
                    raise AssertionError('SIGNAL_NOT_EXERCISED')
            finally:
                signal.alarm(0)
                signal.signal(signal.SIGALRM, previous)
    after = docker('ps', '-aq', '--filter', 'label=hobbytree.backup-owner').split()
    assert sorted(after) == sorted(before), 'BACKUP_CONTAINER_LEAK'
    current = json.loads(docker('inspect', db))[0]
    assert current['Id'] == db_id and current['State']['Running'], 'FIXTURE_DB_INTERRUPTED'
    print('PASS: real pg_dump, timeout cleanup, signal cleanup on Linux, unchanged database container')
