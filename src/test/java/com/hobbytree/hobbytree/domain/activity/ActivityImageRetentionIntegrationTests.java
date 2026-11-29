package com.hobbytree.hobbytree.domain.activity;

import static org.assertj.core.api.Assertions.*;

import com.hobbytree.hobbytree.support.IntegrationTestSupport;
import java.net.URI;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.test.context.TestPropertySource;
import tools.jackson.databind.JsonNode;

/**
 * Checks persisted URL references, not remote object existence or an implemented asset collector.
 */
@EnabledIfEnvironmentVariable(named = "AUTH_INTEGRATION_TEST", matches = "true")
@TestPropertySource(properties = "spring.jpa.open-in-view=false")
class ActivityImageRetentionIntegrationTests extends IntegrationTestSupport {
  private static final String HOBBY_IMAGE = "https://assets.example.invalid/hobby/original.png";
  private static final String OWN_IMAGE = "https://assets.example.invalid/activity/original.png";
  private static final String STEP_IMAGE = "https://assets.example.invalid/step/original.png";

  @Test
  void listAndDetailShareOwnThenHobbyThenNullThumbnailSelection() throws Exception {
    var f = fixture();
    assertThumbnails(f, HOBBY_IMAGE);
    jdbc.update(
        "UPDATE activities SET thumbnail_url=? WHERE activity_id=?", OWN_IMAGE, f.activity());
    assertThumbnails(f, OWN_IMAGE);
    jdbc.update("UPDATE hobbies SET thumbnail_url=NULL WHERE hobby_id=?", f.hobby());
    assertThumbnails(f, OWN_IMAGE);
    jdbc.update("UPDATE activities SET thumbnail_url=NULL WHERE activity_id=?", f.activity());
    assertThumbnails(f, null);
  }

  @Test
  void hobbyImageReplacementBumpsOnlyFallbackActivityAndNoopDoesNotBump() throws Exception {
    var f = fixture();
    long own = activity(f.stage());
    jdbc.update("UPDATE activities SET thumbnail_url=? WHERE activity_id=?", OWN_IMAGE, own);
    long fallbackVersion = version(f.activity());
    long ownVersion = version(own);
    jdbc.update("UPDATE hobbies SET thumbnail_url=? WHERE hobby_id=?", HOBBY_IMAGE, f.hobby());
    assertThat(version(f.activity())).isEqualTo(fallbackVersion);
    assertThat(version(own)).isEqualTo(ownVersion);
    jdbc.update(
        "UPDATE hobbies SET thumbnail_url='https://assets.example.invalid/hobby/replacement.png' WHERE hobby_id=?",
        f.hobby());
    assertThat(version(f.activity())).isEqualTo(fallbackVersion + 1);
    assertThat(version(own)).isEqualTo(ownVersion);
    assertThat(success(get(f.token(), "/api/v1/activities/" + own)).path("thumbnailUrl").asText())
        .isEqualTo(OWN_IMAGE);
  }

  @ParameterizedTest
  @ValueSource(booleans = {true, false})
  void snapshotsRetainOriginalOwnOrFallbackUrlAfterCatalogReplacementAndStepRemoval(boolean own)
      throws Exception {
    var f = fixture();
    if (own)
      jdbc.update(
          "UPDATE activities SET thumbnail_url=? WHERE activity_id=?", OWN_IMAGE, f.activity());
    long record = start(f);
    var contents =
        jdbc.queryForMap("SELECT * FROM activity_record_contents WHERE record_id=?", record);
    var steps = jdbc.queryForList("SELECT * FROM activity_record_steps WHERE record_id=?", record);
    String thumbnail =
        jdbc.queryForObject(
            "SELECT content_snapshot->>'thumbnailUrl' FROM activity_record_contents WHERE record_id=?",
            String.class,
            record);
    assertThat(thumbnail).isEqualTo(own ? OWN_IMAGE : HOBBY_IMAGE);
    long originalVersion = ((Number) contents.get("content_version")).longValue();

    jdbc.update(
        "UPDATE hobbies SET thumbnail_url='https://assets.example.invalid/hobby/new.png' WHERE hobby_id=?",
        f.hobby());
    jdbc.update(
        "UPDATE activities SET thumbnail_url='https://assets.example.invalid/activity/new.png' WHERE activity_id=?",
        f.activity());
    jdbc.update(
        "UPDATE activity_steps SET image_url='https://assets.example.invalid/step/new.png' WHERE activity_step_id=?",
        f.step());
    jdbc.update("DELETE FROM activity_steps WHERE activity_step_id=?", f.step());

    assertThat(jdbc.queryForMap("SELECT * FROM activity_record_contents WHERE record_id=?", record))
        .isEqualTo(contents);
    assertThat(jdbc.queryForList("SELECT * FROM activity_record_steps WHERE record_id=?", record))
        .isEqualTo(steps);
    var detail = success(get(f.token(), "/api/v1/activity-records/" + record));
    assertThat(detail.path("contentVersion").asLong()).isEqualTo(originalVersion);
    assertThat(detail.path("steps").get(0).path("imageUrl").asText()).isEqualTo(STEP_IMAGE);
    assertThat(detail.path("steps").get(0).path("stepId").asLong()).isEqualTo(f.step());
    assertThat(version(f.activity())).isGreaterThan(originalVersion);
    var resumed = startResponse(f);
    assertThat(resumed.statusCode()).as(resumed.body()).isEqualTo(200);
    assertThat(result(resumed).path("recordId").asLong()).isEqualTo(record);
    assertThat(result(resumed).path("contentVersion").asLong()).isEqualTo(originalVersion);
  }

  @Test
  void missingImagesRemainNullInHistoricalSnapshotWhenCatalogGetsImagesLater() throws Exception {
    var f = fixture();
    jdbc.update("UPDATE hobbies SET thumbnail_url=NULL WHERE hobby_id=?", f.hobby());
    jdbc.update("UPDATE activity_steps SET image_url=NULL WHERE activity_step_id=?", f.step());
    long record = start(f);
    jdbc.update("UPDATE hobbies SET thumbnail_url=? WHERE hobby_id=?", HOBBY_IMAGE, f.hobby());
    jdbc.update(
        "UPDATE activity_steps SET image_url=? WHERE activity_step_id=?", STEP_IMAGE, f.step());
    assertThat(
            jdbc.queryForObject(
                "SELECT content_snapshot->'thumbnailUrl'='null'::jsonb FROM activity_record_contents WHERE record_id=?",
                Boolean.class,
                record))
        .isTrue();
    var detail = success(get(f.token(), "/api/v1/activity-records/" + record));
    assertThat(detail.path("steps").get(0).path("imageUrl").isNull()).isTrue();
    var current = success(get(f.token(), "/api/v1/activities/" + f.activity()));
    assertThat(current.path("thumbnailUrl").asText()).isEqualTo(HOBBY_IMAGE);
    assertThat(current.path("steps").get(0).path("imageUrl").asText()).isEqualTo(STEP_IMAGE);
  }

  @Test
  void recordImageReferencesAreNotExposedToUnauthenticatedOrDifferentOwners() throws Exception {
    var f = fixture();
    long record = start(f);
    assertThat(get(null, "/api/v1/activities/" + f.activity()).statusCode()).isEqualTo(401);
    assertThat(get(null, "/api/v1/activity-records/" + record).statusCode()).isEqualTo(401);
    var other = fixture();
    var hidden = get(other.token(), "/api/v1/activity-records/" + record);
    assertThat(hidden.statusCode()).as(hidden.body()).isEqualTo(404);
    assertThat(mapper.readTree(hidden.body()).path("code").asText()).isEqualTo("RECORD404_1");
    assertThat(mapper.readTree(hidden.body()).path("result").isNull()).isTrue();
    assertThat(hidden.body()).doesNotContain(STEP_IMAGE);
  }

  private void assertThumbnails(Fixture f, String expected) throws Exception {
    var detail = success(get(f.token(), "/api/v1/activities/" + f.activity())).path("thumbnailUrl");
    var list = success(get(f.token(), "/api/v1/hobby-stages/" + f.stage() + "/activities"));
    assertThat(list.path("items").size()).isEqualTo(1);
    var listed = list.path("items").get(0).path("thumbnailUrl");
    assertThat(listed).isEqualTo(detail);
    if (expected == null) assertThat(detail.isNull()).isTrue();
    else assertThat(detail.asText()).isEqualTo(expected);
  }

  private long version(long activity) {
    return jdbc.queryForObject(
        "SELECT content_version FROM activities WHERE activity_id=?", Long.class, activity);
  }

  private long start(Fixture f) throws Exception {
    var response = startResponse(f);
    assertThat(response.statusCode()).as(response.body()).isEqualTo(201);
    return result(response).path("recordId").asLong();
  }

  private HttpResponse<String> startResponse(Fixture f) throws Exception {
    return client.send(
        HttpRequest.newBuilder(
                URI.create(
                    "http://127.0.0.1:"
                        + port
                        + "/api/v1/user-hobbies/"
                        + f.tree()
                        + "/activity-records"))
            .timeout(Duration.ofSeconds(12))
            .header("Authorization", "Bearer " + f.token())
            .header("Content-Type", "application/json")
            .POST(HttpRequest.BodyPublishers.ofString("{\"activityId\":" + f.activity() + "}"))
            .build(),
        HttpResponse.BodyHandlers.ofString());
  }

  private HttpResponse<String> get(String token, String path) throws Exception {
    var request =
        HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path))
            .timeout(Duration.ofSeconds(12))
            .GET();
    if (token != null) request.header("Authorization", "Bearer " + token);
    return client.send(request.build(), HttpResponse.BodyHandlers.ofString());
  }

  private JsonNode success(HttpResponse<String> response) {
    assertThat(response.statusCode()).as(response.body()).isEqualTo(200);
    return result(response);
  }

  private Fixture fixture() throws Exception {
    // Different social identities allow ownership tests without bypassing JWT verification.
    socialId = "image242-" + UUID.randomUUID();
    org.mockito.Mockito.when(
            verifier.verify(
                org.mockito.ArgumentMatchers.any(), org.mockito.ArgumentMatchers.anyString()))
        .thenReturn(socialId);
    var auth = result(login());
    long owner = auth.path("userId").asLong();
    createdUsers.add(owner);
    jdbc.update("UPDATE users SET account_status='ACTIVE' WHERE user_id=?", owner);
    long hobby =
        jdbc.queryForObject(
            "INSERT INTO hobbies(hobby_code,hobby_name,is_supported,thumbnail_url) VALUES(?,'TEST ONLY image242',true,?) RETURNING hobby_id",
            Long.class,
            "image242-test-" + UUID.randomUUID(),
            HOBBY_IMAGE);
    long stage =
        jdbc.queryForObject(
            "INSERT INTO hobby_stages(hobby_id,stage_number,stage_name) VALUES(?,0,'TEST ONLY') RETURNING hobby_stage_id",
            Long.class,
            hobby);
    long activity = activity(stage);
    long step =
        jdbc.queryForObject(
            "INSERT INTO activity_steps(activity_id,step_number,title,instruction,is_required,image_url) VALUES(?,1,'TEST ONLY','TEST ONLY',true,?) RETURNING activity_step_id",
            Long.class,
            activity,
            STEP_IMAGE);
    long tree =
        jdbc.queryForObject(
            "INSERT INTO user_hobbies(user_id,hobby_id) VALUES(?,?) RETURNING user_hobby_id",
            Long.class,
            owner,
            hobby);
    return new Fixture(
        owner, auth.path("accessToken").asText(), hobby, stage, activity, tree, step);
  }

  private long activity(long stage) {
    return jdbc.queryForObject(
        "INSERT INTO activities(hobby_stage_id,activity_code,activity_name,review_status) VALUES(?,?,'TEST ONLY image242','PUBLISHED') RETURNING activity_id",
        Long.class,
        stage,
        "image242-test-" + UUID.randomUUID());
  }

  @Override
  protected void cleanupSeededHobbies(long userId) {
    jdbc.update(
        "DELETE FROM user_hobbies WHERE hobby_id IN(SELECT hobby_id FROM hobbies WHERE hobby_code LIKE 'image242-test-%')");
    jdbc.update(
        "DELETE FROM activities WHERE hobby_stage_id IN(SELECT hs.hobby_stage_id FROM hobby_stages hs JOIN hobbies h USING(hobby_id) WHERE h.hobby_code LIKE 'image242-test-%')");
    jdbc.update(
        "DELETE FROM hobby_stages WHERE hobby_id IN(SELECT hobby_id FROM hobbies WHERE hobby_code LIKE 'image242-test-%')");
    jdbc.update("DELETE FROM hobbies WHERE hobby_code LIKE 'image242-test-%'");
    super.cleanupSeededHobbies(userId);
  }

  private record Fixture(
      long owner, String token, long hobby, long stage, long activity, long tree, long step) {}
}
