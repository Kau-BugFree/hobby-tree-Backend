package com.hobbytree.hobbytree.domain.nextactivity.service;

import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAiClient;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAiException;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

/**
 * Calls the next-activity AI for one queued record. The call itself never runs inside a transaction
 * - an AI outage must not hold a DB connection or lock for the duration of a timeout.
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class NextActivityFeedbackAnalysisService {
  private final NextActivityAiClient aiClient;
  private final ActivityRecordFeedbackAnalysisWriter writer;

  @Transactional(propagation = Propagation.NEVER)
  public void analyzeOne(Long recordId) {
    var claim = writer.prepare(recordId);
    if (claim == null) return;
    try {
      var response = aiClient.analyze(claim.request());
      // A null element here would otherwise be stored as ANALYZED (terminal - the scheduler
      // never retries it) and then blow up every later next-activities read for this tree, since
      // NextActivityRecommendationService.aspects() rejects a null element via List.of().
      if (response.aspects() != null && response.aspects().stream().anyMatch(a -> a == null))
        throw new NextActivityAiException(NextActivityAiException.Reason.BAD_RESPONSE);
      writer.markAnalyzed(recordId, claim.generation(), response);
    } catch (NextActivityAiException e) {
      log.warn(
          "Next-activity feedback analysis failed; will retry: recordId={}, reason={}",
          recordId,
          e.reason());
      writer.scheduleRetry(recordId, claim.generation());
    }
  }
}
