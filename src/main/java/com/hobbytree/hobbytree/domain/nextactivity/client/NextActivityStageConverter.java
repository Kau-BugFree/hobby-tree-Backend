package com.hobbytree.hobbytree.domain.nextactivity.client;

/**
 * The AI's stage numbering (1-6) is offset by one from the app/backend's (0-5). This is the one
 * place that conversion happens, matching deploy/next-activity/README.md's agreed contract.
 */
public final class NextActivityStageConverter {
  private NextActivityStageConverter() {}

  public static int toAiStage(int backendStage) {
    if (backendStage < 0 || backendStage > 5)
      throw new NextActivityAiException(NextActivityAiException.Reason.BAD_RESPONSE);
    return backendStage + 1;
  }

  public static int toBackendStage(int aiStage) {
    if (aiStage < 1 || aiStage > 6)
      throw new NextActivityAiException(NextActivityAiException.Reason.BAD_RESPONSE);
    return aiStage - 1;
  }
}
