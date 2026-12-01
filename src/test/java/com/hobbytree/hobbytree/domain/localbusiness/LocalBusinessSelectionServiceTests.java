package com.hobbytree.hobbytree.domain.localbusiness;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

import com.hobbytree.hobbytree.domain.experience.entity.Experience;
import com.hobbytree.hobbytree.domain.experience.entity.ExperienceSession;
import com.hobbytree.hobbytree.domain.experience.repository.ExperienceRepository;
import com.hobbytree.hobbytree.domain.experience.repository.ExperienceSessionRepository;
import com.hobbytree.hobbytree.domain.hobby.entity.Hobby;
import com.hobbytree.hobbytree.domain.hobby.entity.HobbyCategory;
import com.hobbytree.hobbytree.domain.hobby.repository.HobbyRepository;
import com.hobbytree.hobbytree.domain.localbusiness.dto.SelectLocalBusinessRequest;
import com.hobbytree.hobbytree.domain.localbusiness.service.LocalBusinessSearchCache;
import com.hobbytree.hobbytree.domain.localbusiness.service.LocalBusinessSelectionService;
import com.hobbytree.hobbytree.domain.user.entity.AccountStatus;
import com.hobbytree.hobbytree.domain.user.entity.User;
import com.hobbytree.hobbytree.domain.user.repository.UserRepository;
import com.hobbytree.hobbytree.global.exception.ProjectException;
import java.time.Clock;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Optional;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.SimpleTransactionStatus;

class LocalBusinessSelectionServiceTests {
  ExperienceRepository experiences = mock(ExperienceRepository.class);
  ExperienceSessionRepository sessions = mock(ExperienceSessionRepository.class);
  HobbyRepository hobbies = mock(HobbyRepository.class);
  UserRepository users = mock(UserRepository.class);
  LocalBusinessSearchCache cache = mock(LocalBusinessSearchCache.class);
  Instant now = Instant.parse("2026-11-17T00:00:00Z");
  Clock clock = Clock.fixed(now, ZoneOffset.UTC);
  LocalBusinessSelectionService service;

  long userId = 1L;
  Hobby cookingHobby;
  SelectLocalBusinessRequest request =
      new SelectLocalBusinessRequest("COOKING", "맛있는 요리 교실", "교육>요리학원", "서울 강남구", "1", "2");

  @BeforeEach
  void setup() {
    var manager = mock(PlatformTransactionManager.class);
    when(manager.getTransaction(any())).thenAnswer(i -> new SimpleTransactionStatus());
    service =
        new LocalBusinessSelectionService(
            experiences, sessions, hobbies, users, cache, clock, manager);

    var activeUser = mock(User.class);
    when(activeUser.getAccountStatus()).thenReturn(AccountStatus.ACTIVE);
    when(users.findById(anyLong())).thenReturn(Optional.of(activeUser));
    when(cache.contains(anyLong(), any(), any(), any(), any(), any(), any())).thenReturn(true);

    cookingHobby = mock(Hobby.class);
    when(cookingHobby.getHobbyId()).thenReturn(7L);
    when(hobbies.findFirstByCategoryAndIsSupportedTrue(HobbyCategory.COOKING))
        .thenReturn(Optional.of(cookingHobby));
    when(experiences.findForSessionSelection(anyLong()))
        .thenAnswer(i -> Optional.of(experienceWithId(i.getArgument(0))));
  }

  Experience experienceWithId(long id) {
    Experience experience =
        Experience.fromExternalSource(
            "NAVER", "ref", "맛있는 요리 교실", "교육>요리학원", "서울 강남구", cookingHobby);
    ReflectionTestUtils.setField(experience, "experienceId", id);
    return experience;
  }

  ExperienceSession sessionWithId(long id, long experienceId) {
    ExperienceSession session =
        ExperienceSession.startingAt(experienceId, now.plusSeconds(3600), 60);
    ReflectionTestUtils.setField(session, "sessionId", id);
    return session;
  }

  @Test
  void createsANewExperienceAndSessionWhenTheBusinessIsNotKnownYet() {
    when(experiences.findByExternalSourceAndExternalRef(eq("NAVER"), anyString()))
        .thenReturn(Optional.empty());
    Experience created = experienceWithId(10L);
    when(experiences.saveAndFlush(any())).thenReturn(created);
    when(sessions.findUpcomingByExperienceIds(List.of(10L), now)).thenReturn(List.of());
    ExperienceSession newSession = sessionWithId(100L, 10L);
    when(sessions.save(any())).thenReturn(newSession);

    var response = service.select(userId, request);

    assertThat(response.experienceId()).isEqualTo(10L);
    assertThat(response.sessionId()).isEqualTo(100L);
    assertThat(response.isNew()).isTrue();
    verify(experiences).saveAndFlush(any());
  }

  @Test
  void reusesAnExistingExperienceAndItsUpcomingSession() {
    Experience existing = experienceWithId(10L);
    when(experiences.findByExternalSourceAndExternalRef(eq("NAVER"), anyString()))
        .thenReturn(Optional.of(existing));
    ExperienceSession upcoming = sessionWithId(100L, 10L);
    when(sessions.findUpcomingByExperienceIds(List.of(10L), now)).thenReturn(List.of(upcoming));

    var response = service.select(userId, request);

    assertThat(response.experienceId()).isEqualTo(10L);
    assertThat(response.sessionId()).isEqualTo(100L);
    assertThat(response.isNew()).isFalse();
    verify(experiences, never()).saveAndFlush(any());
    verify(sessions, never()).save(any());
  }

  @Test
  void createsAFreshSessionForAnExistingExperienceWithNoUpcomingOne() {
    Experience existing = experienceWithId(10L);
    when(experiences.findByExternalSourceAndExternalRef(eq("NAVER"), anyString()))
        .thenReturn(Optional.of(existing));
    when(sessions.findUpcomingByExperienceIds(List.of(10L), now)).thenReturn(List.of());
    ExperienceSession newSession = sessionWithId(101L, 10L);
    when(sessions.save(any())).thenReturn(newSession);

    var response = service.select(userId, request);

    assertThat(response.sessionId()).isEqualTo(101L);
    assertThat(response.isNew()).isFalse();
    verify(experiences, never()).saveAndFlush(any());
  }

  @Test
  void reusesTheWinnerWhenTwoConcurrentSelectsRaceOnTheSameBusiness() {
    when(experiences.findByExternalSourceAndExternalRef(eq("NAVER"), anyString()))
        .thenReturn(Optional.empty())
        .thenReturn(Optional.of(experienceWithId(10L)));
    when(experiences.saveAndFlush(any()))
        .thenThrow(new DataIntegrityViolationException("duplicate"));
    when(sessions.findUpcomingByExperienceIds(List.of(10L), now)).thenReturn(List.of());
    when(sessions.save(any())).thenReturn(sessionWithId(100L, 10L));

    var response = service.select(userId, request);

    assertThat(response.experienceId()).isEqualTo(10L);
    assertThat(response.isNew()).isFalse();
  }

  @Test
  void rejectsAnUnconfiguredHobbyCategoryBeforeTouchingExperiences() {
    when(hobbies.findFirstByCategoryAndIsSupportedTrue(HobbyCategory.COOKING))
        .thenReturn(Optional.empty());

    assertThatThrownBy(() -> service.select(userId, request)).isInstanceOf(ProjectException.class);
    verifyNoInteractions(experiences, sessions);
  }

  @Test
  void rejectsAnUnknownHobbyKeyword() {
    var invalid =
        new SelectLocalBusinessRequest("UNKNOWN", "맛있는 요리 교실", "교육>요리학원", "서울 강남구", "1", "2");
    assertThatThrownBy(() -> service.select(userId, invalid)).isInstanceOf(ProjectException.class);
    verifyNoInteractions(experiences, sessions, hobbies);
  }

  @Test
  void rejectsNonActiveMembersBeforeTouchingTheCatalog() {
    var suspended = mock(User.class);
    when(suspended.getAccountStatus()).thenReturn(AccountStatus.SUSPENDED);
    when(users.findById(userId)).thenReturn(Optional.of(suspended));

    assertThatThrownBy(() -> service.select(userId, request))
        .isInstanceOf(com.hobbytree.hobbytree.domain.auth.exception.AuthException.class);
    verifyNoInteractions(experiences, sessions, hobbies, cache);
  }

  @Test
  void rejectsABusinessNotFoundInTheUsersOwnRecentSearch() {
    when(cache.contains(anyLong(), any(), any(), any(), any(), any(), any())).thenReturn(false);

    assertThatThrownBy(() -> service.select(userId, request))
        .isInstanceOfSatisfying(
            ProjectException.class,
            exception ->
                assertThat(exception.getErrorCode())
                    .isEqualTo(
                        com.hobbytree.hobbytree.domain.localbusiness.code.LocalBusinessErrorCode
                            .SEARCH_RESULT_NOT_FOUND));
    verifyNoInteractions(experiences, sessions);
  }

  // The three tests below cover the review finding that keying external_ref on coordinates
  // alone would let two different businesses (or the same business under two different hobby
  // searches) collapse into one Experience row.

  @Test
  void sameBusinessAndHobbySelectedTwiceUsesTheSameExternalRef() {
    when(experiences.findByExternalSourceAndExternalRef(eq("NAVER"), anyString()))
        .thenReturn(Optional.empty());
    when(experiences.saveAndFlush(any())).thenReturn(experienceWithId(10L));
    when(sessions.findUpcomingByExperienceIds(any(), eq(now))).thenReturn(List.of());
    when(sessions.save(any())).thenReturn(sessionWithId(100L, 10L));

    service.select(userId, request);
    service.select(userId, request);

    ArgumentCaptor<String> refs = ArgumentCaptor.forClass(String.class);
    verify(experiences, times(2)).findByExternalSourceAndExternalRef(eq("NAVER"), refs.capture());
    assertThat(refs.getAllValues().get(0)).isEqualTo(refs.getAllValues().get(1));
  }

  @Test
  void differentBusinessNamesAtTheSameCoordinatesUseDifferentExternalRefs() {
    when(experiences.findByExternalSourceAndExternalRef(eq("NAVER"), anyString()))
        .thenReturn(Optional.empty());
    when(experiences.saveAndFlush(any())).thenReturn(experienceWithId(10L));
    when(sessions.findUpcomingByExperienceIds(any(), eq(now))).thenReturn(List.of());
    when(sessions.save(any())).thenReturn(sessionWithId(100L, 10L));
    var differentBusinessSameCoordinates =
        new SelectLocalBusinessRequest("COOKING", "다른 요리 교실", "교육>요리학원", "서울 강남구", "1", "2");

    service.select(userId, request);
    service.select(userId, differentBusinessSameCoordinates);

    ArgumentCaptor<String> refs = ArgumentCaptor.forClass(String.class);
    verify(experiences, times(2)).findByExternalSourceAndExternalRef(eq("NAVER"), refs.capture());
    assertThat(refs.getAllValues().get(0)).isNotEqualTo(refs.getAllValues().get(1));
  }

  @Test
  void sameBusinessUnderADifferentHobbyUsesADifferentExternalRef() {
    Hobby instrumentHobby = mock(Hobby.class);
    when(instrumentHobby.getHobbyId()).thenReturn(8L);
    when(hobbies.findFirstByCategoryAndIsSupportedTrue(HobbyCategory.INSTRUMENT))
        .thenReturn(Optional.of(instrumentHobby));
    when(experiences.findByExternalSourceAndExternalRef(eq("NAVER"), anyString()))
        .thenReturn(Optional.empty());
    when(experiences.saveAndFlush(any())).thenReturn(experienceWithId(10L));
    when(sessions.findUpcomingByExperienceIds(any(), eq(now))).thenReturn(List.of());
    when(sessions.save(any())).thenReturn(sessionWithId(100L, 10L));
    var sameBusinessDifferentHobby =
        new SelectLocalBusinessRequest("INSTRUMENT", "맛있는 요리 교실", "교육>요리학원", "서울 강남구", "1", "2");

    service.select(userId, request);
    service.select(userId, sameBusinessDifferentHobby);

    ArgumentCaptor<String> refs = ArgumentCaptor.forClass(String.class);
    verify(experiences, times(2)).findByExternalSourceAndExternalRef(eq("NAVER"), refs.capture());
    assertThat(refs.getAllValues().get(0)).isNotEqualTo(refs.getAllValues().get(1));
  }
}
