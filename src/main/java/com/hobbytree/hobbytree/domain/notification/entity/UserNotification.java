package com.hobbytree.hobbytree.domain.notification.entity;

import com.hobbytree.hobbytree.domain.activity.entity.Activity;
import com.hobbytree.hobbytree.domain.tree.entity.UserHobby;
import com.hobbytree.hobbytree.domain.user.entity.User;
import jakarta.persistence.*;
import java.time.Instant;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import org.hibernate.annotations.ColumnDefault;
import org.hibernate.annotations.CreationTimestamp;
import org.hibernate.annotations.OnDelete;
import org.hibernate.annotations.OnDeleteAction;
import org.hibernate.annotations.SourceType;

@Entity
@Table(name = "user_notifications")
@Getter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class UserNotification {

  @Id
  @GeneratedValue(strategy = GenerationType.IDENTITY)
  @Column(name = "notification_id", nullable = false)
  private Long notificationId;

  @ManyToOne(fetch = FetchType.LAZY, optional = false)
  @JoinColumn(name = "user_id", nullable = false)
  @OnDelete(action = OnDeleteAction.CASCADE)
  private User user;

  @Column(name = "notification_type", nullable = false, length = 40)
  private String notificationType;

  @Column(name = "title", nullable = false, length = 160)
  private String title;

  @Column(name = "message", nullable = false, columnDefinition = "text")
  private String message;

  @ManyToOne(fetch = FetchType.LAZY, optional = true)
  @JoinColumn(name = "related_user_hobby_id", nullable = true)
  @OnDelete(action = OnDeleteAction.SET_NULL)
  private UserHobby relatedUserHobby;

  @ManyToOne(fetch = FetchType.LAZY, optional = true)
  @JoinColumn(name = "related_activity_id", nullable = true)
  @OnDelete(action = OnDeleteAction.SET_NULL)
  private Activity relatedActivity;

  @ColumnDefault("now()")
  @CreationTimestamp(source = SourceType.DB)
  @Column(name = "created_at", nullable = false)
  private Instant createdAt;

  @Column(name = "read_at", nullable = true)
  private Instant readAt;

  // #470: the tree link makes API-44 point the notification at the tree (USER_HOBBY), the same
  // tree-first rule it already applies; the activity link is kept for context only.
  public static UserNotification activityCompleted(
      User user, UserHobby tree, Activity activity, String title, String message) {
    var notification = of(user, NotificationType.ACTIVITY_COMPLETED, title, message);
    notification.relatedUserHobby = tree;
    notification.relatedActivity = activity;
    return notification;
  }

  public static UserNotification treeGrowth(
      User user, UserHobby tree, String title, String message) {
    var notification = of(user, NotificationType.TREE_GROWTH, title, message);
    notification.relatedUserHobby = tree;
    return notification;
  }

  private static UserNotification of(
      User user, NotificationType type, String title, String message) {
    var notification = new UserNotification();
    notification.user = user;
    notification.notificationType = type.name();
    notification.title = title;
    notification.message = message;
    return notification;
  }

  // API-45: idempotent, keeps the first readAt on repeat requests ("이미 읽었으면 최초 readAt을 유지").
  public void markRead(Instant now) {
    if (this.readAt == null) this.readAt = now;
  }
}
