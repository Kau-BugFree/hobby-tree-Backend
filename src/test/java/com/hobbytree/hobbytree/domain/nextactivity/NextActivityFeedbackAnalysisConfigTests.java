package com.hobbytree.hobbytree.domain.nextactivity;

import static org.assertj.core.api.Assertions.*;

import com.hobbytree.hobbytree.domain.nextactivity.config.NextActivityFeedbackAnalysisConfig;
import com.hobbytree.hobbytree.domain.nextactivity.config.NextActivityFeedbackAnalysisProperties;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.springframework.boot.autoconfigure.AutoConfigurations;
import org.springframework.boot.autoconfigure.task.TaskSchedulingAutoConfiguration;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.springframework.scheduling.concurrent.ThreadPoolTaskScheduler;

class NextActivityFeedbackAnalysisConfigTests {
  private final ApplicationContextRunner runner =
      new ApplicationContextRunner()
          .withUserConfiguration(NextActivityFeedbackAnalysisConfig.class)
          .withConfiguration(AutoConfigurations.of(TaskSchedulingAutoConfiguration.class));

  @Test
  void defaultsBindAndUseADedicatedSingleWorker() {
    runner.run(
        context -> {
          assertThat(context).hasNotFailed();
          var properties = context.getBean(NextActivityFeedbackAnalysisProperties.class);
          assertThat(properties.batchSize()).isEqualTo(50);
          assertThat(properties.pollDelayMs()).isEqualTo(1000);
          var scheduler =
              context.getBean("nextActivityFeedbackTaskScheduler", ThreadPoolTaskScheduler.class);
          assertThat(scheduler.getScheduledThreadPoolExecutor().getCorePoolSize()).isEqualTo(1);
          assertThat(scheduler.getThreadNamePrefix()).isEqualTo("next-feedback-");
        });
  }

  @Test
  void blockedFeedbackDoesNotBlockTheDefaultSchedulerAndItsSettingsArePreserved() {
    runner
        .withPropertyValues("spring.task.scheduling.pool.size=2")
        .run(
            context -> {
              var feedback =
                  context.getBean(
                      "nextActivityFeedbackTaskScheduler", ThreadPoolTaskScheduler.class);
              var normal = context.getBean("taskScheduler", ThreadPoolTaskScheduler.class);
              assertThat(normal).isNotSameAs(feedback);
              assertThat(normal.getScheduledThreadPoolExecutor().getCorePoolSize()).isEqualTo(2);
              var entered = new CountDownLatch(1);
              var release = new CountDownLatch(1);
              var normalRan = new CountDownLatch(1);
              feedback.execute(
                  () -> {
                    entered.countDown();
                    try {
                      release.await(10, TimeUnit.SECONDS);
                    } catch (InterruptedException interrupted) {
                      Thread.currentThread().interrupt();
                    }
                  });
              try {
                assertThat(entered.await(2, TimeUnit.SECONDS)).isTrue();
                normal.execute(normalRan::countDown);
                assertThat(normalRan.await(2, TimeUnit.SECONDS)).isTrue();
              } finally {
                release.countDown();
              }
            });
  }

  @Test
  void theFormerPollingIntervalCanBeSelectedWithoutChangingTheSchema() {
    runner
        .withPropertyValues(
            "next-activity.feedback-analysis.batch-size=50",
            "next-activity.feedback-analysis.poll-delay-ms=60000")
        .run(
            context -> {
              assertThat(context).hasNotFailed();
              assertThat(
                      context.getBean(NextActivityFeedbackAnalysisProperties.class).pollDelayMs())
                  .isEqualTo(60000);
            });
  }

  @ParameterizedTest
  @CsvSource({"0,1000", "101,1000", "50,999", "50,60001"})
  void unsafeBatchOrPollingSettingsFailStartup(int batch, long delay) {
    runner
        .withPropertyValues(
            "next-activity.feedback-analysis.batch-size=" + batch,
            "next-activity.feedback-analysis.poll-delay-ms=" + delay)
        .run(context -> assertThat(context).hasFailed());
  }
}
