package com.hobbytree.hobbytree.domain.experience.entity;

import com.hobbytree.hobbytree.domain.tree.entity.ActivityRecord;
import com.hobbytree.hobbytree.domain.user.entity.User;
import jakarta.persistence.*;
import java.time.Instant;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import org.hibernate.annotations.Check;
import org.hibernate.annotations.ColumnDefault;
import org.hibernate.annotations.CreationTimestamp;
import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.annotations.OnDelete;
import org.hibernate.annotations.OnDeleteAction;
import org.hibernate.annotations.SourceType;
import org.hibernate.annotations.UpdateTimestamp;
import org.hibernate.type.SqlTypes;

@Entity
@Table(
    name = "experience_reservations",
    uniqueConstraints = {@UniqueConstraint(columnNames = {"session_id", "user_id"})})
@Check(
    constraints =
        "(reservation_status IN ('REQUESTED','REDIRECTED','PENDING_VERIFICATION','CONFIRMED','CANCELLED','ATTENDED')) AND (party_size BETWEEN 1 AND 4) AND (total_amount >= 0) AND (attendance_verified_at IS NULL OR reservation_status='ATTENDED') AND (credited_activity_record_id IS NULL OR attendance_verified_at IS NOT NULL)")
@Getter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class ExperienceReservation {

  // API-37/#369: there is no real external booking provider - the "redirect" is a frontend
  // mock, so there is nothing for a provider to later verify. Every new reservation is
  // CONFIRMED immediately; REQUESTED/REDIRECTED/PENDING_VERIFICATION remain only as historical
  // values for rows created before this decision.
  public static ExperienceReservation of(
      String reservationCode,
      Experience experience,
      Long sessionId,
      User user,
      Long providerId,
      String externalBookingRef,
      Long userHobbyId) {
    ExperienceReservation reservation = new ExperienceReservation();
    reservation.reservationCode = reservationCode;
    reservation.experience = experience;
    reservation.sessionId = sessionId;
    reservation.user = user;
    reservation.providerId = providerId;
    reservation.externalBookingRef = externalBookingRef;
    reservation.userHobbyId = userHobbyId;
    reservation.reservationStatus = ReservationStatus.CONFIRMED;
    return reservation;
  }

  // API-39: creditedActivityRecord stays null when this activity's growth was already counted
  // via another reservation/tree (the column's own uniqueness forbids a second link) - the
  // response's recordId still comes from that other row, just not through this FK.
  public void confirmAttendance(
      Instant verifiedAt, Long creditedUserHobbyId, ActivityRecord creditedActivityRecord) {
    this.reservationStatus = ReservationStatus.ATTENDED;
    this.attendanceVerifiedAt = verifiedAt;
    this.creditedUserHobbyId = creditedUserHobbyId;
    this.creditedActivityRecord = creditedActivityRecord;
  }

  @Id
  @GeneratedValue(strategy = GenerationType.IDENTITY)
  @Column(name = "reservation_id", nullable = false)
  private Long reservationId;

  @Column(name = "reservation_code", nullable = false, length = 60, unique = true)
  private String reservationCode;

  @ManyToOne(fetch = FetchType.LAZY, optional = false)
  @JoinColumn(name = "experience_id", nullable = false)
  private Experience experience;

  // Plain FK, not a @ManyToOne: ExperienceReservationService only ever needs the id back
  // (never traverses to the session's own fields through this entity) - same reasoning as
  // ExperienceSession.experienceId.
  // Nullable only for legacy reservations whose session cannot be identified.
  @Column(name = "session_id", nullable = true)
  private Long sessionId;

  @ManyToOne(fetch = FetchType.LAZY, optional = false)
  @JoinColumn(name = "user_id", nullable = false)
  @OnDelete(action = OnDeleteAction.CASCADE)
  private User user;

  // Denormalized from the experience at creation time, not a live join - see V19's own
  // comment for why the provider-scoped external-reference uniqueness needs this.
  @Column(name = "provider_id", nullable = true)
  private Long providerId;

  // No DB/Java default: of() always sets this explicitly (CONFIRMED), and nothing else in
  // this codebase creates a row without going through that factory.
  @Enumerated(EnumType.STRING)
  @JdbcTypeCode(SqlTypes.VARCHAR)
  @Column(name = "reservation_status", nullable = false, length = 24)
  private ReservationStatus reservationStatus;

  @ColumnDefault("1")
  @Column(name = "party_size", nullable = false)
  private Short partySize = (short) 1;

  @Column(name = "total_amount", nullable = true)
  private Integer totalAmount;

  @Column(name = "payment_method_label", nullable = true, length = 40)
  private String paymentMethodLabel;

  @Column(name = "external_booking_ref", nullable = true, length = 160)
  private String externalBookingRef;

  // Plain FK, not a @ManyToOne - same reasoning as sessionId/providerId above. Set once at
  // creation time only (the hobby link this reservation was made for), never updated.
  @Column(name = "user_hobby_id", nullable = true)
  private Long userHobbyId;

  @Column(name = "attendance_verified_at", nullable = true)
  private Instant attendanceVerifiedAt;

  @OneToOne(fetch = FetchType.LAZY, optional = true)
  @JoinColumn(name = "credited_activity_record_id", nullable = true, unique = true)
  @OnDelete(action = OnDeleteAction.SET_NULL)
  private ActivityRecord creditedActivityRecord;

  // Plain FK, not a @ManyToOne - same reasoning as sessionId/providerId above. Unlike
  // creditedActivityRecord (unique - only the reservation that first credits an activity_records
  // row may point to it), this is set on every confirmed attendance regardless of whether its
  // growth was newly counted or deduped against an already-credited row, so "which tree did
  // this reservation confirm for" stays recoverable even in the dedup case.
  @Column(name = "credited_user_hobby_id", nullable = true)
  private Long creditedUserHobbyId;

  @ColumnDefault("now()")
  @CreationTimestamp(source = SourceType.DB)
  @Column(name = "booked_at", nullable = false)
  private Instant bookedAt;

  @ColumnDefault("now()")
  @UpdateTimestamp(source = SourceType.DB)
  @Column(name = "updated_at", nullable = false)
  private Instant updatedAt;
}
