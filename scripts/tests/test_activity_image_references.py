"""Opt-in image reference inventory tests; disposable local PostgreSQL 17 only."""
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]
SQL = (ROOT / 'scripts/sql/activity_image_references.sql').read_text(encoding='utf-8')


@unittest.skipUnless(os.getenv('IMAGE_REFERENCE_TEST_DSN'), 'disposable database not configured')
class ImageReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        cls.pg = psycopg
        cls.dsn = os.environ['IMAGE_REFERENCE_TEST_DSN']
        match = re.fullmatch(r'postgresql://127\.0\.0\.1:([0-9]+)/hobbytree_images_ci', cls.dsn)
        if not match:
            raise RuntimeError('Only the dedicated localhost image test database is allowed')
        info = json.loads(subprocess.check_output([
            'docker', 'inspect', os.environ['IMAGE_REFERENCE_TEST_CONTAINER']]))[0]
        if (info['Config'].get('Labels') or {}).get('hobbytree.image-retention-test') != '1':
            raise RuntimeError('Disposable image test container label required')
        if not any(p['HostPort'] == match[1]
                   for p in (info['NetworkSettings']['Ports'].get('5432/tcp') or [])):
            raise RuntimeError('Container must match the dedicated test port')
        cls.conn = psycopg.connect(cls.dsn, autocommit=True)
        if cls.conn.info.server_version // 10000 != 17:
            raise RuntimeError('PostgreSQL 17 required')
        if cls.conn.execute("SELECT count(*) FROM pg_tables WHERE schemaname='public'").fetchone()[0]:
            raise RuntimeError('Fresh empty test database required')
        for path in sorted((ROOT / 'src/main/resources/db/migration').glob('V*.sql'),
                           key=lambda p: int(re.match(r'V(\d+)', p.name)[1])):
            cls.conn.execute(path.read_text(encoding='utf-8'))

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def setUp(self):
        self.conn.execute('TRUNCATE hobbies,users RESTART IDENTITY CASCADE')
        self.conn.execute("""
            INSERT INTO hobbies(hobby_id,hobby_code,hobby_name,is_supported)
                VALUES(1,'image-synthetic','TEST ONLY',true);
            INSERT INTO hobby_stages(hobby_stage_id,hobby_id,stage_number,stage_name)
                VALUES(1,1,0,'TEST ONLY');
            INSERT INTO activities(activity_id,hobby_stage_id,activity_code,activity_name,review_status)
                VALUES(1,1,'image-synthetic-1','TEST ONLY','PUBLISHED');
            INSERT INTO activity_steps(activity_step_id,activity_id,step_number,instruction,title,is_required)
                VALUES(1,1,1,'TEST ONLY','TEST ONLY',true);
            INSERT INTO users(user_id,provider,provider_user_id,nickname)
                VALUES(1,'KAKAO','image-synthetic','TEST ONLY');
            INSERT INTO user_hobbies(user_hobby_id,user_id,hobby_id) VALUES(1,1,1);
            INSERT INTO activity_records(activity_record_id,user_hobby_id,activity_id,activity_status)
                VALUES(1,1,1,'COMPLETED');
        """)

    def snapshot(self, data, step_image=None):
        self.conn.execute("""INSERT INTO activity_record_steps
            (record_id,step_id,step_number,title,description,is_required,image_url)
            VALUES(1,1,1,'TEST ONLY','TEST ONLY',true,%s)""", (step_image,))
        self.conn.execute("""INSERT INTO activity_record_contents
            (record_id,content_version,captured_at,title,content_snapshot)
            VALUES(1,1,now(),'TEST ONLY',%s::jsonb)""", (json.dumps(data),))

    def inventory(self):
        with self.conn.transaction():
            self.conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            return self.conn.execute(SQL).fetchall()

    def test_current_and_deleted_history_references_are_all_kept(self):
        self.conn.execute("UPDATE hobbies SET thumbnail_url='https://example.invalid/hobby',is_supported=false")
        self.conn.execute("UPDATE activities SET thumbnail_url='https://example.invalid/activity',review_status='DRAFT'")
        self.conn.execute("UPDATE activity_steps SET image_url='https://example.invalid/step'")
        self.snapshot({'thumbnailUrl': 'https://example.invalid/old-thumb'}, 'https://example.invalid/old-step')
        with self.conn.transaction():
            self.conn.execute('UPDATE activity_records SET deleted_at=now()')
            self.conn.execute("""INSERT INTO activity_record_deletions
                (record_id,deleted_at,growth_action,growth_before,growth_after,response_payload)
                VALUES(1,now(),'NONE','{}','{}','{"synthetic":true}')""")
        result = self.inventory()
        self.assertEqual({r[3] for r in result}, {
            'https://example.invalid/' + name for name in ('hobby','activity','step','old-thumb','old-step')})
        self.assertTrue(all(r[4] is None for r in result))
        self.assertIn(('activity_record_steps', '1:1', 'image_url', 'https://example.invalid/old-step', None), result)

    def test_full_legacy_snapshot_embedded_images_are_inventoried(self):
        self.snapshot({'thumbnailUrl': None, 'steps': [
            {'imageUrl': 'https://example.invalid/embedded'}, {'imageUrl': None}]})
        self.assertEqual(self.inventory(), [
            ('activity_record_contents', '1', 'steps.0.imageUrl', 'https://example.invalid/embedded', None)])

    def test_missing_historical_snapshot_is_a_blocker(self):
        self.assertEqual(self.inventory(), [
            ('activity_records', '1', '$', None, 'missing_historical_snapshot')])

    def test_malformed_image_and_step_values_are_blockers_without_cast_failure(self):
        self.snapshot({'thumbnailUrl': 25, 'steps': [42, {}, {'imageUrl': []}, {'imageUrl': ''}]})
        rows = self.inventory()
        self.assertEqual(sum(r[4] == 'non_string_image_reference' for r in rows), 2)
        self.assertEqual(sum(r[4] == 'unknown_embedded_step_shape' for r in rows), 2)
        self.assertEqual(sum(r[4] == 'blank_image_reference' for r in rows), 1)

    def test_unknown_structure_and_nested_reference_are_not_silently_ignored(self):
        self.snapshot({'thumbnailUrl': None, 'future': {'imageUrl': 'https://example.invalid/unknown'}, 'steps': {}})
        rows = self.inventory()
        self.assertTrue(any(r[4] == 'unknown_snapshot_schema_or_shape' for r in rows))
        self.assertTrue(any(r[3] == 'https://example.invalid/unknown' and r[4] == 'unrecognized_image_path' for r in rows))

    def test_missing_thumbnail_key_is_uncertain_not_known_absence(self):
        self.snapshot({'title': 'TEST ONLY incomplete snapshot'})
        self.assertEqual(self.inventory(), [
            ('activity_record_contents', '1', '$', None, 'unknown_snapshot_schema_or_shape')])

    def test_hidden_asset_keys_in_known_collections_are_blockers(self):
        self.snapshot({'thumbnailUrl': None,
            'steps': [{'imageUrl': None, 'assetKey': 'activity-images/old.png'}],
            'materials': [{'name': 'TEST ONLY', 'assetKey': 'activity-images/material.png'}]})
        rows = self.inventory()
        self.assertEqual({r[2] for r in rows if r[4] == 'unknown_snapshot_nested_shape'},
                         {'steps.0', 'materials.0'})

    def test_known_scalar_fields_cannot_hide_nested_assets(self):
        self.snapshot({'thumbnailUrl': None, 'description': {'assetKey': 'hidden'},
            'durationMinutes': [], 'isSaved': {},
            'steps': [{'imageUrl': None, 'description': ['hidden'], 'stepNumber': {}, 'isRequired': []}],
            'materials': [{'name': {'assetKey': 'hidden'}, 'materialId': [], 'isRequired': {}}]})
        paths = {r[2] for r in self.inventory() if r[4] == 'invalid_snapshot_scalar_type'}
        self.assertEqual(paths, {'description','durationMinutes','isSaved',
            'steps.0.description','steps.0.stepNumber','steps.0.isRequired',
            'materials.0.name','materials.0.materialId','materials.0.isRequired'})

    def test_malformed_collections_and_caution_elements_are_blockers(self):
        self.snapshot({'thumbnailUrl': None, 'materials': [42, None, ['hidden']],
            'cautions': [{'assetKey': 'hidden'}, 42, None]})
        paths = {r[2] for r in self.inventory() if r[4] == 'unknown_snapshot_nested_shape'}
        self.assertEqual(paths, {'materials.0','materials.1','materials.2',
                                'cautions.0','cautions.1','cautions.2'})

    def test_valid_known_nested_fields_and_null_optional_scalars_remain_compatible(self):
        self.snapshot({'thumbnailUrl': None, 'description': None, 'durationMinutes': None,
            'isSaved': False, 'cautions': ['TEST ONLY'],
            'steps': [{'stepId': 1, 'stepNumber': 1, 'title': 'TEST ONLY',
                       'description': 'TEST ONLY', 'isRequired': True, 'imageUrl': None}],
            'materials': [{'materialId': 1, 'name': 'TEST ONLY', 'quantity': None,
                           'isRequired': None, 'acquisitionType': None}]})
        self.assertEqual(self.inventory(), [])

    def test_unexpected_root_or_schema_is_blocked_without_changing_db_constraints(self):
        # V28 rejects these roots at storage time. A read-only CTE supplies a
        # future/foreign source shape without disabling real schema constraints.
        probe = SQL.replace('WITH RECURSIVE snapshot_nodes', """WITH RECURSIVE
            activity_record_contents AS (SELECT 1::bigint AS record_id,
                %s::smallint AS snapshot_schema_version, %s::jsonb AS content_snapshot),
            snapshot_nodes""", 1)
        for schema, payload in ((1, []), (1, 42), (1, None), (2, {'thumbnailUrl': None})):
            with self.subTest(schema=schema, payload=payload), self.conn.transaction():
                self.conn.execute('SET TRANSACTION READ ONLY')
                rows = self.conn.execute(probe, (schema, json.dumps(payload))).fetchall()
                self.assertTrue(any(row[4] == 'unknown_snapshot_schema_or_shape' for row in rows))

    def test_query_is_read_only_and_does_not_normalize_url_or_mutate_history(self):
        url = 'https://example.invalid/a%2Fb.png?X-Amz-Signature=synthetic-only'
        self.snapshot({'thumbnailUrl': url}, 'https://example.invalid/a/b.png')
        tables = ('hobbies','activities','activity_steps','activity_records','activity_record_contents','activity_record_steps')
        def all_rows():
            return {t: self.conn.execute(f'SELECT to_jsonb(t)::text FROM {t} t ORDER BY 1').fetchall() for t in tables}
        before = all_rows()
        result = self.inventory()
        self.assertEqual(before, all_rows())
        self.assertIn(url, {r[3] for r in result})
        self.assertEqual(len(result), 2)


if __name__ == '__main__':
    unittest.main()
