package com.hobbytree.hobbytree.domain.notification.service;

import com.hobbytree.hobbytree.domain.activity.repository.ActivityRepository;
import com.hobbytree.hobbytree.domain.notification.entity.NotificationType;
import com.hobbytree.hobbytree.domain.notification.entity.UserNotification;
import com.hobbytree.hobbytree.domain.notification.repository.UserNotificationRepository;
import com.hobbytree.hobbytree.domain.tree.entity.UserHobby;
import com.hobbytree.hobbytree.domain.user.entity.User;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

/**
 * #470: writes the in-app notification for an activity that ended COMPLETED - one per completion:
 * TREE_GROWTH when it raised the tree's stage, otherwise ACTIVITY_COMPLETED.
 *
 * <p>MANDATORY: callers (API-29 completion, API-39 attendance) are the only writers and must call
 * this inside their own transaction, after every check has passed, so the notification commits or
 * rolls back with the completion itself and an idempotent replay (which returns before reaching
 * here) never writes a second one. It is deliberately not a separate REQUIRES_NEW transaction: that
 * would hold a second pooled connection for the duration (#280).
 */
@Service
@RequiredArgsConstructor
public class ActivityNotificationService {
  private final UserNotificationRepository notifications;
  private final ActivityRepository activities;

  @Transactional(propagation = Propagation.MANDATORY)
  public void recordCompletion(
      User user, UserHobby tree, Long activityId, String activityName, boolean stageChanged) {
    if (stageChanged) {
      String message =
          ActivityNotificationMessages.growth(
              tree.getHobby().getHobbyName(), tree.getCurrentStageNumber());
      // A stage reached before, lost through API-50 record deletion and reached again, already
      // had its growth notification: this completion falls back to a plain completion notice.
      if (!notifications
          .existsByUser_UserIdAndNotificationTypeAndRelatedUserHobby_UserHobbyIdAndMessage(
              user.getUserId(),
              NotificationType.TREE_GROWTH.name(),
              tree.getUserHobbyId(),
              message)) {
        notifications.save(
            UserNotification.treeGrowth(
                user, tree, ActivityNotificationMessages.GROWTH_TITLE, message));
        return;
      }
    }
    notifications.save(
        UserNotification.activityCompleted(
            user,
            tree,
            activities.getReferenceById(activityId),
            ActivityNotificationMessages.COMPLETED_TITLE,
            ActivityNotificationMessages.completed(activityName)));
  }
}
