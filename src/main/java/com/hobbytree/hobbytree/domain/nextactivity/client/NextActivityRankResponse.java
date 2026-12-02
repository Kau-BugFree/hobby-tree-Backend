package com.hobbytree.hobbytree.domain.nextactivity.client;

import java.util.List;

public record NextActivityRankResponse(String status, List<Item> items) {
  public record Item(Long activityId, Long stageId, int stageNumber) {}
}
