-- Aggregate-only checks, after stopping new requests.
SELECT json_build_object(
  'fixture', (SELECT marker FROM load_fixture_marker),
  'records', (SELECT count(*) FROM activity_records),
  'completed', (SELECT count(*) FROM activity_records WHERE activity_status='COMPLETED'),
  'analysisPending', (SELECT count(*) FROM activity_record_feedback_analysis WHERE status='PENDING'),
  'analysisDone', (SELECT count(*) FROM activity_record_feedback_analysis WHERE status='ANALYZED'),
  'oldestPendingSeconds', (SELECT coalesce(max(extract(epoch FROM clock_timestamp()-created_at)),0)
    FROM activity_record_feedback_analysis WHERE status='PENDING'),
  'latestRetrySeconds', (SELECT greatest(0,coalesce(max(extract(epoch FROM next_attempt_at-clock_timestamp())),0))
    FROM activity_record_feedback_analysis WHERE status='PENDING'),
  'invalidCompletion', (SELECT count(*) FROM activity_records r
    WHERE r.activity_status='COMPLETED' AND NOT EXISTS
      (SELECT 1 FROM activity_completion_receipts c WHERE c.record_id=r.activity_record_id)),
  'missingAnalysis', (SELECT count(*) FROM activity_records r
    WHERE r.activity_status='COMPLETED' AND NOT EXISTS
      (SELECT 1 FROM activity_record_feedback_analysis a WHERE a.record_id=r.activity_record_id)),
  'missingGrowth', (SELECT count(*) FROM
    (SELECT DISTINCT user_hobby_id,activity_id FROM activity_records WHERE activity_status='COMPLETED') r
    WHERE (SELECT count(*) FROM activity_growth_contributions c
      WHERE c.user_hobby_id=r.user_hobby_id AND c.activity_id=r.activity_id) <> 1),
  'growthMismatch', (SELECT count(*) FROM activity_records r
    WHERE r.growth_counted <> EXISTS
      (SELECT 1 FROM activity_growth_contributions c WHERE c.origin_record_id=r.activity_record_id))
);
