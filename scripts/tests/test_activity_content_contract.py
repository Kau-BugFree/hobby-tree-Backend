"""Issue #130: opt-in, two disposable PostgreSQL 17 clusters; never an operational tool."""
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]
TABLES = ('hobbies', 'hobby_stages', 'activities', 'activity_materials', 'activity_steps')
HISTORY = ('users', 'user_hobbies', 'activity_records', 'activity_record_contents',
           'activity_record_steps', 'activity_growth_contributions',
           'activity_completion_receipts', 'activity_record_deletions')


@unittest.skipUnless(os.getenv('CONTENT_CONTRACT_TEST_DSN'), 'disposable clusters not configured')
class ContentContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        cls.pg = psycopg
        cls.dsn = os.environ['CONTENT_CONTRACT_TEST_DSN']
        cls.target_dsn = os.environ['CONTENT_CONTRACT_TARGET_DSN']
        cls.source_container = os.environ['CONTENT_CONTRACT_SOURCE_CONTAINER']
        cls.target_container = os.environ['CONTENT_CONTRACT_TARGET_CONTAINER']
        for dsn, container, db in (
                (cls.dsn, cls.source_container, 'hobbytree_contract_ci'),
                (cls.target_dsn, cls.target_container, 'hobbytree_contract_restore_ci')):
            match = re.fullmatch(r'postgresql://127\.0\.0\.1:([0-9]+)/' + db, dsn)
            if not match:
                raise RuntimeError('Only dedicated localhost contract databases are allowed')
            info = json.loads(subprocess.check_output(['docker', 'inspect', container]))[0]
            if info['Config']['Labels'].get('hobbytree.content-contract-test') != '1':
                raise RuntimeError('Disposable container label required')
            ports = info['NetworkSettings']['Ports']['5432/tcp']
            if not any(p['HostPort'] == match[1] for p in ports):
                raise RuntimeError('Container does not match the approved local port')
            with psycopg.connect(dsn) as conn:
                if conn.info.server_version // 10000 != 17:
                    raise RuntimeError('PostgreSQL 17 required')
        if cls.source_container == cls.target_container or cls.dsn == cls.target_dsn:
            raise RuntimeError('Two separate disposable clusters required')
        cls.conn = psycopg.connect(cls.dsn, autocommit=True)
        cls.target = psycopg.connect(cls.target_dsn, autocommit=True)
        # Fail on non-empty databases rather than clearing an unknown environment.
        for conn in (cls.conn, cls.target):
            if conn.execute("SELECT count(*) FROM pg_tables WHERE schemaname='public'").fetchone()[0]:
                raise RuntimeError('Fresh empty test database required')
        for path in sorted((ROOT / 'src/main/resources/db/migration').glob('V*.sql'),
                           key=lambda p: int(re.match(r'V(\d+)', p.name)[1])):
            cls.conn.execute(path.read_text(encoding='utf-8'))

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        cls.target.close()

    def setUp(self):
        self.conn.execute('TRUNCATE hobbies,users RESTART IDENTITY CASCADE')
        with self.conn.transaction():
            self.conn.execute("""
                INSERT INTO hobbies(hobby_id,hobby_code,hobby_name,is_supported)
                  VALUES(1,'contract-synthetic-1','TEST ONLY',true),(2,'contract-synthetic-2','TEST ONLY',true);
                INSERT INTO hobby_stages(hobby_stage_id,hobby_id,stage_number,stage_name)
                  VALUES(1,1,0,'TEST ONLY'),(2,2,0,'TEST ONLY');
                INSERT INTO activities(activity_id,hobby_stage_id,activity_code,activity_name,review_status)
                  VALUES(1,1,'contract-1','TEST ONLY','PUBLISHED'),(2,1,'contract-2','TEST ONLY','DRAFT');
                INSERT INTO activity_steps(activity_step_id,activity_id,step_number,instruction,title,is_required)
                  VALUES(1,1,1,'TEST ONLY original','TEST ONLY title',true),(2,1,2,'TEST ONLY second','TEST ONLY second',true);
                INSERT INTO activity_materials(activity_material_id,activity_id,material_name)
                  VALUES(1,1,'TEST ONLY material');
                INSERT INTO users(user_id,provider,provider_user_id,nickname)
                  VALUES(1,'KAKAO','contract-synthetic','TEST ONLY');
                INSERT INTO user_hobbies(user_hobby_id,user_id,hobby_id) VALUES(1,1,1);
                INSERT INTO activity_records(activity_record_id,user_hobby_id,activity_id,activity_status,growth_counted,growth_stage_number)
                  VALUES(1,1,1,'COMPLETED',true,0),(2,1,2,'NOT_DONE',false,NULL);
                INSERT INTO activity_record_steps(record_id,step_id,step_number,title,description,is_required,is_completed)
                  VALUES(1,1,1,'TEST ONLY old','TEST ONLY old',true,true),(1,2,2,'TEST ONLY optional','TEST ONLY old',false,false);
                INSERT INTO activity_record_contents(record_id,content_version,captured_at,title,content_snapshot)
                  VALUES(1,1,now(),'TEST ONLY old','{"kept":true}');
                INSERT INTO activity_growth_contributions(user_hobby_id,activity_id,origin_record_id,credited_stage_number,source,credited_at)
                  VALUES(1,1,1,0,'SELF',now());
                INSERT INTO activity_completion_receipts(record_id,request_payload,response_payload)
                  VALUES(1,'{"status":"COMPLETED"}','{"preserved":true}');
                UPDATE activity_records SET deleted_at=now() WHERE activity_record_id=2;
                INSERT INTO activity_record_deletions(record_id,deleted_at,growth_action,growth_before,growth_after,response_payload)
                  VALUES(2,now(),'NONE','{}','{}','{"preserved":true}');
            """)
        # Explicit synthetic IDs must not leave identity counters behind the loaded rows.
        for table, key in (('hobbies', 'hobby_id'), ('hobby_stages', 'hobby_stage_id'),
                ('activities', 'activity_id'), ('activity_steps', 'activity_step_id'),
                ('activity_materials', 'activity_material_id'), ('users', 'user_id'),
                ('user_hobbies', 'user_hobby_id'), ('activity_records', 'activity_record_id')):
            self.conn.execute(f"SELECT setval(pg_get_serial_sequence('{table}','{key}'),(SELECT max({key}) FROM {table}))")

    def rows(self, conn, tables, omit_token=False):
        # Table names are fixed test constants, never caller-supplied identifiers.
        return {t: conn.execute(
            "SELECT (to_jsonb(t)" + ("-'content_change_xid'" if omit_token and t == 'activities' else '')
            + f")::text FROM {t} t ORDER BY 1").fetchall() for t in tables}

    def version(self, activity=1, conn=None):
        return (conn or self.conn).execute(
            'SELECT content_version,content_updated_at FROM activities WHERE activity_id=%s',
            (activity,)).fetchone()

    def lock_catalog(self, conn):
        conn.execute("SET LOCAL lock_timeout='300ms'")
        for table in TABLES:
            conn.execute(f'LOCK TABLE {table} IN SHARE ROW EXCLUSIVE MODE')
        conn.execute('SELECT activity_id FROM activities ORDER BY activity_id FOR UPDATE').fetchall()

    def test_baseline_multiple_writes_noop_and_rollback(self):
        self.assertEqual(self.version()[0], 1)
        history = self.rows(self.conn, HISTORY)
        before = self.version()
        with self.conn.transaction():
            self.lock_catalog(self.conn)
            self.conn.execute("UPDATE activities SET activity_name='TEST ONLY new' WHERE activity_id=1")
            self.conn.execute("UPDATE activity_steps SET title='TEST ONLY new' WHERE activity_id=1")
            self.conn.execute("UPDATE activity_materials SET material_name='TEST ONLY new' WHERE activity_id=1")
            self.assertEqual(self.version()[0], before[0] + 1)
        changed = self.rows(self.conn, TABLES)
        self.assertGreater(self.version()[1], before[1])
        self.conn.execute('UPDATE activity_steps SET title=title WHERE activity_id=1')
        self.assertEqual(changed, self.rows(self.conn, TABLES))
        with self.assertRaisesRegex(RuntimeError, 'synthetic rollback'):
            with self.conn.transaction():
                self.conn.execute("UPDATE activity_steps SET title='TEST ONLY rollback' WHERE activity_id=1")
                raise RuntimeError('synthetic rollback')
        self.assertEqual(changed, self.rows(self.conn, TABLES))
        self.assertEqual(history, self.rows(self.conn, HISTORY))

    def test_order_and_audit_fields_do_not_change_execution_version(self):
        before = self.version()
        self.conn.execute('UPDATE activities SET display_order=8,reviewed_at=now() WHERE activity_id=1')
        self.assertEqual(before, self.version())

    def test_child_move_updates_both_parents_once(self):
        before = [self.version(i)[0] for i in (1, 2)]
        history = self.rows(self.conn, HISTORY)
        with self.conn.transaction():
            self.lock_catalog(self.conn)
            self.conn.execute('UPDATE activity_steps SET activity_id=2 WHERE activity_step_id=2')
            self.conn.execute('UPDATE activity_materials SET activity_id=2 WHERE activity_material_id=1')
        self.assertEqual([self.version(i)[0] for i in (1, 2)], [v+1 for v in before])
        self.assertEqual(history, self.rows(self.conn, HISTORY))

    def test_inherited_metadata_and_route_changes(self):
        self.conn.execute("UPDATE activities SET thumbnail_url='https://example.invalid/own' WHERE activity_id=2")
        a, b = self.version(1)[0], self.version(2)[0]
        self.conn.execute("UPDATE hobbies SET thumbnail_url='https://example.invalid/fallback' WHERE hobby_id=1")
        self.assertEqual((self.version(1)[0], self.version(2)[0]), (a+1, b))
        with self.conn.transaction():
            self.lock_catalog(self.conn)
            self.conn.execute("UPDATE hobbies SET indoor_outdoor='INDOOR',is_supported=false WHERE hobby_id=1")
            self.conn.execute('UPDATE hobby_stages SET hobby_id=2,stage_number=1 WHERE hobby_stage_id=1')
        self.assertEqual((self.version(1)[0], self.version(2)[0]), (a+2, b+1))

    def test_start_share_lock_blocks_editor_and_timeout_preserves_history(self):
        before = self.rows(self.conn, TABLES + HISTORY)
        with self.pg.connect(self.dsn, autocommit=True) as starter:
            with starter.transaction():
                starter.execute('SELECT hobby_id FROM hobbies WHERE hobby_id=1 FOR SHARE')
                starter.execute('SELECT hobby_stage_id FROM hobby_stages WHERE hobby_stage_id=1 FOR SHARE')
                starter.execute('SELECT activity_id FROM activities WHERE activity_id=1 FOR SHARE')
                with self.assertRaises(self.pg.errors.LockNotAvailable):
                    with self.conn.transaction():
                        self.lock_catalog(self.conn)
                        self.conn.execute("UPDATE activity_steps SET title='must not execute' WHERE activity_id=1")
        self.assertEqual(before, self.rows(self.conn, TABLES + HISTORY))

    def test_editor_blocks_start_and_new_rows_until_commit(self):
        with self.pg.connect(self.dsn, autocommit=True) as other:
            with self.conn.transaction():
                self.lock_catalog(self.conn)
                self.conn.execute("UPDATE activity_steps SET title='TEST ONLY committed' WHERE activity_id=1")
                for sql in (
                    'SELECT activity_id FROM activities WHERE activity_id=1 FOR SHARE',
                    "INSERT INTO activity_steps(activity_id,step_number,title,instruction,is_required) VALUES(1,3,'TEST ONLY','TEST ONLY',true)"):
                    with self.assertRaises(self.pg.errors.LockNotAvailable):
                        with other.transaction():
                            other.execute("SET LOCAL lock_timeout='300ms'")
                            other.execute(sql)
            self.assertEqual(other.execute('SELECT content_version FROM activities WHERE activity_id=1 FOR SHARE').fetchone()[0], 2)
            self.assertEqual(other.execute('SELECT DISTINCT title FROM activity_steps WHERE activity_id=1').fetchall(), [('TEST ONLY committed',)])

    def test_restricted_writer_can_touch_parent_but_not_history_or_ddl(self):
        self.conn.execute('CREATE ROLE content_contract_writer NOLOGIN')
        self.conn.execute('GRANT USAGE ON SCHEMA public TO content_contract_writer')
        self.conn.execute('GRANT SELECT ON hobbies,hobby_stages,activities,activity_steps TO content_contract_writer')
        self.conn.execute('GRANT UPDATE(title,is_required) ON activity_steps TO content_contract_writer')
        self.conn.execute('GRANT UPDATE(content_updated_at) ON activities TO content_contract_writer')
        before = self.version()[0]
        with self.conn.transaction():
            self.conn.execute('SET LOCAL ROLE content_contract_writer')
            self.conn.execute("UPDATE activity_steps SET title='TEST ONLY restricted' WHERE activity_step_id=1")
        self.assertEqual(self.version()[0], before+1)
        history = self.rows(self.conn, HISTORY)
        for sql in (
            'UPDATE activities SET content_version=1 WHERE activity_id=1',
            'UPDATE activity_record_steps SET is_completed=false WHERE record_id=1',
            'TRUNCATE activity_steps',
            'ALTER TABLE activities DISABLE TRIGGER activities_content_revision'):
            with self.assertRaises(self.pg.errors.InsufficientPrivilege):
                with self.conn.transaction():
                    self.conn.execute('SET LOCAL ROLE content_contract_writer')
                    self.conn.execute(sql)
        self.assertEqual(history, self.rows(self.conn, HISTORY))

    def test_logical_restore_between_clusters_and_internal_token_collision(self):
        before = self.rows(self.conn, TABLES + HISTORY)
        sequence_sql = "SELECT sequencename,last_value,start_value,increment_by,min_value,max_value,cycle FROM pg_sequences WHERE schemaname='public' ORDER BY sequencename"
        sequences = self.conn.execute(sequence_sql).fetchall()
        archive = subprocess.check_output(['docker', 'exec', self.source_container,
            'pg_dump', '-U', 'postgres', '--format=custom', '--no-owner', '--no-acl', 'hobbytree_contract_ci'])
        subprocess.run(['docker', 'exec', '-i', self.target_container, 'pg_restore', '-U', 'postgres',
            '--exit-on-error', '--no-owner', '--no-acl', '--dbname=hobbytree_contract_restore_ci'],
            input=archive, check=True, capture_output=True)
        self.assertEqual(before, self.rows(self.target, TABLES + HISTORY))
        self.assertEqual(sequences, self.target.execute(sequence_sql).fetchall())
        catalog = self.rows(self.target, TABLES, omit_token=True)
        history = self.rows(self.target, HISTORY)
        version = self.version(conn=self.target)[0]
        # Deterministically simulate a copied source xid colliding with a destination xid.
        # This maintenance DDL is confined to the disposable restored cluster.
        with self.assertRaisesRegex(RuntimeError, 'discard collision experiment'), self.target.transaction():
            self.target.execute('ALTER TABLE activities DISABLE TRIGGER activities_content_revision')
            self.target.execute('UPDATE activities SET content_change_xid=pg_current_xact_id()')
            self.target.execute('ALTER TABLE activities ENABLE TRIGGER activities_content_revision')
            self.target.execute("UPDATE activities SET activity_name='TEST ONLY collision' WHERE activity_id=1")
            self.assertEqual(self.version(conn=self.target)[0], version)
            # Undo the synthetic collision experiment; never retain its business changes.
            raise RuntimeError('discard collision experiment')
        self.assertEqual(catalog, self.rows(self.target, TABLES, omit_token=True))
        with self.target.transaction():
            self.target.execute('ALTER TABLE activities DISABLE TRIGGER activities_content_revision')
            self.target.execute('UPDATE activities SET content_change_xid=NULL')
            self.target.execute('ALTER TABLE activities ENABLE TRIGGER activities_content_revision')
        self.assertEqual(catalog, self.rows(self.target, TABLES, omit_token=True))
        self.assertEqual(history, self.rows(self.target, HISTORY))
        self.assertEqual(self.target.execute('SELECT count(*) FROM activities WHERE content_change_xid IS NOT NULL').fetchone()[0], 0)
        self.assertEqual(self.target.execute("SELECT tgenabled FROM pg_trigger WHERE tgname='activities_content_revision'").fetchone()[0], 'O')
        self.target.execute("UPDATE activity_steps SET title='TEST ONLY after restore' WHERE activity_step_id=1")
        self.assertEqual(self.version(conn=self.target)[0], version+1)
        self.assertEqual(history, self.rows(self.target, HISTORY))

    def test_failed_token_normalization_restores_trigger_and_every_row(self):
        before = self.rows(self.conn, TABLES + HISTORY)
        with self.assertRaisesRegex(RuntimeError, 'synthetic normalization failure'), self.conn.transaction():
            self.conn.execute('ALTER TABLE activities DISABLE TRIGGER activities_content_revision')
            self.conn.execute('UPDATE activities SET content_change_xid=NULL')
            raise RuntimeError('synthetic normalization failure')
        self.assertEqual(before, self.rows(self.conn, TABLES + HISTORY))
        self.assertEqual(self.conn.execute("SELECT tgenabled FROM pg_trigger WHERE tgname='activities_content_revision'").fetchone()[0], 'O')


if __name__ == '__main__':
    unittest.main()
