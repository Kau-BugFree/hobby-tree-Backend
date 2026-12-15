package com.hobbytree.hobbytree.domain.notification.repository;

import lombok.RequiredArgsConstructor;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

/**
 * #470: plain JDBC on purpose. ActivityNotificationService runs these inside a savepoint within the
 * caller's completion transaction; a failing JPA save would mark the whole JPA transaction
 * rollback-only and the savepoint could not save the completion, while a failing JDBC statement
 * only aborts work back to the savepoint.
 */
@Repository
@RequiredArgsConstructor
public class ActivityNotificationWriter {
  private final JdbcTemplate jdbc;

  // One TREE_GROWTH per tree and stage. The stage only exists inside the generated message, so
  // the exact message is the key (it is built deterministically from the stage).
  public boolean growthAlreadyNotified(long userId, long userHobbyId, String message) {
    return Boolean.TRUE.equals(
        jdbc.queryForObject(
            "SELECT EXISTS(SELECT 1 FROM user_notifications WHERE user_id=? AND notification_type='TREE_GROWTH' AND related_user_hobby_id=? AND message=?)",
            Boolean.class,
            userId,
            userHobbyId,
            message));
  }

  public void insert(
      long userId,
      String notificationType,
      String title,
      String message,
      long userHobbyId,
      Long activityId) {
    jdbc.update(
        "INSERT INTO user_notifications(user_id,notification_type,title,message,related_user_hobby_id,related_activity_id) VALUES(?,?,?,?,?,?)",
        userId,
        notificationType,
        title,
        message,
        userHobbyId,
        activityId);
  }
}
