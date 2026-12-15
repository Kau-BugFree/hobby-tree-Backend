package com.hobbytree.hobbytree.domain.nextactivity;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.Mockito.*;

import com.hobbytree.hobbytree.domain.nextactivity.config.NextActivityFeedbackAnalysisProperties;
import com.hobbytree.hobbytree.domain.nextactivity.repository.ActivityRecordFeedbackAnalysisRepository;
import com.hobbytree.hobbytree.domain.nextactivity.service.NextActivityFeedbackAnalysisScheduler;
import com.hobbytree.hobbytree.domain.nextactivity.service.NextActivityFeedbackAnalysisService;
import java.util.List;
import org.junit.jupiter.api.Test;

class NextActivityFeedbackAnalysisSchedulerTests {
  private final ActivityRecordFeedbackAnalysisRepository analyses =
      mock(ActivityRecordFeedbackAnalysisRepository.class);
  private final NextActivityFeedbackAnalysisService service =
      mock(NextActivityFeedbackAnalysisService.class);
  private final NextActivityFeedbackAnalysisScheduler scheduler =
      new NextActivityFeedbackAnalysisScheduler(
          analyses, service, new NextActivityFeedbackAnalysisProperties(2, 1000));

  @Test
  void anUnexpectedRecordFailureDoesNotAbandonTheOtherDueRecords() {
    when(analyses.findDueRecordIds(2)).thenReturn(List.of(11L, 12L));
    doThrow(new IllegalStateException("TEST ONLY worker failure")).when(service).analyzeOne(11L);
    scheduler.analyzePending();
    var order = inOrder(service);
    order.verify(service).analyzeOne(11L);
    order.verify(service).analyzeOne(12L);
    verifyNoMoreInteractions(service);
  }

  @Test
  void interruptionPreservesUnstartedWorkForTheNextExecutor() {
    when(analyses.findDueRecordIds(2)).thenReturn(List.of(11L, 12L));
    doAnswer(
            invocation -> {
              Thread.currentThread().interrupt();
              return null;
            })
        .when(service)
        .analyzeOne(11L);
    try {
      scheduler.analyzePending();
      assertThat(Thread.currentThread().isInterrupted()).isTrue();
      verify(service).analyzeOne(11L);
      verify(service, never()).analyzeOne(12L);
    } finally {
      Thread.interrupted();
    }
  }

  @Test
  void anEmptyQueueMakesNoAiAttempt() {
    when(analyses.findDueRecordIds(2)).thenReturn(List.of());
    scheduler.analyzePending();
    verifyNoInteractions(service);
  }
}
