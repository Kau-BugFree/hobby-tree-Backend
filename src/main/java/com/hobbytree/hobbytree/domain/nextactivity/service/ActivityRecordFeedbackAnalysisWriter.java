package com.hobbytree.hobbytree.domain.nextactivity.service;

import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAnalyzeResponse;
import com.hobbytree.hobbytree.domain.nextactivity.repository.ActivityRecordFeedbackAnalysisRepository;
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
  private final ObjectMapper mapper;
  private final Clock clock;

  @Transactional
  public void markAnalyzed(Long recordId, NextActivityAnalyzeResponse response) {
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

  @Transactional
  public void discardPending(Long recordId) {
    // findById-then-delete: deleteById throws if another caller already removed the row.
    analyses.findById(recordId).ifPresent(analyses::delete);
  }
}
