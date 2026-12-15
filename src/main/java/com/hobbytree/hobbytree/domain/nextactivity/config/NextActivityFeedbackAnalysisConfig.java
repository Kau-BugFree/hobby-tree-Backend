package com.hobbytree.hobbytree.domain.nextactivity.config;

import org.springframework.boot.autoconfigure.condition.ConditionalOnMissingBean;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.task.ThreadPoolTaskSchedulerBuilder;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.concurrent.ThreadPoolTaskScheduler;

@Configuration(proxyBeanMethods = false)
@EnableConfigurationProperties(NextActivityFeedbackAnalysisProperties.class)
public class NextActivityFeedbackAnalysisConfig {
  // Adding a TaskScheduler makes Boot back off. Retain the normal named scheduler and its
  // configured builder so unqualified housekeeping jobs cannot fall onto the feedback worker.
  @Bean("taskScheduler")
  @ConditionalOnMissingBean(name = "taskScheduler")
  public ThreadPoolTaskScheduler applicationTaskScheduler(ThreadPoolTaskSchedulerBuilder builder) {
    return builder.build();
  }

  @Bean("nextActivityFeedbackTaskScheduler")
  public ThreadPoolTaskScheduler nextActivityFeedbackTaskScheduler() {
    var scheduler = new ThreadPoolTaskScheduler();
    scheduler.setPoolSize(1);
    scheduler.setThreadNamePrefix("next-feedback-");
    scheduler.setRemoveOnCancelPolicy(true);
    // Interrupt the active HTTP call on shutdown, without starting the remaining batch.
    // A terminated executor leaves its DB lease recoverable through the existing fencing rules.
    scheduler.setAwaitTerminationSeconds(130);
    return scheduler;
  }
}
