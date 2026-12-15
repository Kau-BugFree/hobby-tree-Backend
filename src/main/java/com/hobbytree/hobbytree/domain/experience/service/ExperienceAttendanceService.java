package com.hobbytree.hobbytree.domain.experience.service;

import com.hobbytree.hobbytree.domain.activity.entity.Activity;
import com.hobbytree.hobbytree.domain.auth.code.AuthErrorCode;
import com.hobbytree.hobbytree.domain.auth.exception.AuthException;
import com.hobbytree.hobbytree.domain.auth.service.RedisAuthStore;
import com.hobbytree.hobbytree.domain.experience.code.AttendanceErrorCode;
import com.hobbytree.hobbytree.domain.experience.code.ReservationErrorCode;
import com.hobbytree.hobbytree.domain.experience.dto.AttendanceGrowthResponse;
import com.hobbytree.hobbytree.domain.experience.dto.ConfirmAttendanceRequest;
import com.hobbytree.hobbytree.domain.experience.dto.ConfirmAttendanceResponse;
import com.hobbytree.hobbytree.domain.experience.entity.Experience;
import com.hobbytree.hobbytree.domain.experience.entity.ExperienceReservation;
import com.hobbytree.hobbytree.domain.experience.entity.ReservationStatus;
import com.hobbytree.hobbytree.domain.experience.repository.ExperienceReservationRepository;
import com.hobbytree.hobbytree.domain.idempotency.service.IdempotencyKeyClaim;
import com.hobbytree.hobbytree.domain.idempotency.service.IdempotencyKeyService;
import com.hobbytree.hobbytree.domain.notification.service.ActivityNotificationService;
import com.hobbytree.hobbytree.domain.tree.code.TreeErrorCode;
import com.hobbytree.hobbytree.domain.tree.entity.ActivityGrowthContribution;
import com.hobbytree.hobbytree.domain.tree.entity.ActivityRecord;
import com.hobbytree.hobbytree.domain.tree.entity.TreeStatus;
import com.hobbytree.hobbytree.domain.tree.entity.UserHobby;
import com.hobbytree.hobbytree.domain.tree.repository.ActivityGrowthContributionRepository;
import com.hobbytree.hobbytree.domain.tree.repository.ActivityRecordRepository;
import com.hobbytree.hobbytree.domain.tree.repository.ActivityRecordRepository.GrowthCounts;
import com.hobbytree.hobbytree.domain.tree.repository.UserHobbyRepository;
import com.hobbytree.hobbytree.domain.user.entity.User;
import com.hobbytree.hobbytree.domain.user.repository.UserRepository;
import com.hobbytree.hobbytree.global.apiPayload.code.GeneralErrorCode;
import com.hobbytree.hobbytree.global.exception.ProjectException;
import java.time.Clock;
import java.time.Instant;
import java.util.List;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;
import tools.jackson.databind.ObjectMapper;

// API-39 keeps the record, unique growth credit, tree stage and reservation in one transaction.
// #369: there is no real provider to verify attendance against (the whole booking flow is a
// frontend mock), so attendanceToken is a self-reported confirmation, not a provider callback.
@Service
public class ExperienceAttendanceService {
  private static final String ENDPOINT =
      "POST /api/v1/experience-reservations/{reservationId}/attendance";

  private final UserRepository users;
  private final ExperienceReservationRepository reservations;
  private final UserHobbyRepository userHobbies;
  private final ActivityRecordRepository activityRecords;
  private final ActivityGrowthContributionRepository growthContributions;
  private final IdempotencyKeyService idempotencyKeys;
  private final ActivityNotificationService activityNotifications;
  private final Clock clock;
  private final ObjectMapper objectMapper;
  private final TransactionTemplate transactions;

  public ExperienceAttendanceService(
      UserRepository users,
      ExperienceReservationRepository reservations,
      UserHobbyRepository userHobbies,
      ActivityRecordRepository activityRecords,
      ActivityGrowthContributionRepository growthContributions,
      IdempotencyKeyService idempotencyKeys,
      ActivityNotificationService activityNotifications,
      Clock clock,
      ObjectMapper objectMapper,
      PlatformTransactionManager transactionManager) {
    this.users = users;
    this.reservations = reservations;
    this.userHobbies = userHobbies;
    this.activityRecords = activityRecords;
    this.growthContributions = growthContributions;
    this.idempotencyKeys = idempotencyKeys;
    this.activityNotifications = activityNotifications;
    this.clock = clock;
    this.objectMapper = objectMapper;
    this.transactions = new TransactionTemplate(transactionManager);
  }

  // No method-level @Transactional here: claim() below always commits immediately
  // (REQUIRES_NEW) even when called from an already-open transaction, which would hold two
  // connections at once. Each DB-bound step instead opens its own short transaction via
  // `transactions`, the same split AiRecommendationService.create() uses around its own
  // claim() call.
  public ConfirmAttendanceResponse confirm(
      Long userId, Long reservationId, String idempotencyKey, ConfirmAttendanceRequest request) {
    if (idempotencyKey == null || idempotencyKey.isBlank())
      throw new ProjectException(GeneralErrorCode.COMMON_BAD_REQUEST);

    transactions.executeWithoutResult(status -> requireActiveLocked(userId));

    if (request.userHobbyId() == null
        || request.attendanceToken() == null
        || request.attendanceToken().isBlank())
      throw new ProjectException(GeneralErrorCode.COMMON_BAD_REQUEST);

    String requestHash =
        RedisAuthStore.hash(
            "reservationId="
                + reservationId
                + ";userHobbyId="
                + request.userHobbyId()
                + ";attendanceToken="
                + request.attendanceToken());
    IdempotencyKeyClaim claim =
        idempotencyKeys.claim(userId, ENDPOINT, idempotencyKey, requestHash);
    switch (claim.outcome()) {
      case CONFLICT -> throw new ProjectException(GeneralErrorCode.IDEMPOTENCY_KEY_CONFLICT);
      case IN_PROGRESS -> throw new ProjectException(GeneralErrorCode.IDEMPOTENCY_KEY_IN_PROGRESS);
      case REPLAY -> {
        return objectMapper.readValue(claim.responseBody(), ConfirmAttendanceResponse.class);
      }
      case CLAIMED -> {
        // fall through to build a fresh confirmation below
      }
    }

    try {
      return transactions.execute(
          status -> {
            ConfirmAttendanceResponse response = buildAttendance(userId, reservationId, request);
            idempotencyKeys.complete(
                claim.idempotencyKeyId(),
                claim.ownershipToken(),
                200,
                objectMapper.writeValueAsString(response));
            return response;
          });
    } catch (RuntimeException e) {
      idempotencyKeys.release(claim.idempotencyKeyId(), claim.ownershipToken());
      throw e;
    }
  }

  private ConfirmAttendanceResponse buildAttendance(
      Long userId, Long reservationId, ConfirmAttendanceRequest request) {
    ExperienceReservation reservation =
        reservations
            .findOwnedForAttendance(reservationId, userId)
            .orElseThrow(() -> new ProjectException(ReservationErrorCode.NOT_FOUND));

    // API.md step 6: a repeat request for the same reservation+tree returns the existing
    // result - independent of the Idempotency-Key header, and skipping attendanceToken
    // re-verification entirely (nothing left to verify once already confirmed).
    if (reservation.getReservationStatus() == ReservationStatus.ATTENDED) {
      if (!request.userHobbyId().equals(reservation.getCreditedUserHobbyId()))
        throw new ProjectException(AttendanceErrorCode.NOT_CONFIRMED);
      return buildReplayResponse(reservation);
    }
    if (reservation.getReservationStatus() != ReservationStatus.CONFIRMED)
      throw new ProjectException(AttendanceErrorCode.NOT_CONFIRMED);

    verifyAttendanceToken(request.attendanceToken());

    return applyAttendance(userId, reservationId, request.userHobbyId());
  }

  // #369: there is no real provider to sign or confirm attendance tokens - the whole booking
  // flow is a frontend mock, not a real external integration. attendanceToken is therefore a
  // self-reported confirmation: confirm() already rejects a null/blank token before reaching
  // here, so there is nothing further to verify against a provider that doesn't exist.
  private void verifyAttendanceToken(String attendanceToken) {}

  // Public (not just called from confirm() above) so tests can reach it directly: through
  // confirm() it's only reachable once verifyAttendanceToken above can actually succeed, which
  // today it never can. ExperienceAttendanceIntegrationTests exercises it directly in the
  // meantime, testing business logic the real HTTP contract cannot currently reach.
  // Re-fetches the reservation by id rather than taking buildAttendance's already-loaded
  // instance: that one came from a transaction that (for a direct caller like a test) may
  // already be closed, and reservation.getExperience() is a lazy proxy that cannot reattach to
  // this method's own transaction once detached (ec2 profile, open-in-view:false).
  // Being public means a caller other than buildAttendance (a test, or anything else later)
  // could invoke this directly - re-checking CONFIRMED here (buildAttendance already checked
  // it too) keeps this method correct on its own instead of trusting every caller to have done
  // so first.
  @Transactional
  public ConfirmAttendanceResponse applyAttendance(
      Long userId, Long reservationId, Long userHobbyId) {
    User user = requireActiveLocked(userId);
    ExperienceReservation reservation =
        reservations
            .findOwnedForAttendance(reservationId, userId)
            .orElseThrow(() -> new ProjectException(ReservationErrorCode.NOT_FOUND));
    if (reservation.getReservationStatus() != ReservationStatus.CONFIRMED)
      throw new ProjectException(AttendanceErrorCode.NOT_CONFIRMED);
    Experience experience = reservation.getExperience();
    UserHobby userHobby =
        userHobbies
            .findOwnedForAttendance(userHobbyId, userId)
            .orElseThrow(() -> new ProjectException(TreeErrorCode.NOT_FOUND));
    if (userHobby.getTreeStatus() != TreeStatus.ACTIVE)
      throw new ProjectException(TreeErrorCode.NOT_ACTIVE);

    Long experienceHobbyId =
        experience.getHobby() == null ? null : experience.getHobby().getHobbyId();
    if (experienceHobbyId == null || !experienceHobbyId.equals(userHobby.getHobby().getHobbyId()))
      throw new ProjectException(AttendanceErrorCode.HOBBY_MISMATCH);

    Activity activity = experience.getLinkedActivity();
    if (activity == null) throw new ProjectException(AttendanceErrorCode.NO_ACTIVITY_MAPPING);

    Instant now = clock.instant();
    short previousStage = userHobby.getCurrentStageNumber();
    GrowthCounts before =
        activityRecords.countGrowthByTreeIds(List.of(userHobbyId)).stream()
            .findFirst()
            .orElse(null);
    long totalBefore = before == null ? 0 : before.getTotalCount();
    long atCurrentStageBefore = before == null ? 0 : before.getCurrentStageCount();

    var existing =
        activityRecords
            .findFirstByUserHobby_UserHobbyIdAndActivity_ActivityIdAndDeletedAtIsNullOrderByActivityRecordIdDesc(
                userHobbyId, activity.getActivityId());
    var contribution =
        growthContributions.findByUserHobby_UserHobbyIdAndActivityId(
            userHobbyId, activity.getActivityId());
    var creditedRecord =
        contribution.map(
            credit -> activityRecords.findById(credit.getOriginRecordId()).orElseThrow());
    if ((contribution.isEmpty()
            && activityRecords
                .existsByUserHobby_UserHobbyIdAndActivity_ActivityIdAndGrowthCountedTrue(
                    userHobbyId, activity.getActivityId()))
        || (creditedRecord.isPresent()
            && (creditedRecord.get().getDeletedAt() != null
                || !creditedRecord.get().getGrowthCounted()
                || !creditedRecord
                    .get()
                    .getGrowthStageNumber()
                    .equals(contribution.orElseThrow().currentProgressStage())))) {
      throw new IllegalStateException("Growth ledger and activity record disagree");
    }
    boolean growthApplied;
    ActivityRecord record;
    ActivityRecord creditedForReservation;
    if (creditedRecord.isPresent()) {
      // Already counted from elsewhere (another experience reservation, or a future API-29
      // self-tracked completion) - "같은 활동의 기여를 한 번만 추가": reuse it, give no new
      // growth, and leave this reservation's own FK unlinked (the column is unique - only the
      // row that first credited it may point to it).
      record = creditedRecord.get();
      growthApplied = false;
      creditedForReservation = null;
    } else if (existing.isPresent() && existing.get().getRecordFormat() == 1) {
      // "자체 진행 중인 활동 기록은 유지한다" - complete the existing row in place rather than
      // replacing it, so its stepProgress/attemptCount survive.
      record = existing.get();
      record.completeFromExperience(now, previousStage);
      growthApplied = true;
      creditedForReservation = record;
    } else {
      record =
          activityRecords.save(
              ActivityRecord.completeFromExperience(userHobby, activity, now, previousStage));
      growthApplied = true;
      creditedForReservation = record;
    }

    if (growthApplied) {
      growthContributions.save(ActivityGrowthContribution.fromExperience(record, now));
    }

    long totalAfter = growthApplied ? totalBefore + 1 : totalBefore;
    long atCurrentStageAfter = growthApplied ? atCurrentStageBefore + 1 : atCurrentStageBefore;
    boolean stageChanged =
        growthApplied
            && userHobby.advanceStageIfThresholdMet(
                atCurrentStageAfter, userHobby.getHobby().getActivitiesPerStage().intValue());

    reservation.confirmAttendance(now, userHobbyId, creditedForReservation);
    // #470: a confirmed attendance is a COMPLETED ending of the linked activity. Repeat requests
    // return from buildAttendance's ATTENDED branch before reaching here, so this runs once.
    activityNotifications.recordCompletion(
        user, userHobby, activity.getActivityId(), activity.getActivityName(), stageChanged);

    return new ConfirmAttendanceResponse(
        reservation.getReservationId(),
        reservation.getReservationId(),
        true,
        now,
        record.getActivityRecordId(),
        activity.getActivityId(),
        userHobbyId,
        new AttendanceGrowthResponse(
            growthApplied,
            totalAfter,
            previousStage,
            userHobby.getCurrentStageNumber(),
            stageChanged));
  }

  private User requireActiveLocked(Long userId) {
    if (userId == null) throw new AuthException(AuthErrorCode.ACCESS_TOKEN);
    var user =
        users.findForLogin(userId).orElseThrow(() -> new AuthException(AuthErrorCode.ACCESS_TOKEN));
    switch (user.getAccountStatus()) {
      case ACTIVE -> {
        return user;
      }
      case PENDING_ONBOARDING -> throw new AuthException(AuthErrorCode.ONBOARDING_INCOMPLETE);
      case SUSPENDED -> throw new AuthException(AuthErrorCode.SUSPENDED);
      case WITHDRAWN -> throw new AuthException(AuthErrorCode.WITHDRAWN_ACCESS);
      default -> throw new AuthException(AuthErrorCode.ACCESS_TOKEN);
    }
  }

  // Step 6's repeat-request path: recomputes the same shape from the reservation's own
  // already-persisted state, with growthApplied always false (no new growth on a replay).
  private ConfirmAttendanceResponse buildReplayResponse(ExperienceReservation reservation) {
    Long userHobbyId = reservation.getCreditedUserHobbyId();
    UserHobby userHobby =
        userHobbies
            .findOwnedByIdWithHobby(userHobbyId, reservation.getUser().getUserId())
            .orElseThrow(() -> new ProjectException(TreeErrorCode.NOT_FOUND));
    Activity activity = reservation.getExperience().getLinkedActivity();
    ActivityRecord record =
        reservation.getCreditedActivityRecord() != null
            ? reservation.getCreditedActivityRecord()
            : growthContributions
                .findByUserHobby_UserHobbyIdAndActivityId(userHobbyId, activity.getActivityId())
                .flatMap(credit -> activityRecords.findById(credit.getOriginRecordId()))
                .or(
                    () ->
                        activityRecords
                            .findFirstByUserHobby_UserHobbyIdAndActivity_ActivityIdAndActivityStatusOrderByActivityRecordIdDesc(
                                userHobbyId,
                                activity.getActivityId(),
                                com.hobbytree.hobbytree.domain.tree.entity.ActivityStatus
                                    .COMPLETED))
                .orElseThrow(() -> new ProjectException(AttendanceErrorCode.NO_ACTIVITY_MAPPING));
    GrowthCounts growth =
        activityRecords.countGrowthByTreeIds(List.of(userHobbyId)).stream()
            .findFirst()
            .orElse(null);
    short current = userHobby.getCurrentStageNumber();
    return new ConfirmAttendanceResponse(
        reservation.getReservationId(),
        reservation.getReservationId(),
        true,
        reservation.getAttendanceVerifiedAt(),
        record.getActivityRecordId(),
        activity.getActivityId(),
        userHobbyId,
        new AttendanceGrowthResponse(
            false, growth == null ? 0 : growth.getTotalCount(), current, current, false));
  }
}
