package com.hobbytree.hobbytree.domain.nextactivity.service;

import com.hobbytree.hobbytree.domain.nextactivity.config.NextActivityFeedbackAnalysisProperties;
import com.hobbytree.hobbytree.domain.nextactivity.repository.ActivityRecordFeedbackAnalysisRepository;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Slf4j
@Component
@RequiredArgsConstructor
public class NextActivityFeedbackAnalysisScheduler {
  private final ActivityRecordFeedbackAnalysisRepository analyses;
  private final NextActivityFeedbackAnalysisService service;
  private final NextActivityFeedbackAnalysisProperties properties;

  @Scheduled(
      fixedDelayString = "${next-activity.feedback-analysis.poll-delay-ms:1000}",
      scheduler = "nextActivityFeedbackTaskScheduler")
  public void analyzePending() {
    // Fetch IDs only, then claim immediately before each call. Do not pre-claim a queued batch:
    // slow preceding requests must not consume another record's lease before its HTTP call.
    for (Long recordId : analyses.findDueRecordIds(properties.batchSize())) {
      if (Thread.currentThread().isInterrupted()) return;
      try {
        service.analyzeOne(recordId);
      } catch (RuntimeException e) {
        log.error("Unexpected failure analyzing record feedback: recordId={}", recordId, e);
      }
    }
  }
}
