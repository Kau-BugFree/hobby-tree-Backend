package com.hobbytree.hobbytree.domain.nextactivity.service;

import com.hobbytree.hobbytree.domain.nextactivity.entity.ActivityRecordFeedbackAnalysis;
import com.hobbytree.hobbytree.domain.nextactivity.entity.ActivityRecordFeedbackAnalysis.Status;
import com.hobbytree.hobbytree.domain.nextactivity.repository.ActivityRecordFeedbackAnalysisRepository;
import java.time.Clock;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

// #388: completion must not wait on the AI, so this picks up what ActivityRecordCompletionService
// queued. Runs every minute - unlike the once-daily cleanup schedulers, a user revisiting their
// tree soon after finishing an activity benefits from this landing quickly, not at 4am UTC.
@Slf4j
@Component
@RequiredArgsConstructor
public class NextActivityFeedbackAnalysisScheduler {
  private final ActivityRecordFeedbackAnalysisRepository analyses;
  private final NextActivityFeedbackAnalysisService service;
  private final Clock clock;

  // Externalized so tests can push this far out and deterministically avoid a stray tick
  // racing their own assertions on a row they just queued.
  @Scheduled(fixedDelayString = "${next-activity.feedback-analysis.interval-ms:60000}")
  public void analyzePending() {
    var due =
        analyses.findTop50ByStatusAndNextAttemptAtLessThanEqualOrderByNextAttemptAtAsc(
            Status.PENDING, clock.instant());
    for (ActivityRecordFeedbackAnalysis analysis : due) {
      try {
        service.analyzeOne(analysis.getRecordId());
      } catch (RuntimeException e) {
        log.error(
            "Unexpected failure analyzing record feedback: recordId={}", analysis.getRecordId(), e);
      }
    }
  }
}
