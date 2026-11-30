"""Read only checkpointed, released index assets. Never use this for the live session DB."""
from pathlib import Path
import re
import sqlite3
import stat


class IndexConnection(sqlite3.Connection):
    def __exit__(self, *args):
        try:
            return super().__exit__(*args)
        finally:
            self.close()


def connect_index(path):
    path = Path(path).absolute()
    try:
        if path.resolve(strict=True) != path or not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError('READONLY_INDEX_DATABASE_REQUIRED')
    except OSError:
        raise ValueError('READONLY_INDEX_DATABASE_REQUIRED') from None
    if path.name != 'retrieval.sqlite':
        raise ValueError('READONLY_INDEX_DATABASE_REQUIRED')
    # immutable ignores WAL. Refuse sidecars rather than silently lose uncheckpointed rows.
    # Deployment must keep this released asset on the separately verified readonly bind.
    for suffix in ('-wal', '-shm', '-journal'):
        sidecar = path.with_name(path.name + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            raise ValueError('READONLY_INDEX_SIDECAR_PRESENT')
    connection = sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True,
                                 timeout=60, factory=IndexConnection)
    try:
        connection.execute('PRAGMA query_only=ON')
        return connection
    except BaseException:
        connection.close()
        raise


def validate_schema(path, connector):
    """Check the pinned schema without CREATE, repair, checkpoint or journal-mode changes."""
    required = {
        'records': ['rowid', 'id', 'scope', 'hobby', 'total_minutes', 'difficulty', 'budget',
                    'tools_json', 'tools_known', 'quality', 'payload', 'dense_pos'],
        'metadata': ['key', 'value'],
        'search_fts': ['title', 'body'],
    }
    with connector(path) as db:
        for table, columns in required.items():
            # table is a local constant, never request input.
            actual = [row[1] for row in db.execute('PRAGMA table_info(' + table + ')')]
            if actual != columns:
                raise ValueError('READONLY_INDEX_SCHEMA_MISMATCH')
        row = db.execute("SELECT sql FROM sqlite_master WHERE name='search_fts' AND type='table'").fetchone()
        if not row or not re.search(r'\busing\s+fts5\s*\(', row[0], re.I):
            raise ValueError('READONLY_INDEX_SCHEMA_MISMATCH')
        for index, columns in [('records_scope', ['scope', 'hobby']),
                               ('records_filters', ['scope', 'hobby', 'quality', 'total_minutes',
                                                    'difficulty', 'budget', 'tools_known'])]:
            actual = [row[2] for row in db.execute('PRAGMA index_info(' + index + ')')]
            if actual != columns:
                raise ValueError('READONLY_INDEX_SCHEMA_MISMATCH')
