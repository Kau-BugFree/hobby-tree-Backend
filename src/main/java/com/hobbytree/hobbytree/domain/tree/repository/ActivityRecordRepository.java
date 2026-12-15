package com.hobbytree.hobbytree.domain.tree.repository;

import com.hobbytree.hobbytree.domain.tree.entity.ActivityRecord;
import jakarta.persistence.LockModeType;
import java.time.Instant;
import java.util.Collection;
import java.util.List;
import java.util.Optional;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface ActivityRecordRepository extends JpaRepository<ActivityRecord, Long> {
  @Lock(LockModeType.PESSIMISTIC_WRITE)
  @Query("SELECT ar FROM ActivityRecord ar WHERE ar.activityRecordId = :recordId")
  Optional<ActivityRecord> findForFeedbackAnalysis(@Param("recordId") Long recordId);

  @Query(
      """
      SELECT ar FROM ActivityRecord ar JOIN FETCH ar.activity
      WHERE ar.userHobby.userHobbyId = :treeId
        AND ar.activityStatus = com.hobbytree.hobbytree.domain.tree.entity.ActivityStatus.IN_PROGRESS
        AND ar.deletedAt IS NULL
      ORDER BY ar.updatedAt DESC, ar.activityRecordId DESC
      """)
  List<ActivityRecord> findCurrentActivity(@Param("treeId") Long treeId, Pageable pageable);

  @Query(
      "SELECT MAX(ar.updatedAt) FROM ActivityRecord ar WHERE ar.userHobby.userHobbyId = :treeId AND ar.deletedAt IS NULL")
  Optional<Instant> findLastActivityAt(@Param("treeId") Long treeId);

  Optional<ActivityRecord>
      findFirstByUserHobby_UserHobbyIdAndActivity_ActivityIdAndDeletedAtIsNullOrderByActivityRecordIdDesc(
          Long userHobbyId, Long activityId);

  // Reservation replay may identify its historical completed record without restoring it.
  Optional<ActivityRecord>
      findFirstByUserHobby_UserHobbyIdAndActivity_ActivityIdAndActivityStatusOrderByActivityRecordIdDesc(
          Long userHobbyId,
          Long activityId,
          com.hobbytree.hobbytree.domain.tree.entity.ActivityStatus status);

  boolean existsByUserHobby_UserHobbyIdAndActivity_ActivityIdAndGrowthCountedTrue(
      Long userHobbyId, Long activityId);

  @Lock(LockModeType.PESSIMISTIC_WRITE)
  @Query(
      "SELECT ar FROM ActivityRecord ar WHERE ar.userHobby.userHobbyId=:treeId AND ar.activityStatus=com.hobbytree.hobbytree.domain.tree.entity.ActivityStatus.IN_PROGRESS AND ar.deletedAt IS NULL")
  Optional<ActivityRecord> findInProgressForStart(@Param("treeId") Long treeId);

  // #388: API-50 deletions drop out from :deletedAt IS NULL immediately - the next-activity AI
  // profile call must never see a deleted record's feedback again.
  @Query(
      "SELECT ar.activityRecordId AS recordId, ar.finishedAt AS finishedAt,"
          + " ar.activity.category AS category FROM ActivityRecord ar"
          + " WHERE ar.userHobby.userHobbyId = :treeId AND ar.deletedAt IS NULL"
          + " AND ar.activityStatus <> com.hobbytree.hobbytree.domain.tree.entity.ActivityStatus.IN_PROGRESS")
  List<FinishedRecord> findFinishedNotDeletedForProfile(@Param("treeId") Long treeId);

  // #497: what the next-activity AI must not offer again as new. PARTIAL/NOT_DONE stay
  // recommendable, and an API-50 deletion makes the activity new again.
  @Query(
      "SELECT DISTINCT ar.activity.activityId FROM ActivityRecord ar"
          + " WHERE ar.userHobby.userHobbyId = :treeId AND ar.deletedAt IS NULL"
          + " AND ar.activityStatus = com.hobbytree.hobbytree.domain.tree.entity.ActivityStatus.COMPLETED"
          + " ORDER BY ar.activity.activityId")
  List<Long> findCompletedActivityIds(@Param("treeId") Long treeId);

  interface FinishedRecord {
    Long getRecordId();

    Instant getFinishedAt();

    String getCategory();
  }

  // Scalar projection, not the entity - safe to read after the query's own transaction closes
  // (ar.activity.hobbyStage is otherwise lazy, which open-in-view:false would reject).
  @Query(
      """
      SELECT ar.activity.activityId AS activityId, ar.activity.hobbyStage.hobbyStageId AS stageId,
             ar.activity.hobbyStage.stageNumber AS stageNumber, ar.activity.activityName AS title,
             ar.activity.expectedTotalMinutes AS durationMinutes
      FROM ActivityRecord ar
      WHERE ar.userHobby.userHobbyId = :treeId
        AND ar.activityStatus = com.hobbytree.hobbytree.domain.tree.entity.ActivityStatus.IN_PROGRESS
        AND ar.deletedAt IS NULL
      """)
  Optional<InProgressItem> findInProgressItemForNextActivities(@Param("treeId") Long treeId);

  interface InProgressItem {
    Long getActivityId();

    Long getStageId();

    short getStageNumber();

    String getTitle();

    Integer getDurationMinutes();
  }

  @Query(
      """
      SELECT uh.userHobbyId AS userHobbyId,
             COUNT(g) AS totalCount,
             SUM(CASE WHEN COALESCE(g.progressStageNumber,g.creditedStageNumber) = uh.currentStageNumber THEN 1 ELSE 0 END)
                 AS currentStageCount
      FROM ActivityGrowthContribution g JOIN g.userHobby uh
      WHERE uh.userHobbyId IN :treeIds
      GROUP BY uh.userHobbyId
      """)
  List<GrowthCounts> countGrowthByTreeIds(@Param("treeIds") Collection<Long> treeIds);

  interface GrowthCounts {
    Long getUserHobbyId();

    long getTotalCount();

    long getCurrentStageCount();
  }
}
