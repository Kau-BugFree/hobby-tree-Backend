package com.hobbytree.hobbytree.domain.idempotency;

import static org.assertj.core.api.Assertions.*;

import com.hobbytree.hobbytree.domain.idempotency.service.IdempotencyKeyCleanupScheduler;
import com.hobbytree.hobbytree.support.IntegrationTestSupport;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.beans.factory.annotation.Autowired;

// #378 review: a mock-based test cannot tell whether deleteByCreatedAtBefore actually ran
// without an active transaction (a custom @Modifying query method has none of its own) - only
// a real repository against a real database can show the row was actually deleted rather than
// the delete silently throwing TransactionRequiredException into the scheduler's own catch.
@EnabledIfEnvironmentVariable(named = "AUTH_INTEGRATION_TEST", matches = "true")
class IdempotencyKeyCleanupSchedulerIntegrationTests extends IntegrationTestSupport {
  @Autowired private IdempotencyKeyCleanupScheduler scheduler;

  @Test
  void actuallyDeletesAnExpiredRowAgainstTheRealDatabase() throws Exception {
    var signedIn = result(login());
    long userId = signedIn.path("userId").asLong();
    createdUsers.add(userId);

    long id =
        jdbc.queryForObject(
            "INSERT INTO idempotency_keys(user_id,endpoint,idempotency_key,request_hash,"
                + "created_at) VALUES (?,?,?,?,?) RETURNING idempotency_key_id",
            Long.class,
            userId,
            "POST /cleanup-test",
            UUID.randomUUID().toString(),
            "hash",
            Timestamp.from(Instant.now().minusSeconds(8 * 24 * 3600)));

    scheduler.deleteExpiredKeys();

    assertThat(
            jdbc.queryForObject(
                "SELECT count(*) FROM idempotency_keys WHERE idempotency_key_id=?",
                Integer.class,
                id))
        .isZero();
  }

  @Test
  void leavesAnExpiredPendingRowWithContextUntouched() throws Exception {
    var signedIn = result(login());
    long userId = signedIn.path("userId").asLong();
    createdUsers.add(userId);

    long id =
        jdbc.queryForObject(
            "INSERT INTO idempotency_keys(user_id,endpoint,idempotency_key,request_hash,"
                + "created_at,response_body) VALUES (?,?,?,?,?,CAST(? AS jsonb)) RETURNING"
                + " idempotency_key_id",
            Long.class,
            userId,
            "POST /cleanup-test",
            UUID.randomUUID().toString(),
            "hash",
            Timestamp.from(Instant.now().minusSeconds(8 * 24 * 3600)),
            "{\"reservationId\":123}");

    scheduler.deleteExpiredKeys();

    assertThat(
            jdbc.queryForObject(
                "SELECT count(*) FROM idempotency_keys WHERE idempotency_key_id=?",
                Integer.class,
                id))
        .isEqualTo(1);
    jdbc.update("DELETE FROM idempotency_keys WHERE idempotency_key_id=?", id);
  }

  @Test
  void leavesARecentRowUntouched() throws Exception {
    var signedIn = result(login());
    long userId = signedIn.path("userId").asLong();
    createdUsers.add(userId);

    long id =
        jdbc.queryForObject(
            "INSERT INTO idempotency_keys(user_id,endpoint,idempotency_key,request_hash)"
                + " VALUES (?,?,?,?) RETURNING idempotency_key_id",
            Long.class,
            userId,
            "POST /cleanup-test",
            UUID.randomUUID().toString(),
            "hash");

    scheduler.deleteExpiredKeys();

    assertThat(
            jdbc.queryForObject(
                "SELECT count(*) FROM idempotency_keys WHERE idempotency_key_id=?",
                Integer.class,
                id))
        .isEqualTo(1);
    jdbc.update("DELETE FROM idempotency_keys WHERE idempotency_key_id=?", id);
  }
}
