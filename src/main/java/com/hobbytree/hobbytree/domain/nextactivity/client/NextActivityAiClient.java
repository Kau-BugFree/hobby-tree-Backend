package com.hobbytree.hobbytree.domain.nextactivity.client;

import com.hobbytree.hobbytree.domain.nextactivity.config.NextActivityAiProperties;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.ByteBuffer;
import java.util.List;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.Flow;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import org.springframework.stereotype.Component;
import tools.jackson.databind.ObjectMapper;

@Component
public class NextActivityAiClient {
  private final NextActivityAiProperties properties;
  private final ObjectMapper mapper;
  private final HttpClient client;

  public NextActivityAiClient(NextActivityAiProperties properties, ObjectMapper mapper) {
    this.properties = properties;
    this.mapper = mapper;
    this.client =
        HttpClient.newBuilder()
            .connectTimeout(properties.connectTimeout())
            .followRedirects(HttpClient.Redirect.NEVER)
            .build();
  }

  public NextActivityAnalyzeResponse analyze(NextActivityAnalyzeRequest body) {
    return call("/internal/v2/activity-feedback/analyze", body, NextActivityAnalyzeResponse.class);
  }

  public NextActivityProfileResponse profile(NextActivityProfileRequest body) {
    return call("/internal/v3/activity-feedback/profile", body, NextActivityProfileResponse.class);
  }

  public NextActivityRankResponse rank(NextActivityRankRequest body) {
    return call("/internal/v2/next-activities/rank", body, NextActivityRankResponse.class);
  }

  private <T> T call(String path, Object body, Class<T> responseType) {
    if (!properties.enabled())
      throw new NextActivityAiException(NextActivityAiException.Reason.DISABLED);
    var request =
        HttpRequest.newBuilder(properties.baseUrl().resolve(path))
            .timeout(properties.requestTimeout())
            .header("Content-Type", "application/json")
            .header("Authorization", "Bearer " + properties.serviceToken())
            .POST(HttpRequest.BodyPublishers.ofString(mapper.writeValueAsString(body)))
            .build();
    var pending = client.sendAsync(request, ignored -> new LimitedBodySubscriber());
    try {
      // Includes body consumption, unlike a header-only timeout. No automatic retry here: the
      // scheduler owns retrying analyze(), and the read path degrades to SELF_GUIDED instead.
      var response = pending.get(properties.requestTimeout().toMillis(), TimeUnit.MILLISECONDS);
      if (response.statusCode() == 429 || response.statusCode() == 503)
        throw new NextActivityAiException(NextActivityAiException.Reason.UNAVAILABLE);
      if (response.statusCode() != 200)
        throw new NextActivityAiException(NextActivityAiException.Reason.BAD_RESPONSE);
      try {
        var result = mapper.readValue(response.body(), responseType);
        if (result == null)
          throw new NextActivityAiException(NextActivityAiException.Reason.BAD_RESPONSE);
        return result;
      } catch (RuntimeException invalid) {
        if (invalid instanceof NextActivityAiException failure) throw failure;
        throw new NextActivityAiException(NextActivityAiException.Reason.BAD_RESPONSE);
      }
    } catch (TimeoutException e) {
      pending.cancel(true);
      throw new NextActivityAiException(NextActivityAiException.Reason.TIMEOUT);
    } catch (InterruptedException e) {
      pending.cancel(true);
      Thread.currentThread().interrupt();
      throw new NextActivityAiException(NextActivityAiException.Reason.UNAVAILABLE);
    } catch (ExecutionException e) {
      if (e.getCause() instanceof java.net.http.HttpConnectTimeoutException)
        throw new NextActivityAiException(NextActivityAiException.Reason.UNAVAILABLE);
      if (e.getCause() instanceof java.net.http.HttpTimeoutException)
        throw new NextActivityAiException(NextActivityAiException.Reason.TIMEOUT);
      if (e.getCause() instanceof NextActivityAiException failure) throw failure;
      throw new NextActivityAiException(NextActivityAiException.Reason.UNAVAILABLE);
    }
  }

  // Bound the body while receiving it, including malformed/error responses. Never log it or
  // the upstream exception: either can contain private feedback content or auth headers.
  private static final class LimitedBodySubscriber implements HttpResponse.BodySubscriber<byte[]> {
    private final HttpResponse.BodySubscriber<byte[]> delegate =
        HttpResponse.BodySubscribers.ofByteArray();
    private Flow.Subscription subscription;
    private long remaining = 262144;

    @Override
    public CompletionStage<byte[]> getBody() {
      return delegate.getBody();
    }

    @Override
    public void onSubscribe(Flow.Subscription subscription) {
      this.subscription = subscription;
      delegate.onSubscribe(subscription);
    }

    @Override
    public void onNext(List<ByteBuffer> buffers) {
      for (var buffer : buffers) remaining -= buffer.remaining();
      if (remaining < 0) {
        subscription.cancel();
        delegate.onError(new NextActivityAiException(NextActivityAiException.Reason.BAD_RESPONSE));
      } else delegate.onNext(buffers);
    }

    @Override
    public void onError(Throwable failure) {
      delegate.onError(failure);
    }

    @Override
    public void onComplete() {
      delegate.onComplete();
    }
  }
}
