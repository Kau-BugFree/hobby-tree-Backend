"""Failure boundaries for an explicitly approved item install; no deployment entry point."""
import json
import hashlib
from contextlib import closing
import os
from pathlib import Path
import subprocess
import sqlite3
import uuid


class PreservationError(ValueError):
    """Image/config recovery cannot reconcile a data discrepancy."""


class BackupCleanupError(RuntimeError):
    """A backup process might still run. Do not resume writers or permit another attempt."""


class ConfigurationDriftError(RuntimeError):
    """Another actor changed config. Never restore saved files over that change."""


def sqlite_fingerprint(db):
    """Lossless typed logical state, including hidden rowids and application metadata."""
    def typed(value):
        if value is None: return ['null']
        if isinstance(value, bytes): return ['blob', value.hex()]
        if isinstance(value, str): return ['text', value]
        if isinstance(value, int): return ['integer', str(value)]
        if isinstance(value, float): return ['real', value.hex()]
        raise PreservationError('STATE_UNSUPPORTED_VALUE')
    def encode(value):
        return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()
    def quote(name): return '"' + name.replace('"', '""') + '"'
    schema = list(db.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name'))
    metadata = {name: db.execute('PRAGMA ' + name).fetchone()[0]
                for name in ('user_version', 'application_id', 'encoding', 'auto_vacuum', 'page_size')}
    tables = {row[1]: row for row in db.execute('PRAGMA table_list') if row[0] == 'main'}
    digest = hashlib.sha256(encode({'schema': schema, 'metadata': metadata}))
    for kind, name, _, _ in schema:
        if kind != 'table': continue
        info = tables.get(name)
        if info is None or info[2] not in ('table', 'shadow'):
            raise PreservationError('STATE_UNSUPPORTED_TABLE_METADATA')
        columns = {row[1].lower() for row in db.execute('PRAGMA table_xinfo(' + quote(name) + ')')}
        prefix = ''
        if not info[4]:  # WITHOUT ROWID tables have their explicit primary key in '*'.
            alias = next((x for x in ('rowid', '_rowid_', 'oid') if x not in columns), None)
            if alias is None: raise PreservationError('STATE_HIDDEN_ROWID_UNREADABLE')
            prefix = quote(alias) + ','
        rows = [encode([typed(value) for value in row])
                for row in db.execute('SELECT ' + prefix + '* FROM ' + quote(name))]
        digest.update(encode(name))
        for row in sorted(rows):
            digest.update(len(row).to_bytes(8, 'big'))
            digest.update(row)
    return digest.hexdigest()


def sqlite_state_summary(path, backup_path=None):
    """SQLite check errors are unverified preservation, never a resolved rollback."""
    path = Path(path)
    if path.is_symlink():
        raise PreservationError('STATE_SYMLINK')
    if not path.exists():
        return {'exists': False}
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('BEGIN')  # Integrity, fingerprint and backup see one read snapshot.
            if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise PreservationError('STATE_INTEGRITY')
            summary = {'exists': True, 'sha256': sqlite_fingerprint(db)}
            if backup_path is not None:
                # Exclusive creation; retain even an incomplete backup as failure evidence.
                fd = os.open(backup_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                os.close(fd)
                with closing(sqlite3.connect(backup_path)) as target:
                    db.backup(target)
                    if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                        raise PreservationError('STATE_BACKUP_INVALID')
                    if sqlite_fingerprint(target) != summary['sha256']:
                        raise PreservationError('STATE_BACKUP_MISMATCH')
            return summary
    except sqlite3.Error:
        raise PreservationError('STATE_PRESERVATION_UNVERIFIED') from None


def transact(host):
    worker_touched = config_touched = False
    try:
        host.check()
        host.mark('worker_stopping')
        worker_touched = True
        host.stop_worker()
        host.backup()
        host.before_switch()
        host.mark('switching')
        config_touched = True
        host.switch()
        host.verify()
        host.mark('completed')
        return 'completed'
    except BaseException as error:
        if isinstance(error, (BackupCleanupError, ConfigurationDriftError)):
            host.mark('recovery_required', error)
            raise
        try:
            if config_touched:
                host.restore()  # Current data only; never restore an older database here.
            elif worker_touched:
                host.restart_worker()
            if worker_touched:
                # Even an ordinary startup/probe error may hide a candidate data change.
                # Image recovery alone can never establish data preservation.
                host.verify_preservation(required=True)
        except BaseException:
            host.mark('recovery_required', error)
            raise RuntimeError('RECOVERY_REQUIRED') from None
        stage = ('recovery_required' if isinstance(error, PreservationError)
                 else 'rolled_back' if worker_touched else 'rejected')
        host.mark(stage, error)
        raise


def write_new_json(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf8') as stream:
        json.dump(value, stream, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())


class AttemptEvidence:
    """Caller holds the deployment lock. Only a successful mkdir owns this attempt."""
    def __init__(self, path):
        self.path = Path(path)
        self.created = False

    def create(self):
        self.path.mkdir(mode=0o700, exist_ok=False)
        self.created = True

    def failure(self, reason):
        record = {'status': 'PREFLIGHT_FAILED_NO_SERVICE_CHANGE', 'reason': reason}
        if self.created:
            try:
                path = self.path / 'preflight-failure.json'
                write_new_json(path, record)
                return path
            except FileExistsError:
                pass  # Never replace the first diagnostic, even in this same invocation.
        path = self.path.parent / ('rejected-attempt-' + uuid.uuid4().hex + '.json')
        write_new_json(path, dict(record, attemptedDirectory=self.path.name))
        return path


def _docker(*args):
    result = subprocess.run(['docker', *args], capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError('BACKUP_DOCKER_COMMAND_FAILED')
    return result.stdout


def _remove_owned(name, token):
    # Lookup by exact random name; a daemon/query failure is NOT proof of absence.
    ids = _docker('ps', '-aq', '--filter', 'name=^/' + name + '$').decode().split()
    for cid in ids:
        info = json.loads(_docker('inspect', cid))[0]
        if info['Config'].get('Labels', {}).get('hobbytree.backup-owner') != token:
            raise BackupCleanupError('BACKUP_CONTAINER_OWNERSHIP_MISMATCH')
        _docker('rm', '-f', cid)
    if _docker('ps', '-aq', '--filter', 'name=^/' + name + '$').strip():
        raise BackupCleanupError('BACKUP_CONTAINER_STILL_PRESENT')


def owned_container_output(image, options, command, destination, *, timeout=180):
    """Capture one owned container, remove its process and reap Docker on EVERY exit.

    image/options/command must come from the reviewed operator package, not requests.
    Never mount the Docker socket, host data RW, or use a long-running DB container here.
    An incomplete exclusive output is retained for diagnosis and never treated as a backup.
    """
    token = uuid.uuid4().hex
    name = 'item-backup-' + token
    proc = None
    creation_pending = False
    try:
        # Resolve locally once. No mutable tag race or implicit registry pull at create/start.
        info = json.loads(_docker('image', 'inspect', image))[0]
        creation_pending = True
        _docker('create', '--name', name, '--label', 'hobbytree.backup-owner=' + token,
                '--pull', 'never', *options, info['Id'], *command)
        creation_pending = False
        fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            proc = subprocess.Popen(['docker', 'start', '-a', name], stdout=stream,
                                    stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
            proc.wait(timeout=timeout)
            if proc.returncode:
                raise RuntimeError('BACKUP_CONTAINER_FAILED')
            stream.flush()
            os.fsync(stream.fileno())
    finally:
        errors = []
        if creation_pending:
            # A timed-out create can still complete server-side after a negative lookup.
            errors.append(BackupCleanupError('BACKUP_CREATION_UNCONFIRMED'))
        try:
            # Removing the owned container kills its dump, not just the local Docker CLI.
            _remove_owned(name, token)
        except BaseException as error:
            errors.append(error)
        try:
            if proc is not None:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=5)
                else:
                    proc.wait(timeout=5)
        except BaseException as error:
            errors.append(error)
        if errors:
            raise BackupCleanupError('BACKUP_CLEANUP_UNCONFIRMED') from None


def dump_catalog(image, db_container, admin_secret_path, destination, *, timeout=180):
    """Separate short-lived pg_dump client; no dump process is left in the live DB."""
    options = ['--network', 'container:' + db_container, '--read-only', '--user', '0:0',
               '--cap-drop', 'ALL', '--cap-add', 'DAC_READ_SEARCH',
               '--security-opt', 'no-new-privileges', '--pids-limit', '32',
               '--memory', '256m', '--memory-swap', '256m', '--cpus', '0.5',
               '--mount', 'type=bind,source=' + str(admin_secret_path) + ',target=/run/backup-password,readonly',
               '--entrypoint', '/bin/sh']
    command = ['-eu', '-c', 'PGPASSWORD="$(cat /run/backup-password)"; export PGPASSWORD; '
               'exec pg_dump -h 127.0.0.1 -U postgres -d hobbytree_items -Fc']
    owned_container_output(image, options, command, destination, timeout=timeout)
