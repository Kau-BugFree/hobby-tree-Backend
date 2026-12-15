package com.hobbytree.hobbytree.domain.nextactivity.config;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

@ConfigurationProperties("next-activity.feedback-analysis")
public record NextActivityFeedbackAnalysisProperties(
    @DefaultValue("50") int batchSize, @DefaultValue("1000") long pollDelayMs) {
  public NextActivityFeedbackAnalysisProperties {
    if (batchSize < 1 || batchSize > 100 || pollDelayMs < 1000 || pollDelayMs > 60000) {
      throw new IllegalArgumentException(
          "Feedback analysis requires batch-size 1..100 and poll-delay-ms 1000..60000");
    }
  }
}
