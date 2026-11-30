import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from readonly_index import connect_index, validate_schema

SCHEMA = '''
CREATE TABLE records(rowid INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT NOT NULL UNIQUE,
scope TEXT NOT NULL,hobby TEXT NOT NULL,total_minutes REAL,difficulty REAL,budget REAL,
tools_json TEXT NOT NULL,tools_known INTEGER NOT NULL,quality TEXT NOT NULL,payload TEXT NOT NULL,dense_pos INTEGER);
CREATE INDEX records_scope ON records(scope,hobby);
CREATE INDEX records_filters ON records(scope,hobby,quality,total_minutes,difficulty,budget,tools_known);
CREATE VIRTUAL TABLE search_fts USING fts5(title,body,tokenize='unicode61');
CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
'''


def fixture(path):
    db = sqlite3.connect(path)
    try:
        db.execute('PRAGMA journal_mode=WAL')
        db.executescript(SCHEMA)
        db.execute("INSERT INTO metadata VALUES ('synthetic','preserved')")
        db.commit()
    finally:
        db.close()  # Publish a checkpointed WAL-mode file, with no sidecars.


class ReadonlyIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'retrieval.sqlite'
        fixture(self.path)
        self.original = self.path.read_bytes()

    def test_checkpointed_wal_header_reads_without_sidecars_or_byte_changes(self):
        self.assertEqual(self.original[18:20], b'\x02\x02')
        validate_schema(self.path, connect_index)
        with connect_index(self.path) as db:
            self.assertEqual(db.execute('SELECT value FROM metadata').fetchone()[0], 'preserved')
            self.assertEqual(db.execute('PRAGMA query_only').fetchone()[0], 1)
            for statement in ("UPDATE metadata SET value='wrong'", 'CREATE TABLE wrong(id)', 'PRAGMA user_version=2'):
                with self.subTest(statement=statement), self.assertRaises(sqlite3.OperationalError):
                    db.execute(statement)
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), ['retrieval.sqlite'])

    def test_connections_close_on_success_and_error(self):
        with connect_index(self.path) as db:
            db.execute('SELECT 1')
        with self.assertRaises(sqlite3.ProgrammingError):
            db.execute('SELECT 1')
        with self.assertRaisesRegex(ValueError, 'synthetic'):
            with connect_index(self.path) as failed:
                raise ValueError('synthetic')
        with self.assertRaises(sqlite3.ProgrammingError):
            failed.execute('SELECT 1')

    def test_uncheckpointed_wal_is_rejected_without_ignoring_new_rows(self):
        writer = sqlite3.connect(self.path)
        try:
            writer.execute("INSERT INTO metadata VALUES ('new','must-not-ignore')")
            writer.commit()
            with self.assertRaisesRegex(ValueError, 'SIDECAR_PRESENT'):
                connect_index(self.path)
            self.assertEqual(writer.execute('SELECT count(*) FROM metadata').fetchone()[0], 2)
        finally:
            writer.close()

    def test_even_empty_or_dangling_sidecars_are_rejected(self):
        for suffix in ('-wal', '-shm', '-journal'):
            sidecar = self.path.with_name(self.path.name + suffix)
            sidecar.write_bytes(b'')
            with self.subTest(suffix=suffix), self.assertRaisesRegex(ValueError, 'SIDECAR_PRESENT'):
                connect_index(self.path)
            sidecar.unlink()
        sidecar.symlink_to(self.path.parent / 'missing')
        with self.assertRaisesRegex(ValueError, 'SIDECAR_PRESENT'):
            connect_index(self.path)

    def test_missing_or_session_database_is_not_created_or_adapted(self):
        for path in (self.path.parent / 'missing/retrieval.sqlite', self.path.parent / 'coach.sqlite'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                connect_index(path)
            self.assertFalse(path.exists())
        session = self.path.parent / 'coach.sqlite'
        session.write_bytes(self.original)
        with self.assertRaises(ValueError):
            connect_index(session)

    def test_schema_missing_column_or_fts_is_rejected_without_repair(self):
        for statement in ('DROP INDEX records_filters', 'ALTER TABLE records ADD COLUMN unreviewed TEXT',
                          'DROP TABLE search_fts; CREATE TABLE search_fts(title,body)'):
            self.path.write_bytes(self.original)
            db = sqlite3.connect(self.path)
            db.executescript(statement)
            db.close()
            before = self.path.read_bytes()
            with self.subTest(statement=statement), self.assertRaisesRegex(ValueError, 'SCHEMA_MISMATCH'):
                validate_schema(self.path, connect_index)
            self.assertEqual(self.path.read_bytes(), before)

    def test_symlink_database_is_rejected(self):
        original = self.path.with_name('original.sqlite')
        self.path.rename(original)
        self.path.symlink_to(original)
        with self.assertRaisesRegex(ValueError, 'DATABASE_REQUIRED'):
            connect_index(self.path)

    def test_parallel_connections_do_not_mutate_index(self):
        def read(_):
            with connect_index(self.path) as db:
                return db.execute('SELECT value FROM metadata').fetchone()[0]
        with ThreadPoolExecutor(max_workers=4) as workers:
            self.assertEqual(list(workers.map(read, range(32))), ['preserved'] * 32)
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).digest(), hashlib.sha256(self.original).digest())


if __name__ == '__main__':
    unittest.main()
