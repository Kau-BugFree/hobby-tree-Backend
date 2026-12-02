-- #388: tracks the async AI feedback-analysis call per completed/partial/not-done record,
-- decoupled from completion itself so a down AI never blocks completion or tree growth.
CREATE TABLE activity_record_feedback_analysis (
    record_id BIGINT PRIMARY KEY REFERENCES activity_records(activity_record_id) ON DELETE CASCADE,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','ANALYZED')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    next_attempt_at TIMESTAMPTZ NOT NULL,
    reported_difficulty VARCHAR(20),
    aspects JSONB,
    analyzed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((status = 'ANALYZED') = (analyzed_at IS NOT NULL))
);
CREATE INDEX idx_activity_record_feedback_analysis_pending
    ON activity_record_feedback_analysis (next_attempt_at) WHERE status = 'PENDING';
COMMENT ON TABLE activity_record_feedback_analysis IS
    'One row per record awaiting or holding the next-activity AI feedback analysis result';
