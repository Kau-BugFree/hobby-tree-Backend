"""Use patched upstream retrieval on a real readonly bind, and writable synthetic sessions."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import shutil
from types import SimpleNamespace

import numpy as np
from app import retrieval
from app.store import Store
from test_readonly_index import SCHEMA


class Encoder:
    name = 'BGE-m3-ko'

    def load(self):
        pass

    def encode_query(self, _query):
        return np.array([1., 0.], dtype=np.float32)


class Reranker:
    name = 'KURE-Reranker-nano'

    def load(self):
        pass

    def score(self, _query, documents):
        return [1.] * len(documents)


def prepare(index):
    index.mkdir(parents=True)
    data = Path(retrieval.__file__).resolve().parents[1] / 'data'
    with sqlite3.connect(index / 'retrieval.sqlite') as db:
        db.execute('PRAGMA journal_mode=WAL')
        db.executescript(SCHEMA)
        for number, scope in enumerate(('activities', 'knowledge', 'recipes'), 1):
            version = retrieval.input_version([data / {'activities':'activities.jsonl',
                'knowledge':'coaching_knowledge.jsonl', 'recipes':'activities.jsonl'}[scope]])
            activity_id = 'synthetic-' + scope
            payload = dict(activity_id=activity_id, title='간장 드레싱 만들기', hobby_key='cooking',
                steps=['간장을 계량한다'], tools=['계량스푼'], duration={'total_minutes':10},
                difficulty=1, estimated_cost=1000, quality={'status':'structural_pass'})
            db.execute('INSERT INTO records VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                (number, activity_id, scope, 'cooking', 10, 1, 1000, '["계량스푼"]', 1,
                 'structural_pass', json.dumps(payload, ensure_ascii=False), None))
            db.execute('INSERT INTO search_fts(rowid,title,body) VALUES (?,?,?)', (number, '간장 드레싱', '간장 계량 드레싱'))
            db.execute('INSERT INTO metadata VALUES (?,?)', ('index:'+scope, json.dumps({'version':version})))
            np.save(index / (scope+'.vectors.npy'), np.array([[1., 0.]], dtype=np.float32))
            (index / (scope+'.ids.json')).write_text(json.dumps([activity_id]))
            (index / (scope+'.dense.json')).write_text(json.dumps(dict(version=version, model=Encoder.name, dense_count=1)))
    # sqlite3's context manager commits but does not close; no live WAL writer may remain.
    db.close()
    stale = index.with_name('stale-index')
    shutil.copytree(index, stale)
    writer = sqlite3.connect(stale / 'retrieval.sqlite')
    try:
        writer.execute("UPDATE metadata SET value=? WHERE key='index:activities'", (json.dumps({'version':'stale'}),))
        writer.commit()
    finally:
        writer.close()


def inventory(index):
    return {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in index.iterdir() if p.is_file()}


def settings_for(index):
    return SimpleNamespace(data_dir=Path(retrieval.__file__).resolve().parents[1] / 'data', index_dir=index,
        embedding_enabled=True, reranker_enabled=True, device='cpu', dense_min_similarity=0.4,
        rerank_min_score=None, rerank_candidates=20)


def check_stale(index):
    original = inventory(index)
    try:
        retrieval.Retrieval(settings_for(index), encoder=Encoder(), reranker=Reranker())
    except ValueError as error:
        assert str(error) == 'READONLY_INDEX_REBUILD_FORBIDDEN'
    else:
        raise AssertionError('Stale catalog was accepted or rebuilt')
    assert inventory(index) == original
    print('STALE_INDEX_REJECTED_WITHOUT_REBUILD_OR_WRITES')


def check(index, state):
    original = inventory(index)
    settings = settings_for(index)
    service = retrieval.Retrieval(settings, encoder=Encoder(), reranker=Reranker())
    assert service.status()['dense_index_scopes'] == ['activities', 'knowledge', 'recipes']
    for scope in ('activities', 'knowledge', 'recipes'):
        result = service.search('간장 드레싱', scope=scope, constraints={'available_tools':['계량스푼']})
        assert result['items'] and result['diagnostics']['search_mode'] == 'hybrid_bm25_dense_rrf'
        assert result['diagnostics']['reranker'] == 'cross_encoder'
    # Upstream's tool UDFs must still be registered on readonly connections.
    with retrieval.connect(index / 'retrieval.sqlite') as db:
        assert db.execute("SELECT tools_match('[\"계량스푼\"]','[\"계량스푼\"]')").fetchone()[0] == 1
        assert db.execute("SELECT excluded_tools_match('[\"계량스푼\"]','[\"계량스푼\"]')").fetchone()[0] == 0
    store = Store(state / 'coach.sqlite')
    session = store.create_session()
    session['messages'].append({'role':'user','content':'synthetic first turn'})
    store.save_session(session)
    restarted = Store(state / 'coach.sqlite')
    again = restarted.get_session(session['session_id'])
    again['messages'].append({'role':'user','content':'synthetic second turn'})
    restarted.save_session(again)
    assert [v['content'] for v in Store(state / 'coach.sqlite').get_session(session['session_id'])['messages']] == [
        'synthetic first turn', 'synthetic second turn']
    assert inventory(index) == original
    for builder, args in [(retrieval.build_lexical_index, ([], index)), (retrieval.build_dense_index, (index, Encoder()))]:
        try:
            builder(*args)
        except ValueError as error:
            assert str(error) == 'READONLY_INDEX_REBUILD_FORBIDDEN'
        else:
            raise AssertionError('GPU index rebuild accepted')
    try:
        (index / 'write-probe').touch()
    except OSError as error:
        assert error.errno == 30, 'Run this probe with the index on a readonly bind'
    else:
        raise AssertionError('Index fixture is writable')
    assert inventory(index) == original
    print('READONLY_UPSTREAM_THREE_SCOPES_AND_WRITABLE_TWO_TURN_SESSION_PASSED_NO_GPU_OR_PROVIDERS')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--prepare', type=Path)
    parser.add_argument('--index', type=Path)
    parser.add_argument('--state', type=Path)
    parser.add_argument('--expect-stale', action='store_true')
    args = parser.parse_args()
    if args.prepare:
        prepare(args.prepare)
    elif args.expect_stale:
        check_stale(args.index)
    else:
        check(args.index, args.state)
