package com.hobbytree.hobbytree.domain.notification.entity;

public enum NotificationType {
  ACTIVITY_REMINDER,
  // #470: created when an activity ends COMPLETED without raising the tree's stage.
  ACTIVITY_COMPLETED,
  // #470: created instead of ACTIVITY_COMPLETED when that completion raises the tree's stage.
  TREE_GROWTH,
  EXPERIENCE_OPEN,
  ANNOUNCEMENT,
  CHAT_LAUNCH
}
