package com.hobbytree.hobbytree.domain.recommendation;

import static org.assertj.core.api.Assertions.*;

import com.hobbytree.hobbytree.domain.onboarding.service.QuestionnaireContract;
import com.hobbytree.hobbytree.domain.recommendation.client.RecommendationAiValidator;
import com.hobbytree.hobbytree.domain.recommendation.code.RecommendationErrorCode;
import com.hobbytree.hobbytree.global.exception.ProjectException;
import java.io.IOException;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.core.io.ClassPathResource;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.node.ArrayNode;
import tools.jackson.databind.node.ObjectNode;

class RecommendationAiLimitTests {
  private final ObjectMapper mapper = new ObjectMapper();
  private final QuestionnaireContract contract = new QuestionnaireContract(mapper);
  private final RecommendationAiValidator validator = new RecommendationAiValidator(contract);

  @ParameterizedTest
  @CsvSource({
    "q04, missing",
    "q04, null",
    "q04, 아직 모르겠어요",
    "q04, 나와 맞는지 확인한 뒤 결정",
    "q05, missing",
    "q05, null",
    "q05, 아직 모르겠어요",
    "q06, missing",
    "q06, null",
    "q06, 아직 모르겠어요"
  })
  void acceptsConfirmationResponseForEachValidUnknownLimit(String question, String answer)
      throws IOException {
    var request = request();
    var answers = (ObjectNode) request.path("answers");
    if (answer.equals("missing")) answers.remove(question);
    else if (answer.equals("null")) answers.putNull(question);
    else answers.put(question, answer);
    var normalized = contract.validate(request);
    var response = paidResponse();

    assertThatCode(() -> validator.validate(normalized, response)).doesNotThrowAnyException();
    assertThat(normalized.path("answers").get(question)).isEqualTo(answers.get(question));
  }

  @Test
  void acceptsConfirmationWhenAllThreeLimitsAreUnanswered() throws IOException {
    var request = request();
    var answers = (ObjectNode) request.path("answers");
    answers.remove("q04");
    answers.putNull("q05");
    answers.put("q06", "아직 모르겠어요");
    var response = paidResponse();
    assertThatCode(() -> validator.validate(contract.validate(request), response))
        .doesNotThrowAnyException();
  }

  @ParameterizedTest
  @ValueSource(strings = {"missing", "null", "아직 모르겠어요"})
  void unknownTimeStillRequiresConfirmationForAnOtherwiseEligibleFreeActivity(String answer)
      throws IOException {
    var request = request();
    var answers = (ObjectNode) request.path("answers");
    if (answer.equals("missing")) answers.remove("q06");
    else if (answer.equals("null")) answers.putNull("q06");
    else answers.put("q06", answer);
    var normalized = contract.validate(request);
    var response = responseFor("reading", "reading-owned-10");

    assertThatExceptionOfType(ProjectException.class)
        .isThrownBy(() -> validator.validate(normalized, response))
        .satisfies(
            e -> assertThat(e.getErrorCode()).isEqualTo(RecommendationErrorCode.AI_BAD_RESPONSE));

    var activity = (ObjectNode) response.path("recommendations").get(0).path("activities").get(0);
    activity.put("status", "needs_confirmation");
    activity.putArray("confirmation_required").add("준비·정리를 포함한 시간을 확인해 주세요.");
    assertThatCode(() -> validator.validate(normalized, response)).doesNotThrowAnyException();
  }

  @Test
  void unknownBudgetsDoNotDisqualifyAnOtherwiseEligibleFreeActivity() throws IOException {
    var request = request();
    var answers = (ObjectNode) request.path("answers");
    answers.remove("q04");
    answers.putNull("q05");
    var response = responseFor("reading", "reading-owned-10");
    assertThatCode(() -> validator.validate(contract.validate(request), response))
        .doesNotThrowAnyException();
  }

  @Test
  void knownPresetLimitsStillAcceptThePinnedPaidActivity() throws IOException {
    var request = contract.validate(request());
    var response = paidResponse();
    assertThatCode(() -> validator.validate(request, response)).doesNotThrowAnyException();
  }

  @ParameterizedTest
  @CsvSource({"q04, 0원", "q05, 1만 원까지", "q06, 15분"})
  void rejectsPaidActivityExceedingKnownPresetOrRemainingMonthlyLimit(
      String question, String answer) throws IOException {
    var request = request();
    ((ObjectNode) request.path("answers")).put(question, answer);
    // The fixture already commits 10,000 KRW this month; q05=10,000 leaves zero.
    assertBadResponse(request, paidResponse());
  }

  @ParameterizedTest
  @CsvSource({
    "q04, 직접 금액 입력, q04_amount_krw, 5000, 4999",
    "q05, 직접 금액 입력, q05_amount_krw, 15000, 14999",
    "q06, 직접 시간 입력, q06_minutes, 30, 29"
  })
  void customLimitsAcceptTheirBoundaryAndRejectAnExceedingActivity(
      String question, String option, String field, int sufficient, int insufficient)
      throws IOException {
    var request = request();
    ((ObjectNode) request.path("answers")).put(question, option);
    var custom = (ObjectNode) request.path("custom_values");
    custom.put(field, sufficient);
    var response = paidResponse();
    assertThatCode(() -> validator.validate(contract.validate(request), response))
        .doesNotThrowAnyException();

    custom.put(field, insufficient);
    assertBadResponse(request, response);
  }

  private void assertBadResponse(ObjectNode request, ObjectNode response) {
    var normalized = contract.validate(request);
    assertThatExceptionOfType(ProjectException.class)
        .isThrownBy(() -> validator.validate(normalized, response))
        .satisfies(
            e -> assertThat(e.getErrorCode()).isEqualTo(RecommendationErrorCode.AI_BAD_RESPONSE));
  }

  private ObjectNode request() throws IOException {
    var request = fixture("request");
    request.remove("top_k");
    return request;
  }

  private ObjectNode paidResponse() throws IOException {
    return responseFor("cooking", "cooking-buy-dressing");
  }

  /** Selects one pinned activity so each regression reaches the intended budget/time constraint. */
  private ObjectNode responseFor(String hobby, String activityId) throws IOException {
    var result = fixture("response");
    for (var rec : result.path("recommendations")) {
      if (!rec.path("hobby_id").asText().equals(hobby)) continue;
      for (var activity : rec.path("activities")) {
        if (!activity.path("activity_id").asText().equals(activityId)) continue;
        var selected = (ObjectNode) rec.deepCopy();
        selected.put("rank", 1);
        selected.putArray("activities").add(activity.deepCopy());
        ((ArrayNode) result.path("recommendations")).removeAll().add(selected);
        return result;
      }
    }
    throw new AssertionError("Missing pinned activity: " + activityId);
  }

  private ObjectNode fixture(String name) throws IOException {
    try (var input =
        new ClassPathResource("recommendation-ai/" + name + ".json").getInputStream()) {
      return (ObjectNode) mapper.readTree(input);
    }
  }
}
