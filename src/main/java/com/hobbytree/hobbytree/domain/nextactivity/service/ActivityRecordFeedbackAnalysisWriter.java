package com.hobbytree.hobbytree.domain.nextactivity.service;

import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAnalyzeRequest;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAnalyzeResponse;
import com.hobbytree.hobbytree.domain.nextactivity.entity.ActivityRecordFeedbackAnalysis.Status;
import com.hobbytree.hobbytree.domain.nextactivity.repository.ActivityRecordFeedbackAnalysisRepository;
import com.hobbytree.hobbytree.domain.tree.repository.ActivityRecordRepository;
import java.time.Clock;
import lombok.RequiredArgsConstructor;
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
  private final Clock clock;

  // This short transaction is the analysis-start boundary. If deletion wins the record lock,
  // no request is prepared. If preparation wins, deletion does not wait for the HTTP call;
  // any later result/retry is discarded. Do not move the network call into this transaction.
  @Transactional
  public NextActivityAnalyzeRequest prepare(Long recordId) {
    var record = records.findForFeedbackAnalysis(recordId).orElse(null);
    if (record == null || record.getDeletedAt() != null) {
      analyses.discardForRecord(recordId);
      return null;
    }
    var analysis = analyses.findById(recordId).orElse(null);
    if (analysis == null || analysis.getStatus() != Status.PENDING) return null;
    return new NextActivityAnalyzeRequest(
        recordId,
        record.getActivityStatus().name(),
        record.getSatisfaction() == null ? null : record.getSatisfaction().intValue(),
        record.getPerceivedDifficulty(),
        record.getFeedbackMemo(),
        record.getNotDoneReason());
  }

  private boolean discardIfDeleted(Long recordId) {
    var record = records.findForFeedbackAnalysis(recordId).orElse(null);
    if (record != null && record.getDeletedAt() == null) return false;
    analyses.discardForRecord(recordId);
    return true;
  }

  @Transactional
  public void markAnalyzed(Long recordId, NextActivityAnalyzeResponse response) {
    if (discardIfDeleted(recordId)) return;
    analyses
        .findById(recordId)
        .ifPresent(
            analysis ->
                analysis.analyzed(
                    response.reportedDifficulty(),
                    mapper.writeValueAsString(response.aspects()),
                    clock.instant()));
  }

  @Transactional
  public void scheduleRetry(Long recordId) {
    if (discardIfDeleted(recordId)) return;
    analyses
        .findById(recordId)
        .ifPresent(
            analysis -> {
              // Capped exponential backoff; a record with no feedback-sensitive deadline can
              // simply wait out a longer AI outage instead of hammering it every tick.
              long backoffSeconds = Math.min(3600, 30L << Math.min(analysis.getAttempts(), 6));
              analysis.retryAfter(clock.instant().plusSeconds(backoffSeconds));
            });
  }
}
