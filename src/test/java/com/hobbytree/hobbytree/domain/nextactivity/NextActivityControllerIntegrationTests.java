package com.hobbytree.hobbytree.domain.nextactivity;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAiClient;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAiException;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityProfileRequest;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityProfileResponse;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityRankRequest;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityRankResponse;
import com.hobbytree.hobbytree.support.IntegrationTestSupport;
import java.net.URI;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.mockito.ArgumentCaptor;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import tools.jackson.databind.JsonNode;

@EnabledIfEnvironmentVariable(named = "AUTH_INTEGRATION_TEST", matches = "true")
class NextActivityControllerIntegrationTests extends IntegrationTestSupport {
  @MockitoBean private NextActivityAiClient ai;

  @Test
  void aBrandNewTreeWithNoPublishedActivitiesHasNoCandidates() throws Exception {
    var f = fixture();
    var body = result(get(f, "/api/v1/user-hobbies/" + f.tree() + "/next-activities"));
    assertThat(body.path("status").asText()).isEqualTo("NO_CANDIDATES");
    assertThat(body.path("recommended")).isEmpty();
    assertThat(body.path("selfGuided")).isEmpty();
    assertThat(body.path("resume").isNull()).isTrue();
  }

  @Test
  void unsupportedHobbyOffersNeitherRecommendationsNorSelfGuidedCandidates() throws Exception {
    var f = fixture();
    activity(f.stage());
    jdbc.update(
        "UPDATE hobbies SET is_supported=false WHERE hobby_id="
            + "(SELECT hobby_id FROM hobby_stages WHERE hobby_stage_id=?)",
        f.stage());

    var body = result(get(f, "/api/v1/user-hobbies/" + f.tree() + "/next-activities"));

    assertThat(body.path("status").asText()).isEqualTo("NO_CANDIDATES");
    assertThat(body.path("recommended")).isEmpty();
    assertThat(body.path("selfGuided")).isEmpty();
    assertThat(body.path("resume").isNull()).isTrue();
    verifyNoInteractions(ai);
  }

  // Mirrors ActivityRecordStartIntegrationTests.rejectsUncuratedEmptyAndAnyOptionalStepWithout
  // FabricatingARecord(): a published activity with no steps is not actually startable and must
  // never be offered as a candidate.
  @Test
  void aPublishedActivityWithNoStepsIsNotOfferedAsACandidate() throws Exception {
    var f = fixture();
    activityWithoutSteps(f.stage());
    var body = result(get(f, "/api/v1/user-hobbies/" + f.tree() + "/next-activities"));
    assertThat(body.path("status").asText()).isEqualTo("NO_CANDIDATES");
    assertThat(body.path("selfGuided")).isEmpty();
    verifyNoInteractions(ai);
  }

  // Postgres's trim() strips only the space character; a tab- or newline-only step title would
  // slip past it while still being Java's String.isBlank(), which NOT_STARTABLE actually checks.
  @Test
  void aTabOrNewlineOnlyStepTitleIsNotOfferedAsACandidate() throws Exception {
    var f = fixture();
    activityWithWhitespaceOnlyStepTitle(f.stage());
    var body = result(get(f, "/api/v1/user-hobbies/" + f.tree() + "/next-activities"));
    assertThat(body.path("status").asText()).isEqualTo("NO_CANDIDATES");
    assertThat(body.path("selfGuided")).isEmpty();
    verifyNoInteractions(ai);
  }

  @Test
  void anInProgressRecordIsReturnedAsResumeWithoutCallingTheAi() throws Exception {
    var f = fixture();
    long activity = activity(f.stage());
    jdbc.update(
        "INSERT INTO activity_records(user_hobby_id,activity_id,activity_status)"
            + " VALUES(?,?,'IN_PROGRESS')",
        f.tree(),
        activity);
    var body = result(get(f, "/api/v1/user-hobbies/" + f.tree() + "/next-activities"));
    assertThat(body.path("status").asText()).isEqualTo("RESUME");
    assertThat(body.path("resume").path("activityId").asLong()).isEqualTo(activity);
    assertThat(body.path("recommended")).isEmpty();
    verifyNoInteractions(ai);
  }

  @Test
  void aPausedTreeIsInactiveWithoutCallingTheAi() throws Exception {
    var f = fixture();
    jdbc.update("UPDATE user_hobbies SET tree_status='PAUSED' WHERE user_hobby_id=?", f.tree());
    var body = result(get(f, "/api/v1/user-hobbies/" + f.tree() + "/next-activities"));
    assertThat(body.path("status").asText()).isEqualTo("INACTIVE");
    verifyNoInteractions(ai);
  }

  @Test
  void anotherUsersTreeIsNotFound() throws Exception {
    var f = fixture();
    var other = fixture();
    var response = get(other, "/api/v1/user-hobbies/" + f.tree() + "/next-activities");
    assertThat(response.statusCode()).isEqualTo(404);
  }

  @Test
  void aiOutageFallsBackToSelfGuidedWithAllCandidates() throws Exception {
    var f = fixture();
    long activity = activity(f.stage());
    when(ai.profile(notNull()))
        .thenThrow(new NextActivityAiException(NextActivityAiException.Reason.UNAVAILABLE));
    var body = result(get(f, "/api/v1/user-hobbies/" + f.tree() + "/next-activities"));
    assertThat(body.path("status").asText()).isEqualTo("AI_UNAVAILABLE");
    assertThat(body.path("recommended")).isEmpty();
    assertThat(body.path("selfGuided").path(0).path("activityId").asLong()).isEqualTo(activity);
  }

  @Test
  void aSuccessfulRankConvertsAiStagesBackToBackendStagesInRecommendedItems() throws Exception {
    var f = fixture();
    long activity = activity(f.stage());
    when(ai.profile(notNull())).thenReturn(new NextActivityProfileResponse(List.of(), null, null));
    when(ai.rank(notNull()))
        .thenReturn(
            new NextActivityRankResponse(
                "RECOMMENDED", List.of(new NextActivityRankResponse.Item(activity, f.stage(), 1))));
    var body = result(get(f, "/api/v1/user-hobbies/" + f.tree() + "/next-activities"));
    assertThat(body.path("status").asText()).isEqualTo("RECOMMENDED");
    assertThat(body.path("recommended").path(0).path("activityId").asLong()).isEqualTo(activity);
    assertThat(body.path("recommended").path(0).path("stageNumber").asInt()).isZero();
    assertThat(body.path("selfGuided")).isEmpty();
  }

  // [A, A, B] must not spend both recommended slots on A while pushing distinct candidate B to
  // self-guided - dedupe before limiting to MAX_RECOMMENDED, not after.
  @Test
  void duplicateActivityIdsInTheAiResponseDoNotWasteARecommendedSlot() throws Exception {
    var f = fixture();
    long a = activity(f.stage());
    long b = activity(f.stage());
    when(ai.profile(notNull())).thenReturn(new NextActivityProfileResponse(List.of(), null, null));
    when(ai.rank(notNull()))
        .thenReturn(
            new NextActivityRankResponse(
                "RECOMMENDED",
                List.of(
                    new NextActivityRankResponse.Item(a, f.stage(), 1),
                    new NextActivityRankResponse.Item(a, f.stage(), 1),
                    new NextActivityRankResponse.Item(b, f.stage(), 1))));
    var body = result(get(f, "/api/v1/user-hobbies/" + f.tree() + "/next-activities"));
    var recommendedIds =
        java.util.stream.StreamSupport.stream(body.path("recommended").spliterator(), false)
            .map(item -> item.path("activityId").asLong())
            .toList();
    assertThat(recommendedIds).containsExactlyInAnyOrder(a, b);
    assertThat(body.path("selfGuided")).isEmpty();
  }

  // A structurally valid HTTP 200 with a null items list (or a null element inside it) must
  // degrade to AI_UNAVAILABLE, not throw a 500 past the only catch this read path has.
  @Test
  void aNullItemsListFromAiDegradesToAiUnavailableInsteadOfFailing() throws Exception {
    var f = fixture();
    long activity = activity(f.stage());
    when(ai.profile(notNull())).thenReturn(new NextActivityProfileResponse(List.of(), null, null));
    when(ai.rank(notNull())).thenReturn(new NextActivityRankResponse("RECOMMENDED", null));
    var body = result(get(f, "/api/v1/user-hobbies/" + f.tree() + "/next-activities"));
    assertThat(body.path("status").asText()).isEqualTo("AI_UNAVAILABLE");
    assertThat(body.path("recommended")).isEmpty();
    assertThat(body.path("selfGuided").path(0).path("activityId").asLong()).isEqualTo(activity);
  }

  // API-50: a soft-deleted record's feedback must drop out of the AI profile call immediately,
  // even though the record and its ANALYZED feedback_analysis row both still physically exist.
  @Test
  void aSoftDeletedRecordsFeedbackIsExcludedFromTheAiProfileCall() throws Exception {
    var f = fixture();
    activity(f.stage()); // a candidate must exist, or the read short-circuits before calling ai
    long kept = finishedAndAnalyzedRecord(f, "HARD");
    long deleted = finishedAndAnalyzedRecord(f, "EASY");
    softDelete(deleted);
    when(ai.profile(notNull())).thenReturn(new NextActivityProfileResponse(List.of(), null, null));
    when(ai.rank(notNull())).thenReturn(new NextActivityRankResponse("NO_CANDIDATES", List.of()));

    result(get(f, "/api/v1/user-hobbies/" + f.tree() + "/next-activities"));

    var captor = ArgumentCaptor.forClass(NextActivityProfileRequest.class);
    verify(ai).profile(captor.capture());
    var recordIds = captor.getValue().records().stream().map(r -> r.recordId()).toList();
    assertThat(recordIds).contains(kept).doesNotContain(deleted);
  }

  // #497: without these ids the AI treats every candidate as new and keeps recommending the same
  // finished activities.
  @Test
  void onlyThisTreesCompletedActivitiesAreSentToTheAiOnceEach() throws Exception {
    var f = fixture();
    long completed = activity(f.stage());
    long partial = activity(f.stage());
    long notDone = activity(f.stage());
    long deleted = activity(f.stage());
    long otherTreeOnly = activity(f.stage());
    record(f.tree(), completed, "COMPLETED");
    record(f.tree(), completed, "COMPLETED");
    record(f.tree(), partial, "PARTIAL");
    record(f.tree(), notDone, "NOT_DONE");
    softDelete(record(f.tree(), deleted, "COMPLETED"));
    record(otherTreeOfSameHobby(f), otherTreeOnly, "COMPLETED");
    when(ai.profile(notNull())).thenReturn(new NextActivityProfileResponse(List.of(), null, null));
    when(ai.rank(notNull()))
        .thenReturn(
            new NextActivityRankResponse(
                "RECOMMENDED", List.of(new NextActivityRankResponse.Item(partial, f.stage(), 1))));

    var body = result(get(f, "/api/v1/user-hobbies/" + f.tree() + "/next-activities"));

    var captor = ArgumentCaptor.forClass(NextActivityRankRequest.class);
    verify(ai).rank(captor.capture());
    assertThat(captor.getValue().completedActivityIds()).containsExactly(completed);
    // Still a candidate: the AI needs it to offer a replay once everything is completed.
    assertThat(captor.getValue().candidates())
        .extracting(NextActivityRankRequest.Candidate::activityId)
        .containsExactlyInAnyOrder(completed, partial, notDone, deleted, otherTreeOnly);
    assertThat(activityIds(body.path("selfGuided")))
        .containsExactly(notDone, deleted, otherTreeOnly, completed);
  }

  @Test
  void aiOutageListsCompletedActivitiesLastInSelfGuided() throws Exception {
    var f = fixture();
    long completed = activity(f.stage());
    long first = activity(f.stage());
    long second = activity(f.stage());
    record(f.tree(), completed, "COMPLETED");
    when(ai.profile(notNull()))
        .thenThrow(new NextActivityAiException(NextActivityAiException.Reason.UNAVAILABLE));

    var body = result(get(f, "/api/v1/user-hobbies/" + f.tree() + "/next-activities"));

    assertThat(body.path("status").asText()).isEqualTo("AI_UNAVAILABLE");
    assertThat(activityIds(body.path("selfGuided"))).containsExactly(first, second, completed);
  }

  // #498: the AI can only prefer or avoid an activity group when the record and the candidates
  // carry the same catalog category.
  @Test
  void activityGroupsReachTheAiAndItsGroupPreferencesReachTheRanking() throws Exception {
    var f = fixture();
    long piano = activity(f.stage(), " 피아노 ");
    long blank = activity(f.stage(), " ");
    long none = activity(f.stage(), null);
    long recordId = finishedAndAnalyzedRecord(f, "APPROPRIATE");
    long guitar =
        jdbc.queryForObject(
            "SELECT activity_id FROM activity_records WHERE activity_record_id=?",
            Long.class,
            recordId);
    jdbc.update("UPDATE activities SET category='기타' WHERE activity_id=?", guitar);
    var preferences =
        mapper.readTree(
            "[{\"activityGroup\":\"기타\",\"category\":\"ENJOYMENT\",\"polarity\":\"NEGATIVE\"}]");
    when(ai.profile(notNull()))
        .thenReturn(new NextActivityProfileResponse(List.of(), preferences, null));
    when(ai.rank(notNull()))
        .thenReturn(
            new NextActivityRankResponse(
                "RECOMMENDED", List.of(new NextActivityRankResponse.Item(piano, f.stage(), 1))));

    result(get(f, "/api/v1/user-hobbies/" + f.tree() + "/next-activities"));

    var profile = ArgumentCaptor.forClass(NextActivityProfileRequest.class);
    verify(ai).profile(profile.capture());
    assertThat(profile.getValue().records())
        .extracting(NextActivityProfileRequest.RecordInput::activityGroup)
        .containsExactly("기타");
    var rank = ArgumentCaptor.forClass(NextActivityRankRequest.class);
    verify(ai).rank(rank.capture());
    assertThat(rank.getValue().groupPreferences()).isEqualTo(preferences);
    // A blank group must become null: the AI rejects the whole request for an empty string.
    assertThat(rank.getValue().candidates())
        .extracting(
            NextActivityRankRequest.Candidate::activityId,
            NextActivityRankRequest.Candidate::activityGroup)
        .containsExactlyInAnyOrder(
            tuple(piano, "피아노"), tuple(blank, null), tuple(none, null), tuple(guitar, "기타"));
  }

  @Test
  void candidatesAlternateGroupsWithinEachStageAndKeepCompletedLast() throws Exception {
    var f = fixture();
    long nextStage =
        jdbc.queryForObject(
            "INSERT INTO hobby_stages(hobby_id,stage_number,stage_name)"
                + " SELECT hobby_id,1,'TEST ONLY nextactivity 1' FROM user_hobbies"
                + " WHERE user_hobby_id=? RETURNING hobby_stage_id",
            Long.class,
            f.tree());
    jdbc.update("UPDATE user_hobbies SET current_stage_number=1 WHERE user_hobby_id=?", f.tree());
    long completed = activity(f.stage(), "기타");
    long guitar1 = activity(f.stage(), "기타");
    long guitar2 = activity(f.stage(), "기타");
    long guitar3 = activity(f.stage(), "기타");
    long piano1 = activity(f.stage(), "피아노");
    long piano2 = activity(f.stage(), "피아노");
    long upperGuitar1 = activity(nextStage, "기타");
    long upperGuitar2 = activity(nextStage, "기타");
    long upperPiano = activity(nextStage, "피아노");
    record(f.tree(), completed, "COMPLETED");
    when(ai.profile(notNull()))
        .thenThrow(new NextActivityAiException(NextActivityAiException.Reason.UNAVAILABLE));

    for (int refresh = 0; refresh < 2; refresh++) {
      var body = result(get(f, "/api/v1/user-hobbies/" + f.tree() + "/next-activities"));
      assertThat(activityIds(body.path("selfGuided")))
          .containsExactly(
              guitar1,
              piano1,
              guitar2,
              piano2,
              guitar3,
              upperGuitar1,
              upperPiano,
              upperGuitar2,
              completed);
    }
  }

  private long activity(long stage, String category) {
    long id = activity(stage);
    jdbc.update("UPDATE activities SET category=? WHERE activity_id=?", category, id);
    return id;
  }

  private List<Long> activityIds(JsonNode items) {
    return java.util.stream.StreamSupport.stream(items.spliterator(), false)
        .map(item -> item.path("activityId").asLong())
        .toList();
  }

  private long record(long tree, long activity, String status) {
    return jdbc.queryForObject(
        "INSERT INTO activity_records(user_hobby_id,activity_id,activity_status,finished_at)"
            + " VALUES(?,?,?,now()) RETURNING activity_record_id",
        Long.class,
        tree,
        activity,
        status);
  }

  private long otherTreeOfSameHobby(Fixture f) throws Exception {
    when(verifier.verify(any(), anyString())).thenReturn("na-other-" + UUID.randomUUID());
    long other = result(login()).path("userId").asLong();
    createdUsers.add(other);
    return jdbc.queryForObject(
        "INSERT INTO user_hobbies(user_id,hobby_id)"
            + " SELECT ?,hobby_id FROM user_hobbies WHERE user_hobby_id=? RETURNING user_hobby_id",
        Long.class,
        other,
        f.tree());
  }

  // One statement so the deferred require_activity_deletion_receipt trigger (added in V31 for
  // API-50) sees both rows already consistent when it fires at this implicit commit.
  private void softDelete(long recordId) {
    jdbc.update(
        "WITH upd AS (UPDATE activity_records SET deleted_at=now()"
            + " WHERE activity_record_id=? RETURNING deleted_at)"
            + " INSERT INTO activity_record_deletions(record_id,deleted_at,growth_action,"
            + "growth_before,growth_after,response_payload)"
            + " SELECT ?,deleted_at,'NONE','{}'::jsonb,'{}'::jsonb,'{}'::jsonb FROM upd",
        recordId,
        recordId);
  }

  private long finishedAndAnalyzedRecord(Fixture f, String reportedDifficulty) {
    long activity = activity(f.stage());
    long recordId =
        jdbc.queryForObject(
            "INSERT INTO activity_records(user_hobby_id,activity_id,activity_status,finished_at)"
                + " VALUES(?,?,'COMPLETED',now()) RETURNING activity_record_id",
            Long.class,
            f.tree(),
            activity);
    jdbc.update(
        "INSERT INTO activity_record_feedback_analysis(record_id,status,attempts,"
            + "next_attempt_at,reported_difficulty,analyzed_at)"
            + " VALUES(?,'ANALYZED',0,now(),?,now())",
        recordId,
        reportedDifficulty);
    return recordId;
  }

  private HttpResponse<String> get(Fixture f, String path) throws Exception {
    return client.send(
        HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path))
            .header("Authorization", "Bearer " + f.token())
            .GET()
            .build(),
        HttpResponse.BodyHandlers.ofString());
  }

  // Startable: one required step with a non-blank title and instruction, matching
  // ActivityRecordStartService.start()'s own requirement for a brand-new start.
  private long activity(long stage) {
    long id =
        jdbc.queryForObject(
            "INSERT INTO activities(hobby_stage_id,activity_code,activity_name,review_status,"
                + "expected_total_minutes) VALUES(?,?,'TEST ONLY nextactivity candidate',"
                + "'PUBLISHED',40) RETURNING activity_id",
            Long.class,
            stage,
            "na-test-" + UUID.randomUUID());
    jdbc.update(
        "INSERT INTO activity_steps(activity_id,step_number,title,instruction,is_required)"
            + " VALUES(?,1,'TEST ONLY step','TEST ONLY instruction',true)",
        id);
    return id;
  }

  private long activityWithoutSteps(long stage) {
    return jdbc.queryForObject(
        "INSERT INTO activities(hobby_stage_id,activity_code,activity_name,review_status,"
            + "expected_total_minutes) VALUES(?,?,'TEST ONLY nextactivity not startable',"
            + "'PUBLISHED',40) RETURNING activity_id",
        Long.class,
        stage,
        "na-test-" + UUID.randomUUID());
  }

  private long activityWithWhitespaceOnlyStepTitle(long stage) {
    long id =
        jdbc.queryForObject(
            "INSERT INTO activities(hobby_stage_id,activity_code,activity_name,review_status,"
                + "expected_total_minutes) VALUES(?,?,'TEST ONLY nextactivity not startable',"
                + "'PUBLISHED',40) RETURNING activity_id",
            Long.class,
            stage,
            "na-test-" + UUID.randomUUID());
    jdbc.update(
        "INSERT INTO activity_steps(activity_id,step_number,title,instruction,is_required)"
            + " VALUES(?,1,?,'TEST ONLY instruction',true)",
        id,
        "\t\n");
    return id;
  }

  private Fixture fixture() throws Exception {
    when(verifier.verify(any(), anyString())).thenReturn("na-member-" + UUID.randomUUID());
    var signedIn = result(login());
    long owner = signedIn.path("userId").asLong();
    createdUsers.add(owner);
    jdbc.update("UPDATE users SET account_status='ACTIVE' WHERE user_id=?", owner);
    String token = signedIn.path("accessToken").asText();
    long hobby =
        jdbc.queryForObject(
            "INSERT INTO hobbies(hobby_code,hobby_name,is_supported,indoor_outdoor,thumbnail_url)"
                + " VALUES(?,'TEST ONLY nextactivity hobby',true,'OUTDOOR',"
                + "'https://example.invalid/nextactivity-hobby.png') RETURNING hobby_id",
            Long.class,
            "na-test-" + UUID.randomUUID());
    long stage =
        jdbc.queryForObject(
            "INSERT INTO hobby_stages(hobby_id,stage_number,stage_name) VALUES(?,0,'TEST ONLY"
                + " nextactivity') RETURNING hobby_stage_id",
            Long.class,
            hobby);
    long tree =
        jdbc.queryForObject(
            "INSERT INTO user_hobbies(user_id,hobby_id) VALUES(?,?) RETURNING user_hobby_id",
            Long.class,
            owner,
            hobby);
    return new Fixture(token, tree, stage);
  }

  private record Fixture(String token, long tree, long stage) {}

  @Override
  protected void cleanupSeededHobbies(long userId) {
    jdbc.update(
        "DELETE FROM user_hobbies WHERE hobby_id IN"
            + " (SELECT hobby_id FROM hobbies WHERE hobby_code LIKE 'na-test-%')");
    jdbc.update(
        "DELETE FROM activities WHERE hobby_stage_id IN"
            + " (SELECT hs.hobby_stage_id FROM hobby_stages hs JOIN hobbies h"
            + " ON h.hobby_id=hs.hobby_id WHERE h.hobby_code LIKE 'na-test-%')");
    jdbc.update(
        "DELETE FROM hobby_stages WHERE hobby_id IN"
            + " (SELECT hobby_id FROM hobbies WHERE hobby_code LIKE 'na-test-%')");
    jdbc.update("DELETE FROM hobbies WHERE hobby_code LIKE 'na-test-%'");
    super.cleanupSeededHobbies(userId);
  }
}
