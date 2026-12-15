package com.hobbytree.hobbytree.domain.nextactivity.client;

import java.time.Instant;
import java.util.List;

public record NextActivityProfileRequest(Long userHobbyId, List<RecordInput> records) {
  public record RecordInput(
      Long userHobbyId,
      Long recordId,
      Instant completedAt,
      String reportedDifficulty,
      List<NextActivityAnalyzeResponse.Aspect> aspects,
      String activityGroup) {}
}
