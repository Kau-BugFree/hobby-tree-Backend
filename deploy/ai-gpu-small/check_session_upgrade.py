"""Synthetic old->new->old Store exercise on one disposable database, never a live DB."""
import argparse
import hashlib
import json
from pathlib import Path

from app.store import Store, StoreError


def schema(store):
    with store.connection() as db:
        assert db.execute('PRAGMA quick_check').fetchone()[0] == 'ok'
        rows = db.execute("SELECT type,name,tbl_name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name").fetchall()
        return hashlib.sha256(json.dumps([tuple(r) for r in rows], sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def reply(store, session, name):
    response = {'message_id': name, 'text': 'synthetic ' + name, 'diagnostics': {'trace_id': name, 'llm_calls': 0}}
    store.save_reply(session, name, name + '-fingerprint', response, 'synthetic user ' + name)
    return response


def main(root, phase):
    root = Path(root)
    assert root.is_dir() and (root / 'SYNTHETIC_ONLY').read_text() == '373'
    receipt_path = root / 'receipt.json'
    if phase == 'old-create':
        assert not receipt_path.exists() and not (root / 'coach.sqlite').exists()
        store = Store(root / 'coach.sqlite')
        session = store.session_for_origin('backend-conversation:373')
        receipt = {'sid': session['session_id'], 'schema': schema(store), 'responses': {}}
        receipt['responses']['old'] = reply(store, session, 'old')
    else:
        receipt = json.loads(receipt_path.read_text())
        store = Store(root / 'coach.sqlite')
        assert schema(store) == receipt['schema']
        session = store.get_session(receipt['sid'])
        assert store.session_for_origin('backend-conversation:373')['session_id'] == receipt['sid']
        for name, response in receipt['responses'].items():
            assert store.cached_request(receipt['sid'], name, name + '-fingerprint') == response
        if phase == 'new-write':
            session['selected_activity_id'] = 'cook-0-2'
            session['pending_confirmation'] = {'kind': 'complete', 'activity_id': 'cook-0-2', 'execution_id': None, 'message_id': 'synthetic-check'}
            receipt['responses']['new-first'] = reply(store, session, 'new-first')
            session = store.get_session(receipt['sid'])
            receipt['responses']['new-followup'] = reply(store, session, 'new-followup')
        else:
            assert phase == 'old-reopen' and len(receipt['responses']) == 3
            assert session['pending_confirmation']['message_id'] == 'synthetic-check'
            assert [r['text'] for r in session['messages']] == [text for name in ('old', 'new-first', 'new-followup')
                for text in ('synthetic user ' + name, 'synthetic ' + name)]
            store.save_session(session)
            assert store.get_session(receipt['sid'])['pending_confirmation'] == session['pending_confirmation']
            try:
                store.cached_request(receipt['sid'], 'new-first', 'different-fingerprint')
            except StoreError as error:
                assert error.status == 409
            else:
                raise AssertionError('Replay conflict was accepted')
    assert schema(store) == receipt['schema']
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, sort_keys=True), encoding='utf-8')
    print(json.dumps({'phase': phase, 'schema': receipt['schema'], 'passed': True, 'providerCalls': 0}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('phase', choices=['old-create', 'new-write', 'old-reopen'])
    args = parser.parse_args()
    main(args.directory, args.phase)
