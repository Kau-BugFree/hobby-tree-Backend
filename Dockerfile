# syntax=docker/dockerfile:1
FROM eclipse-temurin:21-jdk-jammy@sha256:802bb2b19ccbaf2d18fbcdc0415d6eab4ef6f68b1b1a7ee8943ee4693b5debfd AS build
WORKDIR /workspace
COPY gradlew settings.gradle build.gradle ./
COPY gradle ./gradle
COPY src ./src
RUN chmod +x gradlew \
    && ./gradlew --no-daemon --max-workers=2 bootJar -x test \
    && cp build/libs/*.jar /tmp/hobbytree.jar

# CI-only target; never published as the backend image and contains no credentials.
FROM build AS auth-tests
COPY deploy/main-release/install-fence.sql /workspace/deploy/main-release/install-fence.sql
RUN ./gradlew --no-daemon --max-workers=2 test
COPY --chmod=0555 scripts/ci/auth-test-entrypoint.sh /workspace/auth-test-entrypoint.sh
CMD ["sh", "/workspace/auth-test-entrypoint.sh"]

FROM eclipse-temurin:21-jre-alpine@sha256:5d7689f47d670aca766b9503a70bccc2d73b4eb9221ae8f714ae958313c4ce70 AS runtime-packages
# Official signed release packages; GnuPG was used only to install the pinned JRE.
RUN apk upgrade --no-cache && apk add --no-cache curl ca-certificates python3 \
    && apk del gnupg && ! command -v gpg

# Native backports are built/tested separately; no compilers enter the runtime.
FROM runtime-packages AS native-security
USER root
RUN apk add --no-cache build-base cmake ninja patch xz bash perl openssl-dev zlib-dev
COPY scripts/security/native /src
RUN sh /src/fetch.sh
RUN --network=none sh /src/build.sh

FROM runtime-packages AS runtime
COPY --from=native-security /artifact/files/curl /usr/bin/curl
COPY --from=native-security /artifact/files/libcurl.so.4.8.0 /usr/lib/libcurl.so.4.8.0
COPY --from=native-security /artifact/files/libexpat.so.1.14.0 /usr/lib/libexpat.so.1.14.0
COPY --from=native-security /artifact/provenance /usr/share/hobbytree/native-security
COPY --chmod=0555 scripts/ci/check-runtime-packages.sh /usr/local/lib/hobbytree/check-runtime-packages.sh
COPY --chmod=0444 scripts/ci/check-runtime-alpine.py /usr/local/lib/hobbytree/check-runtime-alpine.py
COPY --chmod=0444 scripts/ci/runtime-packages-alpine.json /usr/local/lib/hobbytree/runtime-packages-alpine.json
COPY --from=native-security /artifact/tests/aligned-new-test /tmp/aligned-new-test
RUN /tmp/aligned-new-test && rm /tmp/aligned-new-test \
    && /usr/local/lib/hobbytree/check-runtime-packages.sh \
    && addgroup -g 10001 hobbytree \
    && adduser -D -H -u 10001 -G hobbytree -s /sbin/nologin hobbytree
WORKDIR /app
COPY --from=build --chown=10001:10001 /tmp/hobbytree.jar /app/hobbytree.jar
COPY --chmod=0555 scripts/docker-entrypoint.sh /app/docker-entrypoint.sh
COPY --chmod=0444 scripts/validate-ec2-config.py /app/validate-ec2-config.py
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
    CMD curl --fail --silent --output /dev/null --max-time 4 http://127.0.0.1:8080/actuator/health || exit 1
ENTRYPOINT ["/app/docker-entrypoint.sh"]
