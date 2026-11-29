"""Run ONLY in a fresh disposable Linux container with SYS_ADMIN and network none.

Creates fake production paths in the container, never mounts the host's /etc or /var.
"""
import fcntl
import json
import os
from pathlib import Path
import sys
import time

import rehearsal_scope as scope


def main():
    assert Path('/.dockerenv').exists(), 'Disposable Docker container required'
    assert not scope.POLICY.parent.exists() and not scope.JOURNAL.exists(), 'Fresh fixture required'
    scope.POLICY.parent.mkdir(mode=0o700)
    scope.POLICY.write_text('{"enabled": false, "original": true}')
    scope.POLICY.chmod(0o600)
    scope.JOURNAL.mkdir(mode=0o700)
    (scope.JOURNAL / 'release.lock').touch(mode=0o600)
    (scope.JOURNAL / 'old-failure').mkdir(mode=0o700)
    (scope.JOURNAL / 'old-failure' / 'journal.json').write_text('{"stage":"recovery_required"}')
    root = scope.SCOPES / 'probe'
    root.mkdir(parents=True, mode=0o700)
    (root / 'journal').mkdir(mode=0o700)
    (root / 'policy.json').write_text('{"enabled":true,"synthetic":true}')
    (root / 'policy.json').chmod(0o600)
    before = (scope.inventory(scope.POLICY), scope.inventory(scope.JOURNAL))
    code = '''import errno, json
from pathlib import Path
p=Path('/etc/hobbytree/ai-release.json')
assert json.loads(p.read_text())['synthetic'] is True
try: p.write_text('not allowed')
except OSError as e: assert e.errno == errno.EROFS
else: raise AssertionError('Policy mount was writable')
Path('/var/lib/hobbytree-ai-release/trial.json').write_text('{"stage":"failed-preserved"}')
'''
    assert scope.isolated_command(root, [sys.executable, '-c', code]) == 0
    assert (root / 'journal' / 'trial.json').exists()
    assert scope.isolated_command(root, [sys.executable, '-c', code + '\nraise SystemExit(7)']) == 7
    # Kill the namespace supervisor, not just a successful child. Kernel mount teardown
    # restores the parent's view without copying/deleting any original journal.
    kill = "import os, signal, time; os.kill(os.getppid(), signal.SIGKILL); time.sleep(0.2)"
    assert scope.isolated_command(root, [sys.executable, '-c', kill]) == -9
    # The orphan worker inherits the lock. Wait for release, not only supervisor death.
    # Keep the actual scope's acquisition nonblocking so concurrent real work fails closed.
    deadline = time.monotonic() + 5
    with (scope.JOURNAL / 'release.lock').open('rb') as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                assert time.monotonic() < deadline, 'Orphan worker still holds release lock'
                time.sleep(0.02)
    recover = "from pathlib import Path; p=Path('/var/lib/hobbytree-ai-release'); assert (p/'trial.json').exists(); (p/'recovery.json').write_text('recovered')"
    assert scope.isolated_command(root, [sys.executable, '-c', recover]) == 0
    assert (root / 'journal' / 'trial.json').read_text() == '{"stage":"failed-preserved"}'
    assert (root / 'journal' / 'recovery.json').read_text() == 'recovered'
    with (scope.JOURNAL / 'release.lock').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try: scope.isolated_command(root, [sys.executable, '-c', 'pass'])
        except BlockingIOError: pass
        else: raise AssertionError('Concurrent production lock ignored')
    assert before == (scope.inventory(scope.POLICY), scope.inventory(scope.JOURNAL))
    print(json.dumps({'passed': True, 'realMountNamespace': True, 'policyReadonly': True,
                      'nonzeroExitPreserved': True, 'killedSupervisorPreserved': True,
                      'recoveryEvidencePreserved': True, 'productionLockRespected': True,
                      'productionPolicyAndJournalUnchanged': True, 'paidCalls': 0}))


if __name__ == '__main__':
    main()
