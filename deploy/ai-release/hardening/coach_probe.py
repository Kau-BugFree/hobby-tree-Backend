import ctypes, hashlib, json, os, sqlite3, ssl, tempfile, zlib
from pathlib import Path
import torch
import sentence_transformers
from app.retrieval import connect

assert torch.__version__ == '2.11.0+cu128' and not torch.cuda.is_available()
assert ssl.create_default_context().get_ca_certs()
assert zlib.decompress(zlib.compress(b'check'))==b'check'
assert sqlite3.sqlite_version=='3.55.0'
assert os.getuid()==10001
assert ctypes.CDLL('libzstd.so.1').ZSTD_versionNumber() >= 10507
with tempfile.TemporaryDirectory() as tmp:
    path=Path(tmp)/'retrieval.sqlite'
    db=sqlite3.connect(path)
    db.execute("CREATE VIRTUAL TABLE search_fts USING fts5(title,body,tokenize='unicode61')")
    db.execute("INSERT INTO search_fts(rowid,title,body) VALUES (1,?,?)", ("요리", "달걀 요리"))
    db.commit()
    db.close()
    with connect(path) as r:
        assert r.execute("SELECT rowid FROM search_fts WHERE search_fts MATCH ?", ('"요리"*',)).fetchall()
        try:
            r.execute("DELETE FROM search_fts WHERE rowid=1")
        except sqlite3.OperationalError as err:
            assert err.sqlite_errorcode==sqlite3.SQLITE_READONLY
        else:
            raise RuntimeError('writable index')
        assert r.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
print('OK CPU import, FTS5, readonly, integrity, TLS and native libraries')
