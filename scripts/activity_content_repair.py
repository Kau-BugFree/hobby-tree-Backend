"""Explicit, evidence-first catalogue repair. Never mutates user records or growth.

Requires psycopg from scripts/item-export-requirements.txt. Connection uses libpq
environment (PGSERVICE/PGPASSFILE); no credentials are accepted on the command line.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path

TABLES = {'hobbies': 'hobby_id', 'hobby_stages': 'hobby_stage_id',
          'activities': 'activity_id', 'activity_steps': 'activity_step_id'}
POLICY = 'verbatim-instruction/all-execution-steps-required/v1'


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def sha(value):
    return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def save_new(path, value):
    # A prepared receipt must be durable BEFORE committing the database transaction.
    with Path(path).open('x', encoding='utf-8') as stream:
        stream.write(canonical(value) + '\n')
        stream.flush()
        os.fsync(stream.fileno())
    if os.name != 'nt':
        directory = os.open(str(Path(path).resolve().parent), os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def snapshot(conn):
    return {table: [row[0] for row in conn.execute(
        f'SELECT to_jsonb(t) FROM public.{table} t ORDER BY {key}')]
        for table, key in TABLES.items()}


def checked_catalog(data):
    require(set(data) == set(TABLES), 'catalogue tables differ')
    for table, key in TABLES.items():
        ids = [row[key] for row in data[table]]
        require(ids == sorted(set(ids)), 'duplicate or unsorted IDs')
    stages = {r['hobby_stage_id']: r for r in data['hobby_stages']}
    hobby_ids = {r['hobby_id'] for r in data['hobbies']}
    activities = {r['activity_id']: r for r in data['activities']}
    require(bool(activities), 'empty catalogue')
    for stage in stages.values():
        require(stage['hobby_id'] in hobby_ids and 0 <= stage['stage_number'] <= 5, 'invalid stage')
    counts = {key: [] for key in activities}
    for step in data['activity_steps']:
        require(step['activity_id'] in counts, 'orphan step')
        counts[step['activity_id']].append(step['step_number'])
        text = step['instruction']
        require(isinstance(text, str) and text.strip() and len(text) <= 160, 'unusable instruction')
    for key, activity in activities.items():
        require(activity['hobby_stage_id'] in stages, 'orphan activity')
        require(sorted(counts[key]) == list(range(1, len(counts[key])+1)) and bool(counts[key]),
                'empty or noncontiguous steps')


def make_plan(conn):
    with conn.transaction():
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        conn.execute("SET LOCAL statement_timeout='30s'")
        before = snapshot(conn)
        checked_catalog(before)
    return {'format': 1, 'policy': POLICY, 'before': before, 'before_sha256': sha(before)}


def verify_plan(plan):
    require(plan.get('format') == 1 and plan.get('policy') == POLICY, 'unknown policy')
    checked_catalog(plan['before'])
    require(plan.get('before_sha256') == sha(plan['before']), 'plan hash differs')


def verify_receipt(receipt):
    require(receipt.get('format') == 1 and receipt.get('policy') == POLICY, 'unknown receipt')
    require(receipt.get('operation') in ('apply', 'restore'), 'unknown operation')
    checked_catalog(receipt['before'])
    checked_catalog(receipt['after'])
    require(receipt['before_sha256'] == sha(receipt['before']) and
            receipt['after_sha256'] == sha(receipt['after']), 'receipt hash differs')
    verify_change(receipt['before'], receipt['after'], receipt['operation'])


def verify_change(before, after, operation):
    require(before['hobbies'] == after['hobbies'] and
            before['hobby_stages'] == after['hobby_stages'], 'inherited metadata changed')
    require(len(before['activities']) == len(after['activities']) and
            len(before['activity_steps']) == len(after['activity_steps']), 'row count changed')
    changed = set()
    for old, new in zip(before['activity_steps'], after['activity_steps']):
        require({k:v for k,v in old.items() if k not in ('title','is_required')} ==
                {k:v for k,v in new.items() if k not in ('title','is_required')}, 'step data changed')
        if operation == 'apply':
            require(new['title'] == new['instruction'] and new['is_required'] is True, 'policy not applied')
        if old != new:
            changed.add(old['activity_id'])
    metadata = ('content_version', 'content_updated_at', 'content_change_xid')
    for old, new in zip(before['activities'], after['activities']):
        require({k:v for k,v in old.items() if k not in metadata} ==
                {k:v for k,v in new.items() if k not in metadata}, 'activity data changed')
        delta = int(old['activity_id'] in changed)
        require(new['content_version'] == old['content_version'] + delta, 'unexpected version change')
        if not delta:
            require(old == new, 'no-op metadata changed')
        else:
            require(new['content_updated_at'] is not None and
                    new['content_updated_at'] != old['content_updated_at'], 'missing revision timestamp')


def execute(conn, expected, targets, operation, request_hash, receipt_path):
    with conn.transaction():
        conn.execute("SET LOCAL lock_timeout='3s'")
        conn.execute("SET LOCAL statement_timeout='60s'")
        conn.execute("SET LOCAL idle_in_transaction_session_timeout='120s'")
        # Prevent phantom catalogue inserts, child writer/trigger inversion and drift.
        # User record tables are deliberately excluded. Start operations also take
        # activity row SHARE locks, so their snapshot is either before or after repair.
        for table in TABLES:
            conn.execute(f'LOCK TABLE public.{table} IN SHARE ROW EXCLUSIVE MODE')
        conn.execute('SELECT activity_id FROM public.activities ORDER BY activity_id FOR UPDATE').fetchall()
        current = snapshot(conn)
        if Path(receipt_path).exists():
            receipt = read(receipt_path)
            verify_receipt(receipt)
            require(receipt['request_sha256'] == request_hash and receipt['operation'] == operation,
                    'receipt belongs to another request')
            require(current == receipt['after'], 'existing receipt needs manual reconciliation; preserve it')
            return {'state': 'already_applied', 'changed_steps': receipt['changed_steps']}
        require(current == expected, 'catalogue drift; obtain a fresh plan, do not force apply')
        changed = 0
        for step in current['activity_steps']:
            title, required = targets[step['activity_step_id']]
            result = conn.execute('''UPDATE public.activity_steps SET title=%s,is_required=%s
                WHERE activity_step_id=%s AND (title,is_required) IS DISTINCT FROM (%s,%s)''',
                (title, required, step['activity_step_id'], title, required))
            changed += result.rowcount
        after = snapshot(conn)
        verify_change(current, after, operation)
        receipt = dict(format=1, policy=POLICY, operation=operation, request_sha256=request_hash,
                       before=current, after=after, before_sha256=sha(current), after_sha256=sha(after),
                       changed_steps=changed, state='PREPARED_COMMIT_MUST_BE_RECONCILED')
        save_new(receipt_path, receipt)
    return {'state': 'committed', 'changed_steps': changed, 'receipt_sha256': sha(receipt)}


def apply(conn, plan, receipt_path):
    verify_plan(plan)
    targets = {s['activity_step_id']: (s['instruction'], True) for s in plan['before']['activity_steps']}
    return execute(conn, plan['before'], targets, 'apply', sha(plan), receipt_path)


def restore(conn, receipt, receipt_path):
    verify_receipt(receipt)
    require(receipt['operation'] == 'apply', 'only an apply receipt can be restored')
    targets = {s['activity_step_id']: (s['title'], s['is_required']) for s in receipt['before']['activity_steps']}
    return execute(conn, receipt['after'], targets, 'restore', sha(receipt), receipt_path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('plan', 'apply', 'restore'))
    parser.add_argument('--input', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--confirm-sha256')
    args = parser.parse_args()
    import psycopg
    if args.operation != 'plan':
        require(args.input is not None, 'input required')
        value = read(args.input)
        require(args.confirm_sha256 == sha(value), 'explicit reviewed document hash required')
    with psycopg.connect('', autocommit=True, application_name='activity-content-repair') as conn:
        if args.operation == 'plan':
            value = make_plan(conn)
            save_new(args.output, value)
            result = dict(state='planned_readonly', sha256=sha(value),
                          activities=len(value['before']['activities']), steps=len(value['before']['activity_steps']))
        else:
            result = (apply if args.operation == 'apply' else restore)(conn, value, args.output)
    print(json.dumps(result))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        # Driver errors can contain connection strings or data; keep stderr redacted.
        raise SystemExit('Stopped: ' + (str(error) if isinstance(error, ValueError) else type(error).__name__))
