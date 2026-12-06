-- Aggregate-only checks, after stopping new requests.
SELECT json_build_object(
  'fixture', (SELECT marker FROM load_fixture_marker),
  'records', (SELECT count(*) FROM activity_records),
  'completed', (SELECT count(*) FROM activity_records WHERE activity_status='COMPLETED'),
  'analysisPending', (SELECT count(*) FROM activity_record_feedback_analysis WHERE status='PENDING'),
  'analysisDone', (SELECT count(*) FROM activity_record_feedback_analysis WHERE status='ANALYZED'),
  'oldestPendingSeconds', (SELECT coalesce(max(extract(epoch FROM clock_timestamp()-created_at)),0)
    FROM activity_record_feedback_analysis WHERE status='PENDING'),
  'invalidCompletion', (SELECT count(*) FROM activity_records r
    WHERE r.activity_status='COMPLETED' AND NOT EXISTS
      (SELECT 1 FROM activity_completion_receipts c WHERE c.record_id=r.activity_record_id)),
  'missingAnalysis', (SELECT count(*) FROM activity_records r
    WHERE r.activity_status='COMPLETED' AND NOT EXISTS
      (SELECT 1 FROM activity_record_feedback_analysis a WHERE a.record_id=r.activity_record_id)),
  'growthMismatch', (SELECT count(*) FROM activity_records r
    WHERE r.growth_counted <> EXISTS
      (SELECT 1 FROM activity_growth_contributions c WHERE c.origin_record_id=r.activity_record_id))
);
