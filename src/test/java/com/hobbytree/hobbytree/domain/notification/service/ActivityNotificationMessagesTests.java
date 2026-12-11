package com.hobbytree.hobbytree.domain.notification.service;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

class ActivityNotificationMessagesTests {

  @Test
  void picksObjectParticleFromFinalHangulBatchim() {
    assertThat(ActivityNotificationMessages.completed("계란말이 만들기")).isEqualTo("계란말이 만들기를 완료했어요.");
    assertThat(ActivityNotificationMessages.completed("기본 칼질 연습")).isEqualTo("기본 칼질 연습을 완료했어요.");
  }

  @Test
  void showsBothParticlesWhenTheNameDoesNotEndInHangul() {
    assertThat(ActivityNotificationMessages.completed("C 코드")).isEqualTo("C 코드를 완료했어요.");
    assertThat(ActivityNotificationMessages.completed("기타 코드 C")).isEqualTo("기타 코드 C을(를) 완료했어요.");
    assertThat(ActivityNotificationMessages.completed("연습 2")).isEqualTo("연습 2을(를) 완료했어요.");
  }

  @Test
  void fallsBackForMissingNamesAndTrimsSurroundingSpace() {
    assertThat(ActivityNotificationMessages.completed(null)).isEqualTo("활동을 완료했어요.");
    assertThat(ActivityNotificationMessages.completed("  ")).isEqualTo("활동을 완료했어요.");
    assertThat(ActivityNotificationMessages.completed(" 독서 ")).isEqualTo("독서를 완료했어요.");
  }

  @Test
  void growthMessageUsesTheStoredStageNumber() {
    assertThat(ActivityNotificationMessages.growth("요리", (short) 1)).isEqualTo("요리 나무가 1단계가 되었어요.");
    assertThat(ActivityNotificationMessages.growth(null, (short) 5)).isEqualTo("취미 나무가 5단계가 되었어요.");
  }
}
