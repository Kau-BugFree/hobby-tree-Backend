"""Adapt the verified AI source copy to the released Windows-built indexes."""
import ast
import hashlib
import json
from pathlib import Path


def function_body(source, name, body):
    matches = [node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef) and node.name == name]
    if len(matches) != 1 or matches[0].decorator_list:
        raise ValueError('Review the upstream readonly index adapter')
    node = matches[0]
    lines = source.splitlines(keepends=True)
    return ''.join(lines[:node.body[0].lineno - 1]) + body + ''.join(lines[node.end_lineno:])


def main(root):
    # The build has already verified every input against the pinned AI revision.
    raw = (root / 'source.json').read_bytes()
    if hashlib.sha256(raw).hexdigest() != 'a851726a159e0dd8439a27eff24363233b21f37f20c139693954e12e57399c26':
        raise ValueError('AI_SOURCE_MANIFEST')
    manifest = json.loads(raw)
    inputs = ['app/retrieval.py', 'app/recipe_dense.py', 'data/coaching_knowledge.jsonl', 'app/main.py']
    before = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in inputs}
    if any(before[name] != manifest['files'][name] for name in inputs):
        raise ValueError('AI_SOURCE_HASH')
    # Change only the traversal order, retaining upstream's per-file and config hashes.
    module = root / "app/recipe_dense.py"
    source = module.read_text(encoding="utf-8")
    original = "files = sorted(path for path in root.rglob('*') if path.is_file())"
    if source.count(original) != 1 or source.count("from pathlib import Path\n") != 1:
        raise ValueError("Review the upstream model fingerprint algorithm")
    source = source.replace("from pathlib import Path\n", "from pathlib import Path, PureWindowsPath\n")
    source = source.replace(original,
        "files = sorted((path for path in root.rglob('*') if path.is_file()),\n"
        "                   key=lambda path: PureWindowsPath(path.relative_to(root)))")

    # Scanning the rowid table satisfies ORDER BY without sorting recipe payloads in /tmp.
    # Limit both replacements to the corpus digest and the generation loader's ID list.
    for statement in (
        '''for row in db.execute("SELECT rowid,id,payload FROM records WHERE scope='recipes' ORDER BY rowid"):''',
        '''ids = [row[0] for row in db.execute("SELECT id FROM records WHERE scope='recipes' ORDER BY rowid")]''',
    ):
        if source.count(statement) != 1:
            raise ValueError("Review the upstream recipe generation queries")
        source = source.replace(statement, statement.replace("FROM records WHERE", "FROM records NOT INDEXED WHERE"))
    reader = '''sqlite3.connect(f'{(index / "retrieval.sqlite").as_uri()}?mode=ro', uri=True)'''
    if source.count(reader) != 2 or source.count('import sqlite3\n') != 1:
        raise ValueError('Review the upstream recipe SQLite readers')
    source = source.replace('import sqlite3\n', 'import sqlite3\nfrom readonly_index import connect_index\n')
    source = source.replace(reader, 'connect_index(index / "retrieval.sqlite")')
    source = function_body(source, 'build_recipe_dense',
                           "    raise ValueError('READONLY_INDEX_REBUILD_FORBIDDEN')\n")

    retrieval = root / 'app/retrieval.py'
    retrieval_source = retrieval.read_text(encoding='utf-8')
    for anchor in ('import sqlite3\n', 'sqlite3.connect(path, timeout=60)',
                   '    connection.execute("PRAGMA journal_mode=WAL")\n',
                   '        self.index_dir.mkdir(parents=True, exist_ok=True)\n'):
        if retrieval_source.count(anchor) != 1:
            raise ValueError('Review the upstream retrieval SQLite initialization')
    retrieval_source = retrieval_source.replace('import sqlite3\n',
        'import sqlite3\nfrom readonly_index import connect_index, validate_schema\n')
    retrieval_source = retrieval_source.replace('sqlite3.connect(path, timeout=60)', 'connect_index(path)')
    retrieval_source = retrieval_source.replace('    connection.execute("PRAGMA journal_mode=WAL")\n', '')
    retrieval_source = retrieval_source.replace('        self.index_dir.mkdir(parents=True, exist_ok=True)\n',
        "        if not self.index_dir.is_dir():\n            raise ValueError('READONLY_INDEX_DIRECTORY_MISSING')\n")
    retrieval_source = function_body(retrieval_source, 'initialize_database', '    validate_schema(path, connect)\n')
    for name in ('build_lexical_index', 'build_dense_index'):
        retrieval_source = function_body(retrieval_source, name,
                                         "    raise ValueError('READONLY_INDEX_REBUILD_FORBIDDEN')\n")
    ast.parse(source)
    ast.parse(retrieval_source)

    # The knowledge index versions the raw catalog bytes. Its producer used CRLF.
    knowledge = root / "data/coaching_knowledge.jsonl"
    data = knowledge.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    if hashlib.sha256(b"hobbytree-fts-v2.0" + data).hexdigest() != (
            "19a09c5517720a4baa8e0f33fb52bd2be4877457f7f7df10d0b39cc38e2483fe"):
        raise ValueError("Knowledge catalog differs from the released index")
    api_module = root / 'app/main.py'
    api_source = api_module.read_text(encoding='utf-8')
    native_router = '    api.include_router(backend_router(settings, store, coach, registry, transcriber))\n'
    if api_source.count(native_router) != 1:
        raise ValueError('Review the upstream backend router binding')
    api_source = api_source.replace(native_router,
        '    from coach_integration import include_approved_backend\n'
        '    include_approved_backend(api, settings, store, coach, registry, transcriber)\n')
    ast.parse(api_source)
    module.write_text(source, encoding="utf-8")
    retrieval.write_text(retrieval_source, encoding='utf-8')
    knowledge.write_bytes(data)
    api_module.write_text(api_source, encoding='utf-8')
    (root / 'gpu-index-adaptation.json').write_text(json.dumps(dict(sourceRevision=manifest['revision'],
        before=before, after={name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in inputs},
        readonlyIndex=True, sessionSourceUnchanged=True), sort_keys=True), encoding='utf-8')


if __name__ == "__main__":
    main(Path("/service"))
