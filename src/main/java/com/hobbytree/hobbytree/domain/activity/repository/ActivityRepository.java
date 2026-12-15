package com.hobbytree.hobbytree.domain.activity.repository;

import com.hobbytree.hobbytree.domain.activity.entity.Activity;
import jakarta.persistence.LockModeType;
import java.util.Collection;
import java.util.List;
import java.util.Optional;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface ActivityRepository extends JpaRepository<Activity, Long> {
  @Query(
      """
      SELECT a FROM Activity a
      JOIN FETCH a.hobbyStage hs JOIN FETCH hs.hobby h
      WHERE a.activityId = :activityId AND h.isSupported = true
        AND a.reviewStatus = com.hobbytree.hobbytree.domain.activity.entity.ReviewStatus.PUBLISHED
      """)
  Optional<Activity> findPublicDetail(@Param("activityId") Long activityId);

  /** Uses keyset filtering and at most one saved row per requesting user/activity. */
  @Query(
      """
      SELECT a.activityId AS activityId, a.displayOrder AS displayOrder,
             a.activityName AS title, a.thumbnailUrl AS thumbnailUrl,
             a.expectedTotalMinutes AS durationMinutes, a.estimatedCostMin AS estimatedCost,
             a.difficulty AS difficulty,
             CASE WHEN s.id.userId IS NOT NULL THEN TRUE ELSE FALSE END AS saved
      FROM Activity a
      LEFT JOIN SavedActivity s ON s.activity = a AND s.id.userId = :userId
      WHERE a.hobbyStage.hobbyStageId = :stageId
        AND a.reviewStatus = com.hobbytree.hobbytree.domain.activity.entity.ReviewStatus.PUBLISHED
        AND (:hasAfter = false
          OR (:afterOrder IS NULL AND a.displayOrder IS NULL AND a.activityId > :afterId)
          OR (:afterOrder IS NOT NULL AND (a.displayOrder IS NULL
            OR a.displayOrder > :afterOrder
            OR (a.displayOrder = :afterOrder AND a.activityId > :afterId))))
      ORDER BY a.displayOrder ASC NULLS LAST, a.activityId ASC
      """)
  List<StageItem> findPublishedStagePage(
      @Param("stageId") Long stageId,
      @Param("userId") Long userId,
      @Param("hasAfter") boolean hasAfter,
      @Param("afterOrder") Integer afterOrder,
      @Param("afterId") long afterId,
      Pageable limit);

  interface StageItem {
    Long getActivityId();

    Integer getDisplayOrder();

    String getTitle();

    String getThumbnailUrl();

    Integer getDurationMinutes();

    Integer getEstimatedCost();

    String getDifficulty();

    boolean getSaved();
  }

  @Lock(LockModeType.PESSIMISTIC_READ)
  @Query("select a from Activity a where a.activityId = :activityId")
  Optional<Activity> findForSaving(@Param("activityId") Long activityId);

  // #388: published activities in every stage the tree has already unlocked, for the
  // next-activity AI's candidate list. Mirrors ActivityRecordStartService.start()'s own
  // startability check (steps exist; every step has a title, an instruction and is required) -
  // a candidate that would fail to start there must not be offered here either. Blank is judged
  // by regex, not trim(): Postgres's trim() strips only the space character, so a tab- or
  // newline-only value would pass it while still being Java's String.isBlank(). \\s (not \s) is
  // deliberate - this literal lives in a text block, where \s alone is Java's own escape for a
  // single space character and would silently swallow the backslash before it reaches Postgres.
  @Query(
      value =
          """
          SELECT a.activity_id AS "activityId", hs.hobby_stage_id AS "stageId",
                 hs.stage_number AS "stageNumber", a.activity_name AS "title",
                 a.expected_total_minutes AS "durationMinutes", a.category AS "category"
          FROM activities a JOIN hobby_stages hs ON hs.hobby_stage_id = a.hobby_stage_id
          JOIN hobbies h ON h.hobby_id = hs.hobby_id
          WHERE hs.hobby_id = :hobbyId AND hs.stage_number <= :maxStageNumber
            AND h.is_supported = true
            AND a.review_status = 'PUBLISHED'
            AND a.activity_name !~ '^\\s*$'
            AND EXISTS (SELECT 1 FROM activity_steps s WHERE s.activity_id = a.activity_id)
            AND NOT EXISTS (
              SELECT 1 FROM activity_steps s WHERE s.activity_id = a.activity_id
                AND (s.title IS NULL OR s.title ~ '^\\s*$' OR s.is_required IS NOT TRUE
                     OR s.instruction ~ '^\\s*$'))
          ORDER BY hs.stage_number ASC, a.activity_id ASC
          """,
      nativeQuery = true)
  List<CandidateItem> findCandidatesUpToStage(
      @Param("hobbyId") Long hobbyId, @Param("maxStageNumber") short maxStageNumber);

  interface CandidateItem {
    Long getActivityId();

    Long getStageId();

    short getStageNumber();

    String getTitle();

    Integer getDurationMinutes();

    String getCategory();
  }

  // API-16's "입문 활동 기준 요약값": the published activity in each hobby's stage 0
  // (lowest activityId wins per hobby, picked in HobbyService). Ordering here, not a
  // GROUP BY, because an activity has no single "first" column to aggregate on besides
  // its own id.
  // JOIN FETCH hobbyStage/hobby: HobbyService reads a.getHobbyStage().getHobby() right after
  // this call returns. Without fetching them here, that's an extra per-row SELECT even with
  // open-in-view on, and a LazyInitializationException under the ec2 profile's
  // open-in-view:false if it ever runs outside a transaction.
  @Query(
      """
      SELECT a FROM Activity a
      JOIN FETCH a.hobbyStage hs
      JOIN FETCH hs.hobby
      WHERE hs.hobby.hobbyId IN :hobbyIds
        AND hs.stageNumber = 0
        AND a.reviewStatus = com.hobbytree.hobbytree.domain.activity.entity.ReviewStatus.PUBLISHED
      ORDER BY a.activityId ASC
      """)
  List<Activity> findIntroActivityCandidates(@Param("hobbyIds") Collection<Long> hobbyIds);
}
