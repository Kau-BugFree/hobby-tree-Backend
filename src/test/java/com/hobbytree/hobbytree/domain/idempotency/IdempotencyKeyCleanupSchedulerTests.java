package com.hobbytree.hobbytree.domain.idempotency;

import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

import com.hobbytree.hobbytree.domain.idempotency.repository.IdempotencyKeyRepository;
import com.hobbytree.hobbytree.domain.idempotency.service.IdempotencyKeyCleanupScheduler;
import java.time.Clock;
import java.time.Instant;
import java.time.ZoneOffset;
import org.junit.jupiter.api.Test;

class IdempotencyKeyCleanupSchedulerTests {
  @Test
  void deletesRowsOlderThanTheSevenDayRetentionWindow() {
    var keys = mock(IdempotencyKeyRepository.class);
    var clock = Clock.fixed(Instant.parse("2026-01-08T04:15:00Z"), ZoneOffset.UTC);
    when(keys.deleteByCreatedAtBefore(any())).thenReturn(3);

    new IdempotencyKeyCleanupScheduler(keys, clock).deleteExpiredKeys();

    verify(keys).deleteByCreatedAtBefore(Instant.parse("2026-01-01T04:15:00Z"));
  }

  @Test
  void aFailingDeleteDoesNotPropagate() {
    var keys = mock(IdempotencyKeyRepository.class);
    var clock = Clock.fixed(Instant.parse("2026-01-08T04:15:00Z"), ZoneOffset.UTC);
    when(keys.deleteByCreatedAtBefore(any())).thenThrow(new RuntimeException("boom"));

    new IdempotencyKeyCleanupScheduler(keys, clock).deleteExpiredKeys();
  }
}
