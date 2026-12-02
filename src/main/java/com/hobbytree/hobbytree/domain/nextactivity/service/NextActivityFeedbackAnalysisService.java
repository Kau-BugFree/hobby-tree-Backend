package com.hobbytree.hobbytree.domain.nextactivity.service;

import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAiClient;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAiException;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAnalyzeRequest;
import com.hobbytree.hobbytree.domain.tree.repository.ActivityRecordRepository;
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
  private final ActivityRecordRepository records;
  private final NextActivityAiClient aiClient;
  private final ActivityRecordFeedbackAnalysisWriter writer;

  @Transactional(propagation = Propagation.NEVER)
  public void analyzeOne(Long recordId) {
    var record = records.findById(recordId).orElse(null);
    if (record == null) return;
    // API-50 soft-deletes (sets deletedAt); it does not remove the row or cascade the pending
    // analysis row away. A deleted record's feedback must never reach the AI, and there is
    // nothing left to retry for it.
    if (record.getDeletedAt() != null) {
      writer.discardPending(recordId);
      return;
    }
    var request =
        new NextActivityAnalyzeRequest(
            recordId,
            record.getActivityStatus().name(),
            record.getSatisfaction() == null ? null : record.getSatisfaction().intValue(),
            record.getPerceivedDifficulty(),
            record.getFeedbackMemo(),
            record.getNotDoneReason());
    try {
      var response = aiClient.analyze(request);
      // A null element here would otherwise be stored as ANALYZED (terminal - the scheduler
      // never retries it) and then blow up every later next-activities read for this tree, since
      // NextActivityRecommendationService.aspects() rejects a null element via List.of().
      if (response.aspects() != null && response.aspects().stream().anyMatch(a -> a == null))
        throw new NextActivityAiException(NextActivityAiException.Reason.BAD_RESPONSE);
      writer.markAnalyzed(recordId, response);
    } catch (NextActivityAiException e) {
      log.warn(
          "Next-activity feedback analysis failed; will retry: recordId={}, reason={}",
          recordId,
          e.reason());
      writer.scheduleRetry(recordId);
    }
  }
}
