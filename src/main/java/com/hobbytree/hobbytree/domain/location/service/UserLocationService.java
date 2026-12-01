package com.hobbytree.hobbytree.domain.location.service;

import com.hobbytree.hobbytree.domain.auth.code.AuthErrorCode;
import com.hobbytree.hobbytree.domain.auth.exception.AuthException;
import com.hobbytree.hobbytree.domain.location.code.LocationErrorCode;
import com.hobbytree.hobbytree.domain.location.dto.LocationResponse;
import com.hobbytree.hobbytree.domain.location.dto.SetLocationRequest;
import com.hobbytree.hobbytree.domain.location.dto.SetLocationResponse;
import com.hobbytree.hobbytree.domain.location.entity.LocationConsent;
import com.hobbytree.hobbytree.domain.location.entity.LocationConsentType;
import com.hobbytree.hobbytree.domain.location.entity.LocationSource;
import com.hobbytree.hobbytree.domain.location.entity.UserLocation;
import com.hobbytree.hobbytree.domain.location.repository.LocationConsentRepository;
import com.hobbytree.hobbytree.domain.location.repository.UserLocationRepository;
import com.hobbytree.hobbytree.domain.region.entity.Region;
import com.hobbytree.hobbytree.domain.region.entity.RegionLevel;
import com.hobbytree.hobbytree.domain.region.repository.RegionRepository;
import com.hobbytree.hobbytree.domain.user.entity.AccountStatus;
import com.hobbytree.hobbytree.domain.user.entity.User;
import com.hobbytree.hobbytree.domain.user.repository.UserRepository;
import com.hobbytree.hobbytree.global.exception.ProjectException;
import com.hobbytree.hobbytree.global.ratelimit.RateLimiter;
import java.time.Duration;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

@Service
public class UserLocationService {
  private static final String RATE_BUCKET = "location-kakao-resolve";
  private static final int RATE_LIMIT = 10;
  private static final Duration RATE_WINDOW = Duration.ofSeconds(60);

  private final UserRepository users;
  private final UserLocationRepository userLocations;
  private final RegionRepository regions;
  private final LocationConsentRepository consents;
  private final KakaoCoordinateRegionResolver kakaoResolver;
  private final RateLimiter rateLimiter;
  private final TransactionTemplate transactions;

  public UserLocationService(
      UserRepository users,
      UserLocationRepository userLocations,
      RegionRepository regions,
      LocationConsentRepository consents,
      KakaoCoordinateRegionResolver kakaoResolver,
      RateLimiter rateLimiter,
      PlatformTransactionManager transactionManager) {
    this.users = users;
    this.userLocations = userLocations;
    this.regions = regions;
    this.consents = consents;
    this.kakaoResolver = kakaoResolver;
    this.rateLimiter = rateLimiter;
    this.transactions = new TransactionTemplate(transactionManager);
  }

  // No method-level @Transactional: resolveDeviceRegionId() below may call the real Kakao
  // API, which must never run while holding the user's row lock or a DB connection - a slow
  // or hung call would otherwise block every other request touching this user's row for as
  // long as Kakao takes. Each DB-bound step instead opens its own short transaction via
  // `transactions`, the same split AiRecommendationService.create() uses around its own
  // external call.
  public SetLocationResponse set(Long userId, SetLocationRequest request) {
    // Fails fast on a bad account before even attempting the (possibly rate-limited) Kakao
    // call; re-locked fresh in persist() below right before the actual write.
    transactions.executeWithoutResult(status -> lockActiveUser(userId));

    LocationSource source = parseSource(request.source());
    Long regionId =
        source == LocationSource.MANUAL
            ? resolveManualRegionId(request)
            : resolveDeviceRegionId(userId, request);

    return transactions.execute(
        status -> persist(userId, source, regionId, request.consentVersion()));
  }

  // Serializes same-user requests, including the first one with no row yet - the lock is
  // acquired here, inside this short transaction, never across the Kakao call above.
  private SetLocationResponse persist(
      Long userId, LocationSource source, Long regionId, String consentVersion) {
    User user = lockActiveUser(userId);
    // LocationConsentService.record() holds this same lock while withdrawing consent and
    // clearing any existing DEVICE location - re-checking here, under the lock, closes the
    // window where a withdrawal could land between resolveDeviceRegionId()'s Kakao call above
    // and this write, which would otherwise write a DEVICE location back right after it was
    // cleared for revoked consent.
    if (source == LocationSource.DEVICE) requireAgreedConsent(userId, consentVersion);

    Region region =
        regions
            .findById(regionId)
            .filter(r -> r.getLevel() == RegionLevel.SIGUNGU)
            .orElseThrow(() -> new ProjectException(LocationErrorCode.REGION_NOT_FOUND));

    UserLocation location =
        userLocations
            .findByUserId(user.getUserId())
            .map(
                existing -> {
                  existing.replace(region.getRegionId(), source);
                  return existing;
                })
            .orElseGet(() -> UserLocation.of(user.getUserId(), region.getRegionId(), source));
    // updatedAt is DB-generated (@UpdateTimestamp(source = SourceType.DB)); flush now so the
    // INSERT/UPDATE runs and Hibernate reads the fresh value back before the response is built.
    userLocations.saveAndFlush(location);

    return new SetLocationResponse(user.getUserId(), toLocationResponse(region, location));
  }

  private Long resolveManualRegionId(SetLocationRequest request) {
    if (request.regionId() == null
        || request.latitude() != null
        || request.longitude() != null
        || request.consentVersion() != null)
      throw new ProjectException(LocationErrorCode.INVALID_SOURCE_FIELDS);
    return request.regionId();
  }

  private Long resolveDeviceRegionId(Long userId, SetLocationRequest request) {
    if (request.regionId() != null
        || request.latitude() == null
        || request.longitude() == null
        || request.consentVersion() == null
        || request.latitude() < -90
        || request.latitude() > 90
        || request.longitude() < -180
        || request.longitude() > 180)
      throw new ProjectException(LocationErrorCode.INVALID_SOURCE_FIELDS);

    requireAgreedConsent(userId, request.consentVersion());

    rateLimiter.require(RATE_BUCKET, userId, RATE_LIMIT, RATE_WINDOW);
    return kakaoResolver.resolveSigunguRegionId(request.latitude(), request.longitude());
  }

  private void requireAgreedConsent(Long userId, String consentVersion) {
    var consent =
        consents
            .findFirstByUserIdAndConsentTypeOrderByRecordedAtDescLocationConsentIdDesc(
                userId, LocationConsentType.NEARBY_EXPERIENCES)
            .filter(LocationConsent::isAgreed)
            .orElseThrow(() -> new ProjectException(LocationErrorCode.CONSENT_MISSING));
    if (!consent.getVersion().equals(consentVersion))
      throw new ProjectException(LocationErrorCode.CONSENT_VERSION_MISMATCH);
  }

  private LocationSource parseSource(String source) {
    try {
      return LocationSource.valueOf(source);
    } catch (RuntimeException e) {
      throw new ProjectException(LocationErrorCode.INVALID_SOURCE_FIELDS);
    }
  }

  private LocationResponse toLocationResponse(Region region, UserLocation location) {
    return new LocationResponse(
        region.getRegionId(),
        region.getName(),
        region.getFullName(),
        region.getLevel().name(),
        region.getParentRegionId(),
        location.getSource().name(),
        location.getUpdatedAt());
  }

  private User lockActiveUser(Long userId) {
    User user =
        users.findForLogin(userId).orElseThrow(() -> new AuthException(AuthErrorCode.ACCESS_TOKEN));
    if (user.getAccountStatus() == AccountStatus.SUSPENDED)
      throw new AuthException(AuthErrorCode.SUSPENDED);
    if (user.getAccountStatus() == AccountStatus.WITHDRAWN)
      throw new AuthException(AuthErrorCode.WITHDRAWN_ACCESS);
    if (user.getAccountStatus() == AccountStatus.PENDING_ONBOARDING)
      throw new AuthException(AuthErrorCode.ONBOARDING_INCOMPLETE);
    return user;
  }
}
