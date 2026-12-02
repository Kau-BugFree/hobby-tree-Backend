package com.hobbytree.hobbytree.domain.nextactivity.client;

public record NextActivityAnalyzeRequest(
    Long recordId,
    String status,
    Integer satisfactionScore,
    String perceivedDifficulty,
    String memo,
    String notDoneReason) {}
