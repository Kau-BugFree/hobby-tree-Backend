package com.hobbytree.hobbytree.domain.nextactivity.service;

import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAnalyzeRequest;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAnalyzeResponse;
import com.hobbytree.hobbytree.domain.nextactivity.entity.ActivityRecordFeedbackAnalysis.Status;
import com.hobbytree.hobbytree.domain.nextactivity.repository.ActivityRecordFeedbackAnalysisRepository;
import com.hobbytree.hobbytree.domain.tree.repository.ActivityRecordRepository;
import java.sql.Timestamp;
import java.time.Instant;
import lombok.RequiredArgsConstructor;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.ObjectMapper;

/**
 * Isolated from {@link NextActivityFeedbackAnalysisService} so its writes run in their own short
 * transactions - the AI call itself must never run inside one (see that class's NEVER propagation),
 * and a method here would silently skip its own @Transactional via self-invocation if it lived on
 * the same bean.
 */
@Component
@RequiredArgsConstructor
class ActivityRecordFeedbackAnalysisWriter {
  private final ActivityRecordFeedbackAnalysisRepository analyses;
  private final ActivityRecordRepository records;
  private final ObjectMapper mapper;
  private final JdbcTemplate jdbc;

  // Greater than the supported maximum HTTP request timeout (120s), plus cleanup margin.
  private static final long LEASE_SECONDS = 150;

  record Claim(NextActivityAnalyzeRequest request, int generation) {}

  private Instant databaseNow() {
    // Database time prevents clock skew between application instances from stealing a live lease.
    return jdbc.queryForObject("SELECT clock_timestamp()", Timestamp.class).toInstant();
  }

  // This short transaction is the analysis-start boundary. If deletion wins the record lock,
  // no request is prepared. If preparation wins, deletion does not wait for the HTTP call;
  // any later result/retry is discarded. Do not move the network call into this transaction.
  @Transactional
  public Claim prepare(Long recordId) {
    var record = records.findForFeedbackAnalysis(recordId).orElse(null);
    if (record == null || record.getDeletedAt() != null) {
      analyses.discardForRecord(recordId);
      return null;
    }
    var analysis = analyses.findById(recordId).orElse(null);
    var now = databaseNow();
    if (analysis == null
        || analysis.getStatus() != Status.PENDING
        || analysis.getNextAttemptAt().isAfter(now)) return null;
    int generation = analysis.claimUntil(now.plusSeconds(LEASE_SECONDS));
    return new Claim(
        new NextActivityAnalyzeRequest(
            recordId,
            record.getActivityStatus().name(),
            record.getSatisfaction() == null ? null : record.getSatisfaction().intValue(),
            record.getPerceivedDifficulty(),
            record.getFeedbackMemo(),
            record.getNotDoneReason()),
        generation);
  }

  private boolean discardIfDeleted(Long recordId) {
    var record = records.findForFeedbackAnalysis(recordId).orElse(null);
    if (record != null && record.getDeletedAt() == null) return false;
    analyses.discardForRecord(recordId);
    return true;
  }

  @Transactional
  public void markAnalyzed(Long recordId, int generation, NextActivityAnalyzeResponse response) {
    if (discardIfDeleted(recordId)) return;
    var now = databaseNow();
    analyses
        .findById(recordId)
        .filter(
            a ->
                a.getStatus() == Status.PENDING
                    && a.getAttempts() == generation
                    && a.getNextAttemptAt().isAfter(now))
        .ifPresent(
            analysis ->
                analysis.analyzed(
                    response.reportedDifficulty(),
                    mapper.writeValueAsString(response.aspects()),
                    now));
  }

  @Transactional
  public void scheduleRetry(Long recordId, int generation) {
    if (discardIfDeleted(recordId)) return;
    var now = databaseNow();
    analyses
        .findById(recordId)
        .filter(
            a ->
                a.getStatus() == Status.PENDING
                    && a.getAttempts() == generation
                    && a.getNextAttemptAt().isAfter(now))
        .ifPresent(
            analysis -> {
              // Capped exponential backoff; a record with no feedback-sensitive deadline can
              // simply wait out a longer AI outage instead of hammering it every tick.
              long backoffSeconds = Math.min(3600, 30L << Math.min(analysis.getAttempts() - 1, 6));
              analysis.retryAfter(now.plusSeconds(backoffSeconds));
            });
  }
}
