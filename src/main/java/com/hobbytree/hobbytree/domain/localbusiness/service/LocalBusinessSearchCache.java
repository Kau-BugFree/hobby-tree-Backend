package com.hobbytree.hobbytree.domain.localbusiness.service;

import com.hobbytree.hobbytree.domain.auth.service.RedisAuthStore;
import com.hobbytree.hobbytree.domain.localbusiness.dto.LocalBusinessResponse;
import java.time.Duration;
import java.util.List;
import java.util.Objects;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Component;

/**
 * Remembers which businesses a user's own search actually returned, so select() can verify a
 * submitted business against it instead of trusting whatever the client sends (#367).
 *
 * <p>Keys must stay under the {@code auth:} prefix - see RateLimiter's class Javadoc for why.
 */
@Component
public class LocalBusinessSearchCache {
  private static final Duration TTL = Duration.ofMinutes(5);

  private final StringRedisTemplate redis;

  public LocalBusinessSearchCache(StringRedisTemplate redis) {
    this.redis = redis;
  }

  public void store(Long userId, String hobby, List<LocalBusinessResponse> items) {
    for (LocalBusinessResponse item : items) {
      redis
          .opsForValue()
          .set(
              key(
                  userId,
                  hobby,
                  item.name(),
                  item.category(),
                  item.address(),
                  item.mapX(),
                  item.mapY()),
              "1",
              TTL);
      // The frontend only resends one address field, but doesn't say which of the two it showed.
      // A blank roadAddress (NaverLocalSearchClient doesn't validate it) must never become an
      // alias for "no address" - that would let a select() that omits address match a result
      // that actually had one.
      if (item.roadAddress() != null
          && !item.roadAddress().isBlank()
          && !Objects.equals(item.address(), item.roadAddress()))
        redis
            .opsForValue()
            .set(
                key(
                    userId,
                    hobby,
                    item.name(),
                    item.category(),
                    item.roadAddress(),
                    item.mapX(),
                    item.mapY()),
                "1",
                TTL);
    }
  }

  public boolean contains(
      Long userId,
      String hobby,
      String name,
      String category,
      String address,
      String mapX,
      String mapY) {
    return Boolean.TRUE.equals(
        redis.hasKey(key(userId, hobby, name, category, address, mapX, mapY)));
  }

  private String key(
      Long userId,
      String hobby,
      String name,
      String category,
      String address,
      String mapX,
      String mapY) {
    String canonical =
        String.join(
            "\u0000",
            hobby,
            nullToEmpty(name),
            nullToEmpty(category),
            nullToEmpty(address),
            nullToEmpty(mapX),
            nullToEmpty(mapY));
    return "auth:localbusiness:search:" + userId + ":" + RedisAuthStore.hash(canonical);
  }

  private String nullToEmpty(String value) {
    return value == null ? "" : value;
  }
}
