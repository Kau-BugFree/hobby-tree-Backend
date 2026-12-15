package com.hobbytree.hobbytree.domain.notification.service;

import com.hobbytree.hobbytree.domain.notification.entity.NotificationType;
import com.hobbytree.hobbytree.domain.notification.repository.ActivityNotificationWriter;
import com.hobbytree.hobbytree.domain.tree.entity.UserHobby;
import com.hobbytree.hobbytree.domain.user.entity.User;
import java.sql.Connection;
import java.sql.SQLException;
import java.sql.Savepoint;
import javax.sql.DataSource;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.dao.DataAccessException;
import org.springframework.jdbc.datasource.DataSourceUtils;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

/**
 * #470: writes the in-app notification for an activity that ended COMPLETED - one per completion:
 * TREE_GROWTH when it raised the tree's stage, otherwise ACTIVITY_COMPLETED.
 *
 * <p>Callers (API-29 completion, API-39 attendance) call this inside their own transaction after
 * every check has passed; an idempotent replay returns before reaching here, so it never writes a
 * second notification. A notification failure must not undo the completion, so the write runs
 * behind a JDBC savepoint on that same connection: on failure only the notification is rolled back
 * and the completion still commits. Not REQUIRES_NEW, which would hold a second pooled connection
 * for the duration (#280).
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class ActivityNotificationService {
  private final ActivityNotificationWriter writer;
  private final DataSource dataSource;

  @Transactional(propagation = Propagation.MANDATORY)
  public void recordCompletion(
      User user, UserHobby tree, Long activityId, String activityName, boolean stageChanged) {
    // Everything that may touch Hibernate (the lazy hobby) happens before the savepoint, so the
    // guarded section below is JDBC only.
    long userId = user.getUserId();
    long treeId = tree.getUserHobbyId();
    String growthMessage =
        stageChanged
            ? ActivityNotificationMessages.growth(
                tree.getHobby().getHobbyName(), tree.getCurrentStageNumber())
            : null;
    String completedMessage = ActivityNotificationMessages.completed(activityName);

    // The connection bound to the caller's transaction (JpaTransactionManager exposes it).
    Connection connection = DataSourceUtils.getConnection(dataSource);
    try {
      Savepoint savepoint = connection.setSavepoint();
      try {
        write(userId, treeId, activityId, growthMessage, completedMessage);
        connection.releaseSavepoint(savepoint);
      } catch (DataAccessException | SQLException e) {
        // Rethrows if even the rollback fails: the transaction is then unusable and must fail.
        connection.rollback(savepoint);
        log.warn(
            "Skipped completion notification after a write failure: userHobbyId={}, activityId={}",
            treeId,
            activityId,
            e);
      }
    } catch (SQLException e) {
      throw new IllegalStateException("Savepoint handling failed for completion notification", e);
    } finally {
      DataSourceUtils.releaseConnection(connection, dataSource);
    }
  }

  private void write(
      long userId, long treeId, Long activityId, String growthMessage, String completedMessage) {
    // A stage reached before, lost through API-50 record deletion and reached again, already had
    // its growth notification: this completion falls back to a plain completion notice.
    if (growthMessage != null && !writer.growthAlreadyNotified(userId, treeId, growthMessage)) {
      writer.insert(
          userId,
          NotificationType.TREE_GROWTH.name(),
          ActivityNotificationMessages.GROWTH_TITLE,
          growthMessage,
          treeId,
          null);
      return;
    }
    // The tree link makes API-44 point the notification at the tree (USER_HOBBY), its existing
    // tree-first rule; the activity link is kept for context.
    writer.insert(
        userId,
        NotificationType.ACTIVITY_COMPLETED.name(),
        ActivityNotificationMessages.COMPLETED_TITLE,
        completedMessage,
        treeId,
        activityId);
  }
}
