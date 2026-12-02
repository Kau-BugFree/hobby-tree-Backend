package com.hobbytree.hobbytree.domain.nextactivity;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAiClient;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAiException;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAnalyzeResponse;
import com.hobbytree.hobbytree.domain.nextactivity.service.NextActivityFeedbackAnalysisService;
import com.hobbytree.hobbytree.support.IntegrationTestSupport;
import java.time.Instant;
import java.util.Arrays;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

@EnabledIfEnvironmentVariable(named = "AUTH_INTEGRATION_TEST", matches = "true")
class NextActivityFeedbackAnalysisServiceIntegrationTests extends IntegrationTestSupport {
  @MockitoBean private NextActivityAiClient ai;
  @Autowired private NextActivityFeedbackAnalysisService service;

  @Test
  void aSuccessfulCallMarksTheRowAnalyzedWithTheAiResult() throws Exception {
    long recordId = record();
    queuePending(recordId);
    when(ai.analyze(notNull()))
        .thenReturn(
            new NextActivityAnalyzeResponse(
                recordId,
                "HARD",
                List.of(
                    new NextActivityAnalyzeResponse.Aspect("TIME", "NEGATIVE", "PREFER_SHORTER"))));

    service.analyzeOne(recordId);

    var row =
        jdbc.queryForMap(
            "SELECT status, reported_difficulty, aspects, analyzed_at"
                + " FROM activity_record_feedback_analysis WHERE record_id=?",
            recordId);
    assertThat(row.get("status")).isEqualTo("ANALYZED");
    assertThat(row.get("reported_difficulty")).isEqualTo("HARD");
    assertThat(row.get("aspects").toString()).contains("PREFER_SHORTER");
    assertThat(row.get("analyzed_at")).isNotNull();
  }

  // A null element would otherwise be stored as ANALYZED (terminal) and then break every later
  // next-activities read for this tree, since List.of() rejects a null element when rebuilt.
  @Test
  void aNullAspectElementIsTreatedAsBadResponseAndRetriedInsteadOfStored() throws Exception {
    long recordId = record();
    queuePending(recordId);
    when(ai.analyze(notNull()))
        .thenReturn(
            new NextActivityAnalyzeResponse(
                recordId,
                "HARD",
                Arrays.asList(
                    new NextActivityAnalyzeResponse.Aspect("TIME", "NEGATIVE", "PREFER_SHORTER"),
                    null)));

    service.analyzeOne(recordId);

    var row =
        jdbc.queryForMap(
            "SELECT status, attempts, reported_difficulty, aspects"
                + " FROM activity_record_feedback_analysis WHERE record_id=?",
            recordId);
    assertThat(row.get("status")).isEqualTo("PENDING");
    assertThat(row.get("attempts")).isEqualTo(1);
    assertThat(row.get("reported_difficulty")).isNull();
    assertThat(row.get("aspects")).isNull();
  }

  @Test
  void aFailedCallLeavesTheRowPendingAndPushesBackTheRetryTime() throws Exception {
    long recordId = record();
    queuePending(recordId);
    when(ai.analyze(notNull()))
        .thenThrow(new NextActivityAiException(NextActivityAiException.Reason.UNAVAILABLE));

    service.analyzeOne(recordId);

    var row =
        jdbc.queryForMap(
            "SELECT status, attempts, next_attempt_at FROM activity_record_feedback_analysis"
                + " WHERE record_id=?",
            recordId);
    assertThat(row.get("status")).isEqualTo("PENDING");
    assertThat(row.get("attempts")).isEqualTo(1);
    assertThat(((java.sql.Timestamp) row.get("next_attempt_at")).toInstant())
        .isAfter(Instant.now());
  }

  // API-50 soft-deletes (sets deletedAt) rather than removing the row or cascading the pending
  // analysis away; a deleted record's retained feedback must never reach the AI.
  @Test
  void aSoftDeletedRecordDiscardsThePendingRowWithoutCallingTheAi() throws Exception {
    long recordId = record();
    queuePending(recordId);
    jdbc.update(
        "WITH upd AS (UPDATE activity_records SET deleted_at=now()"
            + " WHERE activity_record_id=? RETURNING deleted_at)"
            + " INSERT INTO activity_record_deletions(record_id,deleted_at,growth_action,"
            + "growth_before,growth_after,response_payload)"
            + " SELECT ?,deleted_at,'NONE','{}'::jsonb,'{}'::jsonb,'{}'::jsonb FROM upd",
        recordId,
        recordId);

    service.analyzeOne(recordId);

    verifyNoInteractions(ai);
    assertThat(
            jdbc.queryForObject(
                "SELECT count(*) FROM activity_record_feedback_analysis WHERE record_id=?",
                Integer.class,
                recordId))
        .isZero();
  }

  private void queuePending(long recordId) {
    jdbc.update(
        "INSERT INTO activity_record_feedback_analysis(record_id, status, attempts,"
            + " next_attempt_at) VALUES (?, 'PENDING', 0, now())",
        recordId);
  }

  private long record() throws Exception {
    long owner = resultLogin();
    long hobby =
        jdbc.queryForObject(
            "INSERT INTO hobbies(hobby_code,hobby_name,is_supported,indoor_outdoor,thumbnail_url)"
                + " VALUES(?,'TEST ONLY nextactivity hobby',true,'OUTDOOR',"
                + "'https://example.invalid/nextactivity-hobby.png') RETURNING hobby_id",
            Long.class,
            "na-test-" + UUID.randomUUID());
    long stage =
        jdbc.queryForObject(
            "INSERT INTO hobby_stages(hobby_id,stage_number,stage_name) VALUES(?,0,'TEST ONLY"
                + " nextactivity') RETURNING hobby_stage_id",
            Long.class,
            hobby);
    long activity =
        jdbc.queryForObject(
            "INSERT INTO activities(hobby_stage_id,activity_code,activity_name,review_status,"
                + "expected_total_minutes) VALUES(?,?,'TEST ONLY nextactivity activity',"
                + "'PUBLISHED',40) RETURNING activity_id",
            Long.class,
            stage,
            "nextactivity-test-" + UUID.randomUUID());
    long tree =
        jdbc.queryForObject(
            "INSERT INTO user_hobbies(user_id,hobby_id) VALUES(?,?) RETURNING user_hobby_id",
            Long.class,
            owner,
            hobby);
    return jdbc.queryForObject(
        "INSERT INTO activity_records(user_hobby_id,activity_id,activity_status,"
            + "satisfaction,perceived_difficulty,feedback_memo,finished_at)"
            + " VALUES(?,?,'COMPLETED',4,'APPROPRIATE','TEST ONLY memo',now())"
            + " RETURNING activity_record_id",
        Long.class,
        tree,
        activity);
  }

  private long resultLogin() throws Exception {
    return result(login()).path("userId").asLong();
  }

  @Override
  protected void cleanupSeededHobbies(long userId) {
    jdbc.update(
        "DELETE FROM user_hobbies WHERE hobby_id IN"
            + " (SELECT hobby_id FROM hobbies WHERE hobby_code LIKE 'na-test-%')");
    jdbc.update(
        "DELETE FROM activities WHERE hobby_stage_id IN"
            + " (SELECT hs.hobby_stage_id FROM hobby_stages hs JOIN hobbies h"
            + " ON h.hobby_id=hs.hobby_id WHERE h.hobby_code LIKE 'na-test-%')");
    jdbc.update(
        "DELETE FROM hobby_stages WHERE hobby_id IN"
            + " (SELECT hobby_id FROM hobbies WHERE hobby_code LIKE 'na-test-%')");
    jdbc.update("DELETE FROM hobbies WHERE hobby_code LIKE 'na-test-%'");
    super.cleanupSeededHobbies(userId);
  }
}
