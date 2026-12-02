package com.hobbytree.hobbytree.domain.nextactivity.repository;

import com.hobbytree.hobbytree.domain.nextactivity.entity.ActivityRecordFeedbackAnalysis;
import com.hobbytree.hobbytree.domain.nextactivity.entity.ActivityRecordFeedbackAnalysis.Status;
import java.time.Instant;
import java.util.Collection;
import java.util.List;
import org.springframework.data.jpa.repository.JpaRepository;

public interface ActivityRecordFeedbackAnalysisRepository
    extends JpaRepository<ActivityRecordFeedbackAnalysis, Long> {

  // Bounded batch per scheduler run; a run that empties the backlog catches up on the next tick.
  List<ActivityRecordFeedbackAnalysis>
      findTop50ByStatusAndNextAttemptAtLessThanEqualOrderByNextAttemptAtAsc(
          Status status, Instant now);

  List<ActivityRecordFeedbackAnalysis> findByRecordIdInAndStatus(
      Collection<Long> recordIds, Status status);
}
