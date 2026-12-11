package com.hobbytree.hobbytree.domain.nextactivity;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

import com.hobbytree.hobbytree.domain.activity.service.ActivityRecordDeletionService;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAiClient;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAiException;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAnalyzeResponse;
import com.hobbytree.hobbytree.domain.nextactivity.repository.ActivityRecordFeedbackAnalysisRepository;
import com.hobbytree.hobbytree.domain.nextactivity.service.NextActivityFeedbackAnalysisScheduler;
import com.hobbytree.hobbytree.domain.nextactivity.service.NextActivityFeedbackAnalysisService;
import com.hobbytree.hobbytree.support.IntegrationTestSupport;
import java.time.Instant;
import java.util.Arrays;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.transaction.support.TransactionSynchronizationManager;

@EnabledIfEnvironmentVariable(named = "AUTH_INTEGRATION_TEST", matches = "true")
class NextActivityFeedbackAnalysisServiceIntegrationTests extends IntegrationTestSupport {
  @MockitoBean private NextActivityAiClient ai;
  @MockitoBean private NextActivityFeedbackAnalysisScheduler feedbackAnalysisScheduler;
  @Autowired private NextActivityFeedbackAnalysisService service;
  @Autowired private ActivityRecordDeletionService deletion;
  @Autowired private ActivityRecordFeedbackAnalysisRepository analyses;

  @Test
  void simultaneousExecutionsClaimOnlyOneRequest() throws Exception {
    long recordId = record();
    queuePending(recordId);
    var start = new CountDownLatch(1);
    var entered = new CountDownLatch(1);
    var release = new CountDownLatch(1);
    var skipped = new CountDownLatch(5);
    when(ai.analyze(notNull()))
        .thenAnswer(
            invocation -> {
              assertThat(TransactionSynchronizationManager.isActualTransactionActive()).isFalse();
              entered.countDown();
              assertThat(release.await(15, TimeUnit.SECONDS)).isTrue();
              return new NextActivityAnalyzeResponse(recordId, "HARD", List.of());
            });
    try (var executor = Executors.newFixedThreadPool(6)) {
      var futures = new java.util.ArrayList<java.util.concurrent.Future<?>>();
      for (int i = 0; i < 6; i++) {
        futures.add(
            executor.submit(
                () -> {
                  assertThat(start.await(10, TimeUnit.SECONDS)).isTrue();
                  service.analyzeOne(recordId);
                  skipped.countDown();
                  return null;
                }));
      }
      start.countDown();
      try {
        assertThat(entered.await(10, TimeUnit.SECONDS)).isTrue();
        assertThat(skipped.await(5, TimeUnit.SECONDS)).isTrue();
        verify(ai, times(1)).analyze(notNull());
      } finally {
        release.countDown();
      }
      for (var future : futures) future.get(10, TimeUnit.SECONDS);
    }
    verify(ai, times(1)).analyze(notNull());
  }

  @Test
  void aFailedCallCannotRetryUntilItsBackoffExpires() throws Exception {
    long recordId = record();
    queuePending(recordId);
    when(ai.analyze(notNull()))
        .thenThrow(new NextActivityAiException(NextActivityAiException.Reason.UNAVAILABLE))
        .thenReturn(new NextActivityAnalyzeResponse(recordId, "HARD", List.of()));
    service.analyzeOne(recordId);
    service.analyzeOne(recordId);
    verify(ai, times(1)).analyze(notNull());
    expire(recordId);
    service.analyzeOne(recordId);
    verify(ai, times(2)).analyze(notNull());
    assertThat(analysisRow(recordId).get("status")).isEqualTo("ANALYZED");
    assertThat(analysisRow(recordId).get("attempts")).isEqualTo(2);
  }

  @Test
  void anAbandonedClaimRecoversAfterExpiryWithoutChangingTheOriginalRecord() throws Exception {
    long recordId = record();
    queuePending(recordId);
    when(ai.analyze(notNull()))
        .thenThrow(new IllegalStateException("TEST ONLY simulated worker termination"))
        .thenReturn(new NextActivityAnalyzeResponse(recordId, "HARD", List.of()));
    assertThatThrownBy(() -> service.analyzeOne(recordId))
        .isInstanceOf(IllegalStateException.class);
    service.analyzeOne(recordId);
    verify(ai, times(1)).analyze(notNull());
    assertThat(analysisRow(recordId).get("status")).isEqualTo("PENDING");
    assertThat(analyses.findDueRecordIds(50)).doesNotContain(recordId);
    expire(recordId);
    assertThat(analyses.findDueRecordIds(50)).contains(recordId);
    service.analyzeOne(recordId);
    assertThat(analysisRow(recordId).get("status")).isEqualTo("ANALYZED");
    assertThat(analysisRow(recordId).get("attempts")).isEqualTo(2);
    assertThat(
            jdbc.queryForObject(
                "SELECT feedback_memo FROM activity_records WHERE activity_record_id=?",
                String.class,
                recordId))
        .isEqualTo("TEST ONLY memo");
  }

  @Test
  void anExpiredExecutorsSuccessCannotOverwriteTheNewOwnersResult() throws Exception {
    staleOwner(false);
  }

  @Test
  void anExpiredExecutorsFailureCannotRescheduleTheNewOwnersResult() throws Exception {
    staleOwner(true);
  }

  private void staleOwner(boolean fail) throws Exception {
    long recordId = record();
    queuePending(recordId);
    var entered = new CountDownLatch(1);
    var release = new CountDownLatch(1);
    var newEntered = new CountDownLatch(1);
    var newRelease = new CountDownLatch(1);
    var calls = new AtomicInteger();
    when(ai.analyze(notNull()))
        .thenAnswer(
            invocation -> {
              if (calls.incrementAndGet() == 1) {
                entered.countDown();
                assertThat(release.await(15, TimeUnit.SECONDS)).isTrue();
                if (fail)
                  throw new NextActivityAiException(NextActivityAiException.Reason.UNAVAILABLE);
                return new NextActivityAnalyzeResponse(recordId, "OLD", List.of());
              }
              newEntered.countDown();
              assertThat(newRelease.await(15, TimeUnit.SECONDS)).isTrue();
              return new NextActivityAnalyzeResponse(recordId, "NEW", List.of());
            });
    try (var executor = Executors.newFixedThreadPool(2)) {
      var old = executor.submit(() -> service.analyzeOne(recordId));
      try {
        assertThat(entered.await(10, TimeUnit.SECONDS)).isTrue();
        expire(recordId);
        var newer = executor.submit(() -> service.analyzeOne(recordId));
        assertThat(newEntered.await(10, TimeUnit.SECONDS)).isTrue();
        var pending = analysisRow(recordId);
        assertThat(pending.get("status")).isEqualTo("PENDING");
        assertThat(pending.get("attempts")).isEqualTo(2);
        release.countDown();
        old.get(10, TimeUnit.SECONDS);
        // Even while the new owner is still PENDING, an old result/retry cannot mutate its lease.
        assertThat(analysisRow(recordId)).isEqualTo(pending);
        newRelease.countDown();
        newer.get(10, TimeUnit.SECONDS);
      } finally {
        release.countDown();
        newRelease.countDown();
      }
      old.get(10, TimeUnit.SECONDS);
    }
    var row = analysisRow(recordId);
    assertThat(row.get("status")).isEqualTo("ANALYZED");
    assertThat(row.get("reported_difficulty")).isEqualTo("NEW");
    assertThat(row.get("attempts")).isEqualTo(2);
    verify(ai, times(2)).analyze(notNull());
  }

  @Test
  void dueLookupIsBoundedOrderedAndExcludesFutureRetries() throws Exception {
    long original = record();
    var ids = new java.util.ArrayList<Long>();
    ids.add(original);
    for (int i = 0; i < 4; i++) {
      ids.add(
          jdbc.queryForObject(
              "INSERT INTO activity_records(user_hobby_id,activity_id,activity_status,"
                  + "satisfaction,perceived_difficulty,feedback_memo,finished_at)"
                  + " SELECT user_hobby_id,activity_id,activity_status,satisfaction,"
                  + "perceived_difficulty,feedback_memo,finished_at FROM activity_records"
                  + " WHERE activity_record_id=? RETURNING activity_record_id",
              Long.class,
              original));
    }
    for (Long id : ids) {
      queuePending(id);
      jdbc.update(
          "UPDATE activity_record_feedback_analysis SET next_attempt_at="
              + "clock_timestamp()-interval '1 day' WHERE record_id=?",
          id);
    }
    // Give every row the same eligibility time, so ties must use the stable record ID order.
    jdbc.update(
        "UPDATE activity_record_feedback_analysis SET next_attempt_at="
            + "(SELECT next_attempt_at FROM activity_record_feedback_analysis WHERE record_id=?)"
            + " WHERE record_id IN (?,?,?,?,?)",
        original,
        ids.get(0),
        ids.get(1),
        ids.get(2),
        ids.get(3),
        ids.get(4));
    jdbc.update(
        "UPDATE activity_record_feedback_analysis SET next_attempt_at="
            + "clock_timestamp()+interval '1 hour' WHERE record_id=?",
        original);
    assertThat(analyses.findDueRecordIds(2)).containsExactly(ids.get(1), ids.get(2));
    assertThat(analysisRow(ids.get(1)).get("attempts")).isEqualTo(0);
    assertThat(analyses.findDueRecordIds(50)).doesNotContain(original);
  }

  private void expire(long recordId) {
    jdbc.update(
        "UPDATE activity_record_feedback_analysis SET next_attempt_at=clock_timestamp()-interval '1 second' WHERE record_id=?",
        recordId);
  }

  private java.util.Map<String, Object> analysisRow(long recordId) {
    return jdbc.queryForMap(
        "SELECT status, attempts, reported_difficulty, next_attempt_at FROM activity_record_feedback_analysis WHERE record_id=?",
        recordId);
  }

  @Test
  void aResponseAfterLeaseExpiryWithoutAnotherOwnerIsDiscardedAndCanBeRetried() throws Exception {
    long recordId = record();
    queuePending(recordId);
    when(ai.analyze(notNull()))
        .thenAnswer(
            invocation -> {
              expire(recordId);
              return new NextActivityAnalyzeResponse(recordId, "OLD", List.of());
            });
    service.analyzeOne(recordId);
    assertThat(analysisRow(recordId).get("status")).isEqualTo("PENDING");
    assertThat(analysisRow(recordId).get("reported_difficulty")).isNull();
    when(ai.analyze(notNull()))
        .thenReturn(new NextActivityAnalyzeResponse(recordId, "NEW", List.of()));
    service.analyzeOne(recordId);
    assertThat(analysisRow(recordId).get("reported_difficulty")).isEqualTo("NEW");
    assertThat(analysisRow(recordId).get("attempts")).isEqualTo(2);
  }

  @Test
  void deletionCommitsWithoutWaitingForAnInflightSuccessfulAnalysis() throws Exception {
    deleteDuringAnalysis(false);
  }

  @Test
  void deletionCommitsWithoutWaitingForAnInflightFailedAnalysisAndPreventsRetry() throws Exception {
    deleteDuringAnalysis(true);
  }

  private void deleteDuringAnalysis(boolean fail) throws Exception {
    long recordId = record("NOT_DONE");
    queuePending(recordId);
    long owner = owner(recordId);
    var entered = new CountDownLatch(1);
    var release = new CountDownLatch(1);
    when(ai.analyze(notNull()))
        .thenAnswer(
            invocation -> {
              assertThat(TransactionSynchronizationManager.isActualTransactionActive()).isFalse();
              entered.countDown();
              assertThat(release.await(10, TimeUnit.SECONDS)).isTrue();
              if (fail)
                throw new NextActivityAiException(NextActivityAiException.Reason.UNAVAILABLE);
              return new NextActivityAnalyzeResponse(recordId, "HARD", List.of());
            });

    try (var executor = Executors.newFixedThreadPool(2)) {
      var analysis = executor.submit(() -> service.analyzeOne(recordId));
      try {
        assertThat(entered.await(10, TimeUnit.SECONDS)).isTrue();
        var deleted = executor.submit(() -> deletion.delete(owner, recordId));
        var receipt = deleted.get(5, TimeUnit.SECONDS);
        assertNoAnalysis(recordId);
        assertThat(deletion.delete(owner, recordId)).isEqualTo(receipt);
      } finally {
        release.countDown();
      }
      analysis.get(10, TimeUnit.SECONDS);
    }
    assertNoAnalysis(recordId);
    service.analyzeOne(recordId);
    verify(ai, times(1)).analyze(notNull());
    assertThat(
            jdbc.queryForObject(
                "SELECT feedback_memo FROM activity_records WHERE activity_record_id=?",
                String.class,
                recordId))
        .isEqualTo("TEST ONLY memo");
  }

  @Test
  void deletingAlreadyAnalyzedRecordRemovesDerivedAnalysisAndDoesNotSendItAgain() throws Exception {
    long recordId = record("NOT_DONE");
    queuePending(recordId);
    when(ai.analyze(notNull()))
        .thenReturn(new NextActivityAnalyzeResponse(recordId, "HARD", List.of()));
    service.analyzeOne(recordId);
    deletion.delete(owner(recordId), recordId);
    assertNoAnalysis(recordId);
    service.analyzeOne(recordId);
    verify(ai, times(1)).analyze(notNull());
  }

  @Test
  void deletionBeforeAnalysisStartPreventsTheCall() throws Exception {
    long recordId = record("NOT_DONE");
    queuePending(recordId);
    deletion.delete(owner(recordId), recordId);
    service.analyzeOne(recordId);
    assertNoAnalysis(recordId);
    verifyNoInteractions(ai);
  }

  private long owner(long recordId) {
    return jdbc.queryForObject(
        "SELECT uh.user_id FROM user_hobbies uh JOIN activity_records ar"
            + " ON ar.user_hobby_id=uh.user_hobby_id WHERE ar.activity_record_id=?",
        Long.class,
        recordId);
  }

  private void assertNoAnalysis(long recordId) {
    assertThat(
            jdbc.queryForObject(
                "SELECT count(*) FROM activity_record_feedback_analysis WHERE record_id=?",
                Integer.class,
                recordId))
        .isZero();
  }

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
    return record("COMPLETED");
  }

  private long record(String status) throws Exception {
    long owner = resultLogin();
    jdbc.update("UPDATE users SET account_status='ACTIVE' WHERE user_id=?", owner);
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
            + " VALUES(?,?,?,4,'APPROPRIATE','TEST ONLY memo',now())"
            + " RETURNING activity_record_id",
        Long.class,
        tree,
        activity,
        status);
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
