import json
from pathlib import Path
import subprocess
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

import install_safety as safety


class FakeHost:
    def __init__(self, stage=None, error=None, recovery_error=False):
        self.stage, self.error, self.recovery_error = stage, error, recovery_error
        self.calls = []
        self.data = {'catalog': 'latest products', 'state': 'latest quota'}
        self.baseline = dict(self.data)
    def step(self, name):
        self.calls.append(name)
        if name == self.stage: raise self.error
        if self.recovery_error and name in ('restore', 'restart_worker'): raise OSError('recovery')
    def check(self): self.step('check')
    def stop_worker(self): self.step('stop_worker')
    def backup(self): self.step('backup')
    def before_switch(self): self.step('before_switch')
    def switch(self): self.step('switch')
    def verify(self): self.step('verify')
    def restore(self): self.step('restore')
    def restart_worker(self): self.step('restart_worker')
    def verify_preservation(self, required=False):
        self.step('verify_preservation')
        if self.data != self.baseline: raise safety.PreservationError('DATA_CHANGED')
    def mark(self, stage, error=None): self.step('mark:' + stage)


class InstallRecovery(unittest.TestCase):
    def test_commit_only_after_verification(self):
        host = FakeHost()
        self.assertEqual(safety.transact(host), 'completed')
        self.assertEqual(host.calls, ['check', 'mark:worker_stopping', 'stop_worker', 'backup',
                                     'before_switch', 'mark:switching', 'switch', 'verify', 'mark:completed'])

    def test_preservation_discrepancy_stays_unresolved_after_image_recovery(self):
        for stage, recovery in (('backup', 'restart_worker'), ('verify', 'restore')):
            host = FakeHost(stage, safety.PreservationError('PRESERVATION_MISMATCH'))
            original = dict(host.data)
            with self.subTest(stage=stage), self.assertRaises(safety.PreservationError): safety.transact(host)
            self.assertEqual(host.calls[-3:], [recovery, 'verify_preservation', 'mark:recovery_required'])
            self.assertEqual(host.data, original)
            self.assertNotIn('mark:rolled_back', host.calls)

    def test_uncertain_dump_cleanup_never_restarts_writers(self):
        host = FakeHost('backup', safety.BackupCleanupError())
        with self.assertRaises(safety.BackupCleanupError): safety.transact(host)
        self.assertEqual(host.calls[-1], 'mark:recovery_required')
        self.assertNotIn('restart_worker', host.calls)
        self.assertNotIn('restore', host.calls)
        self.assertNotIn('switch', host.calls)

    def test_other_errors_and_interrupts_restore_exact_touched_scope(self):
        for stage, recovery in (('check', None), ('stop_worker', 'restart_worker'),
                                ('backup', 'restart_worker'), ('before_switch', 'restart_worker'), ('switch', 'restore'),
                                ('verify', 'restore'), ('mark:completed', 'restore')):
            for error in (ValueError('fail'), KeyboardInterrupt(), TimeoutError()):
                host = FakeHost(stage, error)
                with self.subTest(stage=stage, error=type(error)), self.assertRaises(type(error)): safety.transact(host)
                if recovery:
                    self.assertEqual(host.calls[-3:], [recovery, 'verify_preservation', 'mark:rolled_back'])
                else:
                    self.assertEqual(host.calls, ['check', 'mark:rejected'])

    def test_recovery_failure_does_not_become_resolved(self):
        host = FakeHost('verify', ValueError('fail'), recovery_error=True)
        with self.assertRaisesRegex(RuntimeError, 'RECOVERY_REQUIRED'): safety.transact(host)
        self.assertEqual(host.calls[-1], 'mark:recovery_required')

    def test_ordinary_probe_failure_cannot_hide_mutated_data_after_image_recovery(self):
        host = FakeHost()
        def fail_probe():
            host.data['state'] = 'new data must not be overwritten'
            raise ValueError('API_PROBE_FAILED')
        host.verify = fail_probe
        with self.assertRaisesRegex(RuntimeError, 'RECOVERY_REQUIRED'): safety.transact(host)
        self.assertEqual(host.calls[-3:], ['restore', 'verify_preservation', 'mark:recovery_required'])
        self.assertEqual(host.data['state'], 'new data must not be overwritten')
        self.assertNotIn('mark:rolled_back', host.calls)

    def test_failed_recovery_preservation_query_cannot_be_marked_resolved(self):
        host = FakeHost('verify', ValueError('probe'))
        host.verify_preservation = Mock(side_effect=OSError('cannot query data'))
        with self.assertRaisesRegex(RuntimeError, 'RECOVERY_REQUIRED'): safety.transact(host)
        host.verify_preservation.assert_called_once_with(required=True)
        self.assertEqual(host.calls[-1], 'mark:recovery_required')

    def test_configuration_drift_before_switch_never_restores_or_restarts(self):
        host = FakeHost('before_switch', safety.ConfigurationDriftError('CONFIG_CHANGED'))
        with self.assertRaises(safety.ConfigurationDriftError): safety.transact(host)
        self.assertEqual(host.calls[-1], 'mark:recovery_required')
        self.assertNotIn('switch', host.calls)
        self.assertNotIn('restore', host.calls)
        self.assertNotIn('restart_worker', host.calls)

    def test_backup_failure_requires_complete_baselines_before_resolved_recovery(self):
        host = FakeHost('backup', OSError('backup failed'))
        host.verify_preservation = Mock(side_effect=safety.PreservationError('BASELINE_MISSING'))
        with self.assertRaisesRegex(RuntimeError, 'RECOVERY_REQUIRED'): safety.transact(host)
        host.verify_preservation.assert_called_once_with(required=True)
        self.assertEqual(host.calls[-1], 'mark:recovery_required')


class EvidenceTests(unittest.TestCase):
    def test_existing_attempt_or_repeated_diagnostic_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'attempt'
            first = safety.AttemptEvidence(root)
            first.create()
            original_path = first.failure('ORIGINAL_FAILURE')
            original = original_path.read_bytes()
            replay = safety.AttemptEvidence(root)
            with self.assertRaises(FileExistsError): replay.create()
            for attempt in (replay, first):
                new = attempt.failure('ATTEMPT_EXISTS')
                self.assertEqual(original_path.read_bytes(), original)
                self.assertEqual(new.parent, Path(tmp))
                self.assertEqual(json.loads(new.read_text())['reason'], 'ATTEMPT_EXISTS')
            self.assertEqual(len(list(Path(tmp).glob('rejected-attempt-*.json'))), 2)


class SQLiteTests(unittest.TestCase):
    def test_real_backup_preserves_state_and_refuses_existing_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, target = Path(tmp) / 'state.sqlite3', Path(tmp) / 'backup.sqlite3'
            with sqlite3.connect(source) as db:
                db.execute('CREATE TABLE quota(value TEXT)')
                db.execute("INSERT INTO quota VALUES ('latest')")
            original = source.read_bytes()
            summary = safety.sqlite_state_summary(source, target)
            self.assertEqual(summary, safety.sqlite_state_summary(target))
            backup = target.read_bytes()
            with self.assertRaises(FileExistsError): safety.sqlite_state_summary(source, target)
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(target.read_bytes(), backup)

    def test_real_corrupt_database_stays_unresolved_and_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'state.sqlite3'
            source.write_bytes(b'corrupt sqlite fixture')
            host = FakeHost()
            host.backup = lambda: safety.sqlite_state_summary(source)
            with self.assertRaises(safety.PreservationError): safety.transact(host)
            self.assertEqual(host.calls[-1], 'mark:recovery_required')
            self.assertEqual(source.read_bytes(), b'corrupt sqlite fixture')

    def test_fingerprint_database_error_is_typed_and_connection_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'state.sqlite3'
            source.touch()
            db = Mock()
            db.execute.return_value.fetchone.return_value = ('ok',)
            with patch.object(safety.sqlite3, 'connect', return_value=db), patch.object(
                    safety, 'sqlite_fingerprint', side_effect=sqlite3.DatabaseError('corruption')):
                with self.assertRaises(safety.PreservationError): safety.sqlite_state_summary(source)
            db.close.assert_called_once()

    def test_fingerprint_covers_nul_suffix_hidden_rowid_and_user_version(self):
        from contextlib import closing
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'state.sqlite3'
            with closing(sqlite3.connect(source)) as db:
                db.execute('CREATE TABLE quota(value TEXT)')
                db.execute('INSERT INTO quota VALUES (?)', ('before\x00one',)); db.commit()
                before = safety.sqlite_state_summary(source)
                db.execute('UPDATE quota SET value=?', ('before\x00two',)); db.commit()
                text_changed = safety.sqlite_state_summary(source)
                db.execute('UPDATE quota SET rowid=99'); db.commit()
                rowid_changed = safety.sqlite_state_summary(source)
                db.execute('PRAGMA user_version=7'); db.commit()
                metadata_changed = safety.sqlite_state_summary(source)
            self.assertEqual(len({x['sha256'] for x in (before, text_changed, rowid_changed, metadata_changed)}), 4)


class DumpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.destination = Path(self.tmp.name) / 'dump.partial'
        self.docker = Mock(return_value=b'')
        self.docker.side_effect = lambda *args: b'[{"Id":"sha256:fixed"}]' if args[:2] == ('image', 'inspect') else b''
        self.process = Mock(returncode=0)
        self.process.poll.return_value = 0

    def execute(self):
        return safety.owned_container_output('fixture', ['--network', 'none'], ['fixture'], self.destination)

    def test_success_cleanup_confirmed_and_image_resolved_without_pull(self):
        with patch.object(safety, '_docker', self.docker), patch.object(safety.subprocess, 'Popen', return_value=self.process):
            self.execute()
        creation = next(call.args for call in self.docker.call_args_list if call.args[0] == 'create')
        self.assertIn('sha256:fixed', creation)
        self.assertEqual(creation[creation.index('--pull') + 1], 'never')
        self.process.wait.assert_called()
        self.assertEqual(self.docker.call_args_list[-1].args[:3], ('ps', '-aq', '--filter'))

    def test_all_exception_types_reap_local_process_and_remove_remote_before_return(self):
        for error in (subprocess.TimeoutExpired('docker', 1), TimeoutError(), KeyboardInterrupt(), OSError()):
            destination = Path(self.tmp.name) / type(error).__name__
            proc = Mock(returncode=None)
            proc.wait.side_effect = [error, 0]
            proc.poll.return_value = None
            with patch.object(safety, '_docker', self.docker), patch.object(safety, '_remove_owned') as remove:
                with patch.object(safety.subprocess, 'Popen', return_value=proc):
                    with self.subTest(error=type(error)), self.assertRaises(type(error)):
                        safety.owned_container_output('fixture', [], [], destination)
                remove.assert_called_once()
                proc.terminate.assert_called_once()
                self.assertEqual(proc.wait.call_count, 2)

    def test_local_process_escalates_to_kill_and_reaps(self):
        self.process.poll.return_value = None
        self.process.wait.side_effect = [KeyboardInterrupt(), subprocess.TimeoutExpired('docker', 5), 0]
        with patch.object(safety, '_docker', self.docker), patch.object(safety.subprocess, 'Popen', return_value=self.process):
            with self.assertRaises(KeyboardInterrupt): self.execute()
        self.process.kill.assert_called_once()
        self.assertEqual(self.process.wait.call_count, 3)

    def test_remote_uncertainty_blocks_recovery_even_if_local_process_exits(self):
        with patch.object(safety, '_docker', self.docker), patch.object(safety, '_remove_owned', side_effect=RuntimeError()):
            with patch.object(safety.subprocess, 'Popen', return_value=self.process):
                with self.assertRaises(safety.BackupCleanupError): self.execute()

    def test_create_timeout_is_uncertain_even_after_negative_lookup(self):
        def command(*args):
            if args[0] == 'create': raise subprocess.TimeoutExpired('docker', 30)
            return b'[{"Id":"sha256:fixed"}]' if args[:2] == ('image', 'inspect') else b''
        with patch.object(safety, '_docker', side_effect=command):
            with self.assertRaises(safety.BackupCleanupError): self.execute()

    def test_existing_backup_not_overwritten_and_created_container_cleaned(self):
        self.destination.write_bytes(b'original')
        with patch.object(safety, '_docker', self.docker), patch.object(safety, '_remove_owned') as remove:
            with self.assertRaises(FileExistsError): self.execute()
            remove.assert_called_once()
        self.assertEqual(self.destination.read_bytes(), b'original')

    def test_container_ownership_mismatch_never_deletes_it(self):
        with patch.object(safety, '_docker', side_effect=[b'foreign', b'[{"Config":{"Labels":{}}}]']) as docker:
            with self.assertRaises(safety.BackupCleanupError): safety._remove_owned('item-backup-random', 'token')
        self.assertFalse(any(call.args[0] == 'rm' for call in docker.call_args_list))

    def test_owned_container_is_deleted_by_id_and_absence_rechecked(self):
        with patch.object(safety, '_docker', side_effect=[b'owned', b'[{"Config":{"Labels":{"hobbytree.backup-owner":"token"}}}]', b'', b'']) as docker:
            safety._remove_owned('item-backup-random', 'token')
        self.assertEqual(docker.call_args_list[2].args, ('rm', '-f', 'owned'))

    def test_catalog_client_uses_read_only_secret_and_existing_db_network(self):
        with patch.object(safety, 'owned_container_output') as capture:
            safety.dump_catalog('sha256:db', 'fixed-db-id', '/private/password', self.destination)
        image, options, command, destination = capture.call_args.args
        self.assertEqual(image, 'sha256:db')
        self.assertEqual(options[options.index('--network') + 1], 'container:fixed-db-id')
        self.assertIn('type=bind,source=/private/password,target=/run/backup-password,readonly', options)
        self.assertEqual(options[options.index('--cap-add') + 1], 'DAC_READ_SEARCH')
        self.assertIn('--read-only', options)
        self.assertNotIn('docker exec', command[-1])
        self.assertEqual(destination, self.destination)


if __name__ == '__main__': unittest.main()
