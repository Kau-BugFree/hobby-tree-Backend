package com.hobbytree.hobbytree.domain.idempotency.service;

import com.hobbytree.hobbytree.domain.idempotency.repository.IdempotencyKeyRepository;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

// Issue #378: idempotency_keys had no cleanup at all, so every COMPLETED request (and any
// abandoned PENDING row nobody ever retried) stayed forever. A week is far longer than any
// realistic client retry window, so nothing still-useful is removed.
@Slf4j
@Component
@RequiredArgsConstructor
public class IdempotencyKeyCleanupScheduler {
  private static final Duration RETENTION = Duration.ofDays(7);

  private final IdempotencyKeyRepository keys;
  private final Clock clock;

  // @Transactional is required here: unlike SimpleJpaRepository's built-in save()/delete(),
  // a custom @Modifying query method has no transaction of its own - every other @Modifying
  // method on IdempotencyKeyRepository is only ever called from an already-@Transactional
  // IdempotencyKeyService method, but this scheduler calls the repository directly with no
  // ambient transaction, so without this it throws TransactionRequiredException every run
  // (silently swallowed by the catch below, leaving every row untouched forever).
  @Scheduled(cron = "0 15 4 * * *", zone = "UTC")
  @Transactional
  public void deleteExpiredKeys() {
    Instant cutoff = clock.instant().minus(RETENTION);
    try {
      int deleted = keys.deleteByCreatedAtBefore(cutoff);
      if (deleted > 0) log.info("Deleted {} expired idempotency keys", deleted);
    } catch (RuntimeException e) {
      log.error("Failed to clean up expired idempotency keys", e);
    }
  }
}
