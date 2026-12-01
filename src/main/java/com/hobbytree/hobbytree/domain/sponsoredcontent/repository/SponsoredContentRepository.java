package com.hobbytree.hobbytree.domain.sponsoredcontent.repository;

import com.hobbytree.hobbytree.domain.sponsoredcontent.entity.SponsoredContent;
import com.hobbytree.hobbytree.domain.sponsoredcontent.entity.SponsoredContentStatus;
import java.time.Instant;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface SponsoredContentRepository extends JpaRepository<SponsoredContent, Long> {

  // Same visibility rule as ActivitySponsoredContentRepository.findVisibleByActivityId:
  // status=ACTIVE and the current time falls inside the optional starts/ends window.
  @Query(
      "select count(c) > 0 from SponsoredContent c"
          + " where c.sponsoredContentId = :id"
          + " and c.status = :status"
          + " and (c.startsAt is null or c.startsAt <= :now)"
          + " and (c.endsAt is null or c.endsAt > :now)")
  boolean existsVisibleById(
      @Param("id") Long id,
      @Param("status") SponsoredContentStatus status,
      @Param("now") Instant now);
}
