package com.hobbytree.hobbytree.domain.nextactivity.client;

import java.util.List;
import tools.jackson.databind.JsonNode;

public record NextActivityRankRequest(
    String treeStatus,
    Long hobbyId,
    int currentStageNumber,
    List<Long> completedActivityIds,
    List<Candidate> candidates,
    List<String> signals,
    JsonNode groupPreferences,
    String preferredDifficulty) {
  public record Candidate(
      Long activityId,
      Long hobbyId,
      Long stageId,
      int stageNumber,
      String title,
      Integer durationMinutes,
      boolean published,
      boolean startable,
      String activityGroup) {}
}
