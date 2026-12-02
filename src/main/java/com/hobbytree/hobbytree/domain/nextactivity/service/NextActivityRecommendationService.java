package com.hobbytree.hobbytree.domain.nextactivity.service;

import com.hobbytree.hobbytree.domain.activity.repository.ActivityRepository;
import com.hobbytree.hobbytree.domain.activity.repository.ActivityRepository.CandidateItem;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAiClient;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAiException;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAnalyzeResponse;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityProfileRequest;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityRankRequest;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityRankResponse;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityStageConverter;
import com.hobbytree.hobbytree.domain.nextactivity.dto.NextActivitiesResponse;
import com.hobbytree.hobbytree.domain.nextactivity.entity.ActivityRecordFeedbackAnalysis;
import com.hobbytree.hobbytree.domain.nextactivity.entity.ActivityRecordFeedbackAnalysis.Status;
import com.hobbytree.hobbytree.domain.nextactivity.repository.ActivityRecordFeedbackAnalysisRepository;
import com.hobbytree.hobbytree.domain.tree.code.TreeErrorCode;
import com.hobbytree.hobbytree.domain.tree.entity.TreeStatus;
import com.hobbytree.hobbytree.domain.tree.repository.ActivityRecordRepository;
import com.hobbytree.hobbytree.domain.tree.repository.ActivityRecordRepository.FinishedRecord;
import com.hobbytree.hobbytree.domain.tree.repository.UserHobbyRepository;
import com.hobbytree.hobbytree.global.exception.ProjectException;
import java.util.HashMap;
import java.util.List;
import java.util.stream.Collectors;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;
import tools.jackson.databind.ObjectMapper;

/**
 * Every repository call here returns an already-fetched entity or a scalar projection, so none of
 * this needs (or holds) a transaction - the AI calls below must never run inside one, since an AI
 * timeout holding a DB connection/lock for its duration would be worse than the AI being down.
 */
@Service
@RequiredArgsConstructor
public class NextActivityRecommendationService {
  private static final int MAX_RECOMMENDED = 2;

  private final UserHobbyRepository trees;
  private final ActivityRecordRepository records;
  private final ActivityRepository activities;
  private final ActivityRecordFeedbackAnalysisRepository feedbackAnalyses;
  private final NextActivityAiClient aiClient;
  private final ObjectMapper mapper;

  public NextActivitiesResponse nextActivities(Long userId, Long userHobbyId) {
    var tree =
        trees
            .findOwnedByIdWithHobby(userHobbyId, userId)
            .orElseThrow(() -> new ProjectException(TreeErrorCode.NOT_FOUND));
    String treeStatus = tree.getTreeStatus().name();
    if (tree.getTreeStatus() != TreeStatus.ACTIVE)
      return new NextActivitiesResponse(
          treeStatus, NextActivitiesResponse.Status.INACTIVE.name(), List.of(), null, List.of());

    var inProgress = records.findInProgressItemForNextActivities(userHobbyId);
    if (inProgress.isPresent()) {
      var item = inProgress.get();
      return new NextActivitiesResponse(
          treeStatus,
          NextActivitiesResponse.Status.RECOMMENDED.name(),
          List.of(),
          new NextActivitiesResponse.Item(
              item.getActivityId(),
              item.getStageId(),
              item.getStageNumber(),
              item.getTitle(),
              item.getDurationMinutes()),
          List.of());
    }

    Long hobbyId = tree.getHobby().getHobbyId();
    short currentStage = tree.getCurrentStageNumber();
    List<CandidateItem> candidates = activities.findCandidatesUpToStage(hobbyId, currentStage);
    if (candidates.isEmpty())
      return new NextActivitiesResponse(
          treeStatus,
          NextActivitiesResponse.Status.NO_CANDIDATES.name(),
          List.of(),
          null,
          List.of());

    try {
      return rank(userHobbyId, hobbyId, treeStatus, currentStage, candidates);
    } catch (NextActivityAiException e) {
      // AI outage degrades to free browsing instead of failing the whole read - API-29's
      // completion already proved growth never depends on this AI being reachable.
      return new NextActivitiesResponse(
          treeStatus,
          NextActivitiesResponse.Status.AI_UNAVAILABLE.name(),
          List.of(),
          null,
          candidates.stream().map(this::toItem).toList());
    }
  }

  private NextActivitiesResponse rank(
      Long userHobbyId,
      Long hobbyId,
      String treeStatus,
      short currentStage,
      List<CandidateItem> candidates) {
    var profile =
        aiClient.profile(new NextActivityProfileRequest(userHobbyId, profileRecords(userHobbyId)));
    var rankRequest =
        new NextActivityRankRequest(
            treeStatus,
            hobbyId,
            NextActivityStageConverter.toAiStage(currentStage),
            candidates.stream()
                .map(
                    c ->
                        new NextActivityRankRequest.Candidate(
                            c.getActivityId(),
                            hobbyId,
                            c.getStageId(),
                            NextActivityStageConverter.toAiStage(c.getStageNumber()),
                            c.getTitle(),
                            c.getDurationMinutes(),
                            true,
                            true))
                .toList(),
            profile.signals(),
            profile.groupPreferences(),
            profile.preferredDifficulty());
    NextActivityRankResponse ranked = aiClient.rank(rankRequest);

    var byId = new HashMap<Long, CandidateItem>();
    for (var candidate : candidates) byId.put(candidate.getActivityId(), candidate);
    var recommendedIds =
        ranked.items().stream()
            .limit(MAX_RECOMMENDED)
            .map(NextActivityRankResponse.Item::activityId)
            .toList();
    var recommended =
        recommendedIds.stream()
            .map(byId::get)
            .filter(java.util.Objects::nonNull)
            .map(this::toItem)
            .toList();
    var selfGuided =
        candidates.stream()
            .filter(c -> !recommendedIds.contains(c.getActivityId()))
            .map(this::toItem)
            .toList();
    String status =
        recommended.isEmpty()
            ? NextActivitiesResponse.Status.NO_CANDIDATES.name()
            : NextActivitiesResponse.Status.RECOMMENDED.name();
    return new NextActivitiesResponse(treeStatus, status, recommended, null, selfGuided);
  }

  private List<NextActivityProfileRequest.RecordInput> profileRecords(Long userHobbyId) {
    List<FinishedRecord> finished = records.findFinishedNotDeletedForProfile(userHobbyId);
    if (finished.isEmpty()) return List.of();
    var byId =
        feedbackAnalyses
            .findByRecordIdInAndStatus(
                finished.stream().map(FinishedRecord::getRecordId).toList(), Status.ANALYZED)
            .stream()
            .collect(Collectors.toMap(ActivityRecordFeedbackAnalysis::getRecordId, a -> a));
    return finished.stream()
        .filter(r -> byId.containsKey(r.getRecordId()))
        .map(
            r -> {
              var analysis = byId.get(r.getRecordId());
              return new NextActivityProfileRequest.RecordInput(
                  userHobbyId,
                  r.getRecordId(),
                  r.getFinishedAt(),
                  analysis.getReportedDifficulty(),
                  aspects(analysis));
            })
        .toList();
  }

  private List<NextActivityAnalyzeResponse.Aspect> aspects(
      ActivityRecordFeedbackAnalysis analysis) {
    if (analysis.getAspects() == null) return List.of();
    var parsed =
        mapper.readValue(analysis.getAspects(), NextActivityAnalyzeResponse.Aspect[].class);
    return parsed == null ? List.of() : List.of(parsed);
  }

  private NextActivitiesResponse.Item toItem(CandidateItem c) {
    return new NextActivitiesResponse.Item(
        c.getActivityId(),
        c.getStageId(),
        c.getStageNumber(),
        c.getTitle(),
        c.getDurationMinutes());
  }
}
