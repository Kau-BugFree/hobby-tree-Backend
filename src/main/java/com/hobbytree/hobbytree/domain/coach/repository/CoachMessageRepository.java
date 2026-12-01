package com.hobbytree.hobbytree.domain.coach.repository;

import com.hobbytree.hobbytree.domain.coach.entity.CoachMessage;
import java.util.List;
import java.util.Optional;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface CoachMessageRepository extends JpaRepository<CoachMessage, Long> {
  Optional<CoachMessage> findTopByConversation_ConversationIdOrderByMessageIdDesc(
      Long conversationId);

  // Loads one preview message per conversation in a single round trip, instead of a per-row
  // findTop... call for each conversation on the list page.
  @Query(
      """
      SELECT m FROM CoachMessage m
      WHERE m.messageId IN (
        SELECT MAX(m2.messageId) FROM CoachMessage m2
        WHERE m2.conversation.conversationId IN :conversationIds
        GROUP BY m2.conversation.conversationId
      )
      """)
  List<CoachMessage> findLatestByConversationIds(
      @Param("conversationIds") List<Long> conversationIds);

  @Query(
      """
      SELECT m FROM CoachMessage m
      WHERE m.conversation.conversationId = :conversationId
        AND (:hasCursor = FALSE OR m.messageId > :afterId)
      ORDER BY m.messageId ASC
      """)
  List<CoachMessage> findPage(
      @Param("conversationId") Long conversationId,
      @Param("hasCursor") boolean hasCursor,
      @Param("afterId") long afterId,
      Pageable pageable);
}
