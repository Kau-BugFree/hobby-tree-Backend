package com.hobbytree.hobbytree.domain.nextactivity;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.Mockito.*;

import com.hobbytree.hobbytree.domain.activity.repository.ActivityRepository;
import com.hobbytree.hobbytree.domain.auth.code.AuthErrorCode;
import com.hobbytree.hobbytree.domain.auth.exception.AuthException;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAiClient;
import com.hobbytree.hobbytree.domain.nextactivity.repository.ActivityRecordFeedbackAnalysisRepository;
import com.hobbytree.hobbytree.domain.nextactivity.service.NextActivityRecommendationService;
import com.hobbytree.hobbytree.domain.tree.code.TreeErrorCode;
import com.hobbytree.hobbytree.domain.tree.repository.ActivityRecordRepository;
import com.hobbytree.hobbytree.domain.tree.repository.UserHobbyRepository;
import com.hobbytree.hobbytree.domain.user.entity.AccountStatus;
import com.hobbytree.hobbytree.domain.user.entity.User;
import com.hobbytree.hobbytree.domain.user.repository.UserRepository;
import com.hobbytree.hobbytree.global.exception.ProjectException;
import java.util.Optional;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import tools.jackson.databind.ObjectMapper;

class NextActivityAccessTests {
  private final UserRepository users = mock(UserRepository.class);
  private final UserHobbyRepository trees = mock(UserHobbyRepository.class);
  private final ActivityRecordRepository records = mock(ActivityRecordRepository.class);
  private final ActivityRepository activities = mock(ActivityRepository.class);
  private final ActivityRecordFeedbackAnalysisRepository analyses =
      mock(ActivityRecordFeedbackAnalysisRepository.class);
  private final NextActivityAiClient ai = mock(NextActivityAiClient.class);
  private final NextActivityRecommendationService service =
      new NextActivityRecommendationService(
          users, trees, records, activities, analyses, ai, new ObjectMapper());

  // Call the service directly: a JWT-filter-only check must not make these tests pass.
  @ParameterizedTest
  @CsvSource({
    "PENDING_ONBOARDING, ONBOARDING_INCOMPLETE",
    "SUSPENDED, SUSPENDED",
    "WITHDRAWN, WITHDRAWN_ACCESS",
    "ANONYMIZED, ACCESS_TOKEN"
  })
  void rejectsInactiveMembersBeforeAnyTreeRecordOrAiAccess(
      AccountStatus status, AuthErrorCode expected) {
    member(status);
    rejected(1L, expected);
    verify(users).findById(1L);
  }

  @Test
  void rejectsUnknownAccountStateWithoutDownstreamAccess() {
    member(null);
    rejected(1L, AuthErrorCode.ACCESS_TOKEN);
  }

  @Test
  void rejectsMissingMemberWithoutDownstreamAccess() {
    when(users.findById(1L)).thenReturn(Optional.empty());
    rejected(1L, AuthErrorCode.ACCESS_TOKEN);
  }

  @Test
  void rejectsMissingPrincipalBeforeEvenLookingUpMember() {
    rejected(null, AuthErrorCode.ACCESS_TOKEN);
    verifyNoInteractions(users);
  }

  @Test
  void activeMemberStillUsesOwnershipScopedTreeLookup() {
    member(AccountStatus.ACTIVE);
    when(trees.findOwnedByIdWithHobby(42L, 1L)).thenReturn(Optional.empty());
    assertThatThrownBy(() -> service.nextActivities(1L, 42L))
        .isInstanceOfSatisfying(
            ProjectException.class,
            error -> assertThat(error.getErrorCode()).isEqualTo(TreeErrorCode.NOT_FOUND));
    verify(trees).findOwnedByIdWithHobby(42L, 1L);
    verifyNoInteractions(records, activities, analyses, ai);
  }

  private void member(AccountStatus status) {
    User user = mock(User.class);
    when(user.getAccountStatus()).thenReturn(status);
    when(users.findById(1L)).thenReturn(Optional.of(user));
  }

  private void rejected(Long userId, AuthErrorCode expected) {
    assertThatThrownBy(() -> service.nextActivities(userId, 42L))
        .isInstanceOfSatisfying(
            AuthException.class, error -> assertThat(error.getErrorCode()).isEqualTo(expected));
    verifyNoInteractions(trees, records, activities, analyses, ai);
  }
}
