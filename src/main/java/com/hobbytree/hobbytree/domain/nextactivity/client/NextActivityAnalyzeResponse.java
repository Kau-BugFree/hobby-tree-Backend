package com.hobbytree.hobbytree.domain.nextactivity.client;

import java.util.List;

public record NextActivityAnalyzeResponse(
    Long recordId, String reportedDifficulty, List<Aspect> aspects) {
  public record Aspect(String category, String polarity, String signal) {}
}
