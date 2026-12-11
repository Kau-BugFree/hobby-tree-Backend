package com.hobbytree.hobbytree.domain.notification.service;

/** #470: user-facing copy for the activity-completion and tree-growth notifications. */
final class ActivityNotificationMessages {
  static final String COMPLETED_TITLE = "활동을 완료했어요";
  static final String GROWTH_TITLE = "나무가 자랐어요";

  private ActivityNotificationMessages() {}

  static String completed(String activityName) {
    String name = blankToDefault(activityName, "활동");
    return name + objectParticle(name) + " 완료했어요.";
  }

  // stageNumber is the stored 0-5 stage, which API responses expose unchanged (ApiStageNumber).
  static String growth(String hobbyName, short stageNumber) {
    return blankToDefault(hobbyName, "취미") + " 나무가 " + stageNumber + "단계가 되었어요.";
  }

  // 을/를 by the final Hangul syllable's batchim; anything else (Latin, digits, symbols) has no
  // reliable reading, so both forms are shown rather than guessing.
  static String objectParticle(String word) {
    char last = word.charAt(word.length() - 1);
    if (last < '가' || last > '힣') return "을(를)";
    return (last - '가') % 28 == 0 ? "를" : "을";
  }

  private static String blankToDefault(String value, String fallback) {
    return value == null || value.isBlank() ? fallback : value.strip();
  }
}
