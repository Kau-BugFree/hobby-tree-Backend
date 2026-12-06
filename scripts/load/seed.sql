-- Runs only during initialization of the dedicated throwaway database.
DO $$ BEGIN
  IF current_database() <> 'hobbytree_load464' THEN RAISE EXCEPTION 'Wrong fixture database'; END IF;
END $$;
CREATE TABLE load_fixture_marker (marker text PRIMARY KEY);
INSERT INTO load_fixture_marker VALUES ('TEST_ONLY_load464');
INSERT INTO users(user_id,provider,provider_user_id,nickname,account_status)
SELECT 810000+n,'KAKAO','TEST_ONLY_load464_'||n,'TEST ONLY '||n,'ACTIVE'
FROM generate_series(1,20) n;
INSERT INTO user_preferences(user_id) SELECT user_id FROM users WHERE user_id BETWEEN 810001 AND 810020;
INSERT INTO hobbies(hobby_id,hobby_code,hobby_name,activities_per_stage,is_supported)
VALUES(820001,'TEST_ONLY_LOAD464','TEST ONLY 부하 시험',3,true);
INSERT INTO hobby_stages(hobby_stage_id,hobby_id,stage_number,stage_name)
SELECT 830000+n,820001,n,'TEST ONLY 단계 '||n FROM generate_series(0,5) n;
INSERT INTO activities(activity_id,hobby_stage_id,activity_code,activity_name,review_status,expected_total_minutes)
SELECT 840000+n,830000,'TEST_ONLY_LOAD464_'||n,'TEST ONLY 합성 활동 '||n,'PUBLISHED',10
FROM generate_series(1,12) n;
INSERT INTO activity_steps(activity_step_id,activity_id,step_number,title,instruction,is_required)
SELECT 850000+n*10+s,840000+n,s,'TEST ONLY 단계 '||s,'TEST ONLY 합성 지시',true
FROM generate_series(1,12) n CROSS JOIN generate_series(1,3) s;
INSERT INTO activity_materials(activity_id,material_name,is_required,acquisition_type)
SELECT activity_id,'TEST ONLY 준비물',true,'PURCHASE' FROM activities WHERE activity_id BETWEEN 840001 AND 840012;
INSERT INTO user_hobbies(user_hobby_id,user_id,hobby_id)
SELECT 860000+n,810000+n,820001 FROM generate_series(1,20) n;
