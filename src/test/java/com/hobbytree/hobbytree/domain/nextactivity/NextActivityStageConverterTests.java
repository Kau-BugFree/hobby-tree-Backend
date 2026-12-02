package com.hobbytree.hobbytree.domain.nextactivity;

import static org.assertj.core.api.Assertions.*;

import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityAiException;
import com.hobbytree.hobbytree.domain.nextactivity.client.NextActivityStageConverter;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

// Mirrors deploy/next-activity/probe.py's to_ai_stage/to_backend_stage contract test, on the
// Spring side of the same +1/-1 conversion.
class NextActivityStageConverterTests {

  @ParameterizedTest
  @ValueSource(ints = {0, 1, 2, 3, 4, 5})
  void roundTripsEveryBackendStage(int backendStage) {
    int aiStage = NextActivityStageConverter.toAiStage(backendStage);
    assertThat(aiStage).isEqualTo(backendStage + 1);
    assertThat(NextActivityStageConverter.toBackendStage(aiStage)).isEqualTo(backendStage);
  }

  @ParameterizedTest
  @ValueSource(ints = {-1, 6, 100})
  void rejectsBackendStagesOutsideZeroToFive(int invalid) {
    assertThatThrownBy(() -> NextActivityStageConverter.toAiStage(invalid))
        .isInstanceOf(NextActivityAiException.class);
  }

  @ParameterizedTest
  @ValueSource(ints = {0, 7, 100})
  void rejectsAiStagesOutsideOneToSix(int invalid) {
    assertThatThrownBy(() -> NextActivityStageConverter.toBackendStage(invalid))
        .isInstanceOf(NextActivityAiException.class);
  }
}
