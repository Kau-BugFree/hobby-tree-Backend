package com.hobbytree.hobbytree.domain.nextactivity.client;

/** Signals a failed AI call to a caller that degrades gracefully instead of failing the request. */
public class NextActivityAiException extends RuntimeException {
  public enum Reason {
    DISABLED,
    UNAVAILABLE,
    TIMEOUT,
    BAD_RESPONSE
  }

  private final Reason reason;

  public NextActivityAiException(Reason reason) {
    super(reason.name());
    this.reason = reason;
  }

  public Reason reason() {
    return reason;
  }
}
