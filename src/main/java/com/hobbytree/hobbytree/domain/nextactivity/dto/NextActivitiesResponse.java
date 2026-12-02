package com.hobbytree.hobbytree.domain.nextactivity.dto;

import java.util.List;

public record NextActivitiesResponse(
    String treeStatus, String status, List<Item> recommended, Item resume, List<Item> selfGuided) {

  public enum Status {
    RECOMMENDED,
    RESUME,
    NO_CANDIDATES,
    AI_UNAVAILABLE,
    INACTIVE
  }

  public record Item(
      Long activityId, Long stageId, short stageNumber, String title, Integer durationMinutes) {}
}
