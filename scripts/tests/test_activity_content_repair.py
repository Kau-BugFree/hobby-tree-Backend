"""Opt-in PostgreSQL tests. Only the dedicated localhost test database is accepted."""
import importlib.util
import os
from pathlib import Path
import re
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('repair', ROOT / 'scripts/activity_content_repair.py')
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)


@unittest.skipUnless(os.getenv('CONTENT_REPAIR_TEST_DSN'), 'disposable database not configured')
class RepairTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        cls.dsn = os.environ['CONTENT_REPAIR_TEST_DSN']
        if not re.fullmatch(r'postgresql://127\.0\.0\.1:[0-9]+/hobbytree_content_ci', cls.dsn):
            raise RuntimeError('Only isolated localhost content CI DB is allowed')
        cls.conn = psycopg.connect(cls.dsn, autocommit=True)
        if cls.conn.info.server_version // 10000 != 17:
            raise RuntimeError('PostgreSQL 17 required')
        for path in sorted((ROOT / 'src/main/resources/db/migration').glob('V*.sql'),
                           key=lambda p: int(re.match(r'V(\d+)', p.name).group(1))):
            cls.conn.execute(path.read_text(encoding='utf-8'))

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.receipt = Path(self.tmp.name) / 'apply.json'
        self.rollback = Path(self.tmp.name) / 'restore.json'
        self.conn.execute('TRUNCATE hobbies,users RESTART IDENTITY CASCADE')
        self.conn.execute("""
            INSERT INTO hobbies(hobby_id,hobby_code,hobby_name) VALUES(1,'synthetic','합성 취미');
            INSERT INTO hobby_stages(hobby_stage_id,hobby_id,stage_number,stage_name) VALUES(1,1,0,'합성');
            INSERT INTO activities(activity_id,hobby_stage_id,activity_code,activity_name,review_status)
              VALUES(1,1,'synthetic-1','합성 활동','PUBLISHED'),(2,1,'synthetic-2','합성 활동2','DRAFT');
            INSERT INTO activity_steps(activity_step_id,activity_id,step_number,instruction,title,is_required)
              VALUES(1,1,1,'첫 동작',NULL,NULL),(2,1,2,'두 번째 동작','이전 제목',false),(3,2,1,'초안 동작',NULL,NULL);
            INSERT INTO users(user_id,provider,provider_user_id,nickname) VALUES(1,'KAKAO','synthetic-only','합성');
            INSERT INTO user_hobbies(user_hobby_id,user_id,hobby_id) VALUES(1,1,1);
            INSERT INTO activity_records(activity_record_id,user_hobby_id,activity_id,activity_status,growth_counted,growth_stage_number)
              VALUES(1,1,1,'COMPLETED',true,0),(2,1,2,'NOT_DONE',false,NULL);
            INSERT INTO activity_record_steps(record_id,step_id,step_number,title,description,is_required,is_completed)
              VALUES(1,1,1,'역사 제목','역사 원문',true,true),(1,2,2,'역사 선택','선택',false,false);
            INSERT INTO activity_record_contents(record_id,content_version,captured_at,title,content_snapshot)
              VALUES(1,1,now(),'역사 활동','{"kept":true}');
            INSERT INTO activity_growth_contributions(user_hobby_id,activity_id,origin_record_id,credited_stage_number,source,credited_at)
              VALUES(1,1,1,0,'SELF',now());
            INSERT INTO activity_completion_receipts(record_id,request_payload,response_payload)
              VALUES(1,'{"status":"COMPLETED"}','{"stage":0}');
            UPDATE activity_records SET deleted_at=now() WHERE activity_record_id=2;
            INSERT INTO activity_record_deletions(record_id,deleted_at,growth_action,growth_before,growth_after,response_payload)
              VALUES(2,now(),'NONE','{}','{}','{"kept":true}');
        """)

    def history(self):
        return {table: self.conn.execute(f'SELECT to_jsonb(t) FROM {table} t ORDER BY to_jsonb(t)::text').fetchall()
                for table in ('users','user_hobbies','activity_records','activity_record_steps','activity_record_contents',
                              'activity_growth_contributions','activity_completion_receipts','activity_record_deletions')}

    def test_apply_restore_history_versions_and_retries(self):
        history = self.history()
        plan = R.make_plan(self.conn)
        self.assertEqual(R.apply(self.conn, plan, self.receipt)['changed_steps'], 3)
        after = R.snapshot(self.conn)
        self.assertEqual(R.apply(self.conn, plan, self.receipt)['state'], 'already_applied')
        self.assertEqual(after, R.snapshot(self.conn))
        self.assertEqual(history, self.history())
        receipt = R.read(self.receipt)
        R.restore(self.conn, receipt, self.rollback)
        restored = R.snapshot(self.conn)
        self.assertEqual(restored['activity_steps'], plan['before']['activity_steps'])
        self.assertEqual(history, self.history())
        R.restore(self.conn, receipt, self.rollback)
        self.assertEqual(restored, R.snapshot(self.conn))
        self.assertTrue(all(a['content_version'] == b['content_version']+2
                            for a,b in zip(restored['activities'],plan['before']['activities'])))

    def test_fresh_noop_plan_does_not_bump_versions(self):
        R.apply(self.conn, R.make_plan(self.conn), self.receipt)
        before = R.snapshot(self.conn)
        self.assertEqual(R.apply(self.conn, R.make_plan(self.conn), self.rollback)['changed_steps'], 0)
        self.assertEqual(before, R.snapshot(self.conn))

    def test_drift_rejected_without_partial_writes(self):
        plan = R.make_plan(self.conn)
        self.conn.execute("UPDATE activity_steps SET instruction='새 원문' WHERE activity_step_id=3")
        before = R.snapshot(self.conn)
        with self.assertRaisesRegex(ValueError, 'drift'):
            R.apply(self.conn, plan, self.receipt)
        self.assertEqual(before, R.snapshot(self.conn))
        self.assertFalse(self.receipt.exists())

    def test_failure_after_updates_rolls_back_and_keeps_receipt(self):
        plan = R.make_plan(self.conn)
        original = R.save_new
        def fail(path, value):
            original(path, value)
            raise OSError('simulated disk failure after receipt write')
        with patch.object(R, 'save_new', fail), self.assertRaises(OSError):
            R.apply(self.conn, plan, self.receipt)
        self.assertEqual(plan['before'], R.snapshot(self.conn))
        self.assertTrue(self.receipt.exists())
        with self.assertRaisesRegex(ValueError, 'reconciliation'):
            R.apply(self.conn, plan, self.receipt)

    def test_receipt_write_failure_rolls_back(self):
        plan = R.make_plan(self.conn)
        with patch.object(R, 'save_new', side_effect=OSError('disk full')), self.assertRaises(OSError):
            R.apply(self.conn, plan, self.receipt)
        self.assertEqual(plan['before'], R.snapshot(self.conn))

    def test_restore_refuses_subsequent_content_edits(self):
        R.apply(self.conn, R.make_plan(self.conn), self.receipt)
        self.conn.execute("UPDATE activity_steps SET title='후속 편집' WHERE activity_step_id=1")
        before = R.snapshot(self.conn)
        with self.assertRaisesRegex(ValueError, 'drift'):
            R.restore(self.conn, R.read(self.receipt), self.rollback)
        self.assertEqual(before, R.snapshot(self.conn))

    def test_invalid_instruction_and_empty_steps_fail_planning(self):
        self.conn.execute("UPDATE activity_steps SET instruction=repeat('가',161) WHERE activity_step_id=1")
        with self.assertRaisesRegex(ValueError, 'instruction'):
            R.make_plan(self.conn)
        self.conn.execute("UPDATE activity_steps SET instruction='유효' WHERE activity_step_id=1")
        self.conn.execute('DELETE FROM activity_steps WHERE activity_id=2')
        with self.assertRaisesRegex(ValueError, 'steps'):
            R.make_plan(self.conn)

    def test_start_lock_causes_safe_timeout(self):
        import psycopg
        plan = R.make_plan(self.conn)
        with psycopg.connect(self.dsn) as start:
            start.execute('SELECT hobby_id FROM hobbies WHERE hobby_id=1 FOR SHARE')
            start.execute('SELECT hobby_stage_id FROM hobby_stages WHERE hobby_stage_id=1 FOR SHARE')
            start.execute('SELECT activity_id FROM activities WHERE activity_id=1 FOR SHARE')
            with self.assertRaises(psycopg.errors.LockNotAvailable):
                R.apply(self.conn, plan, self.receipt)
        self.assertEqual(plan['before'], R.snapshot(self.conn))
        R.apply(self.conn, plan, self.receipt)

    def test_new_snapshot_reads_only_repaired_steps(self):
        R.apply(self.conn, R.make_plan(self.conn), self.receipt)
        steps = self.conn.execute('SELECT title,is_required FROM activity_steps WHERE activity_id=1 ORDER BY step_number').fetchall()
        self.assertEqual(steps, [('첫 동작',True),('두 번째 동작',True)])
        # Existing progress still reflects its immutable old requiredness.
        self.assertEqual(self.conn.execute('SELECT count(*) FILTER(WHERE is_required AND is_completed)*100/count(*) FILTER(WHERE is_required) FROM activity_record_steps WHERE record_id=1').fetchone()[0],100)

    def test_full_catalogue_scale(self):
        self.conn.execute("SELECT setval(pg_get_serial_sequence('activity_steps','activity_step_id'),3)")
        self.conn.execute("""INSERT INTO activities(activity_id,hobby_stage_id,activity_code,activity_name)
            SELECT i,1,'synthetic-'||i,'합성' FROM generate_series(3,386) i;
            INSERT INTO activity_steps(activity_id,step_number,instruction)
            SELECT i,n,'원문 '||n FROM generate_series(3,386) i CROSS JOIN generate_series(1,3) n;
            INSERT INTO activity_steps(activity_id,step_number,instruction)
            SELECT i,4,'추가 원문' FROM generate_series(3,160) i;""")
        plan = R.make_plan(self.conn)
        self.assertEqual(len(plan['before']['activities']),386)
        self.assertEqual(len(plan['before']['activity_steps']),1313)
        self.assertEqual(R.apply(self.conn,plan,self.receipt)['changed_steps'],1313)
        R.restore(self.conn,R.read(self.receipt),self.rollback)

    def test_real_cli_plan_apply_restore_and_confirmation(self):
        env = dict(os.environ, PGHOST='127.0.0.1', PGPORT=self.dsn.split(':')[-1].split('/')[0],
                   PGDATABASE='hobbytree_content_ci')
        script = str(ROOT / 'scripts/activity_content_repair.py')
        plan_path = Path(self.tmp.name) / 'plan.json'
        def call(*args):
            return subprocess.run([sys.executable, script, *map(str,args)], env=env,
                                  capture_output=True, text=True, timeout=30)
        result = call('plan','--output',plan_path)
        self.assertEqual(result.returncode,0,result.stderr)
        plan_hash = json.loads(result.stdout)['sha256']
        result = call('apply','--input',plan_path,'--output',self.receipt,'--confirm-sha256','wrong')
        self.assertNotEqual(result.returncode,0)
        self.assertFalse(self.receipt.exists())
        result = call('apply','--input',plan_path,'--output',self.receipt,'--confirm-sha256',plan_hash)
        self.assertEqual(result.returncode,0,result.stderr)
        receipt_hash = json.loads(result.stdout)['receipt_sha256']
        result = call('restore','--input',self.receipt,'--output',self.rollback,'--confirm-sha256',receipt_hash)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(R.read(plan_path)['before']['activity_steps'],R.snapshot(self.conn)['activity_steps'])

    def test_tampered_manifest_rejected(self):
        plan = R.make_plan(self.conn)
        plan['before']['activity_steps'][0]['instruction'] = '변조'
        with self.assertRaisesRegex(ValueError, 'hash'):
            R.apply(self.conn,plan,self.receipt)


if __name__ == '__main__':
    unittest.main()
