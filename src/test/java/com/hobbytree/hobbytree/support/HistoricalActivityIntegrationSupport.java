package com.hobbytree.hobbytree.support;

import com.hobbytree.hobbytree.domain.activity.repository.ActivityRecordSnapshotRepository;
import com.hobbytree.hobbytree.domain.activity.service.ActivityDetailService;
import java.time.Instant;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;
import tools.jackson.databind.node.ObjectNode;

/** Seeds pre-policy records in the isolated DB without weakening the current start API. */
public abstract class HistoricalActivityIntegrationSupport extends IntegrationTestSupport {
  @Autowired private ActivityDetailService historicalDetails;
  @Autowired private ActivityRecordSnapshotRepository historicalSnapshots;
  @Autowired private PlatformTransactionManager historicalTransactions;

  protected long seedHistoricalSnapshot(long owner, long tree, long activity) {
    return new TransactionTemplate(historicalTransactions)
        .execute(
            status -> {
              var detail = historicalDetails.detail(owner, activity);
              long record =
                  jdbc.queryForObject(
                      "INSERT INTO activity_records(user_hobby_id,activity_id,record_format,record_version,elapsed_seconds,started_at) VALUES(?,?,2,1,0,clock_timestamp()) RETURNING activity_record_id",
                      Long.class,
                      tree,
                      activity);
              ObjectNode payload = (ObjectNode) mapper.valueToTree(detail);
              // Immutable schema v1 encodes growth stages as 1..6, even though the API uses 0..5.
              payload.put("stageNumber", detail.stageNumber() + 1);
              payload.remove("isSaved");
              payload.remove("steps");
              historicalSnapshots.capture(
                  record, detail, Instant.now(), mapper.writeValueAsString(payload));
              return record;
            });
  }
}
