package com.hobbytree.hobbytree.domain.nextactivity.entity;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.EnumType;
import jakarta.persistence.Enumerated;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import java.time.Instant;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import org.hibernate.annotations.ColumnDefault;
import org.hibernate.annotations.CreationTimestamp;
import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.annotations.SourceType;
import org.hibernate.type.SqlTypes;

@Entity
@Table(name = "activity_record_feedback_analysis")
@Getter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class ActivityRecordFeedbackAnalysis {

  public static ActivityRecordFeedbackAnalysis pending(Long recordId, Instant nextAttemptAt) {
    var analysis = new ActivityRecordFeedbackAnalysis();
    analysis.recordId = recordId;
    analysis.status = Status.PENDING;
    analysis.attempts = 0;
    analysis.nextAttemptAt = nextAttemptAt;
    return analysis;
  }

  @Id
  @Column(name = "record_id", nullable = false)
  private Long recordId;

  @Enumerated(EnumType.STRING)
  @JdbcTypeCode(SqlTypes.VARCHAR)
  @Column(name = "status", nullable = false, length = 20)
  private Status status;

  @Column(name = "attempts", nullable = false)
  private Integer attempts;

  @Column(name = "next_attempt_at", nullable = false)
  private Instant nextAttemptAt;

  @Column(name = "reported_difficulty", length = 20)
  private String reportedDifficulty;

  @JdbcTypeCode(SqlTypes.JSON)
  @Column(name = "aspects", columnDefinition = "jsonb")
  private String aspects;

  @Column(name = "analyzed_at")
  private Instant analyzedAt;

  @ColumnDefault("now()")
  @CreationTimestamp(source = SourceType.DB)
  @Column(name = "created_at", nullable = false)
  private Instant createdAt;

  public void analyzed(String reportedDifficulty, String aspectsJson, Instant now) {
    this.status = Status.ANALYZED;
    this.reportedDifficulty = reportedDifficulty;
    this.aspects = aspectsJson;
    this.analyzedAt = now;
  }

  public void retryAfter(Instant nextAttemptAt) {
    this.nextAttemptAt = nextAttemptAt;
  }

  /** Each committed claim has a new generation, fencing out a late previous executor. */
  public int claimUntil(Instant expiresAt) {
    this.attempts = Math.incrementExact(this.attempts);
    this.nextAttemptAt = expiresAt;
    return this.attempts;
  }

  public enum Status {
    PENDING,
    ANALYZED
  }
}
