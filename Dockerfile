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

FROM eclipse-temurin:21-jre-jammy@sha256:3338ccbb726990839ce18c0e77caab082a34175fd11cc78bb860a4187f10bf38 AS runtime
COPY --chmod=0555 scripts/ci/check-runtime-packages.sh /usr/local/lib/hobbytree/check-runtime-packages.sh
# Security floors and vendor references: docs/security/runtime-review-20261213.md.
# Keep the pinned JRE; refresh affected OS packages and fail closed below fixed versions.
# Disable retries while bootstrapping the APT fix (CVE-2026-109518).
# The pinned image already has CA roots. Use Ubuntu's Azure mirror over authenticated HTTPS.
RUN test -s /etc/ssl/certs/ca-certificates.crt \
    && sed -i \
        -e 's|http://archive\.ubuntu\.com/ubuntu|https://azure.archive.ubuntu.com/ubuntu|g' \
        -e 's|http://security\.ubuntu\.com/ubuntu|https://azure.archive.ubuntu.com/ubuntu|g' \
        -e 's|http://ports\.ubuntu\.com/ubuntu-ports|https://ports.ubuntu.com/ubuntu-ports|g' \
        /etc/apt/sources.list \
    && apt-get -o Acquire::Retries=0 --error-on=any update \
    && apt-get -o Acquire::Retries=0 install -y --no-install-recommends --only-upgrade apt libapt-pkg6.0 libpcre2-8-0 perl-base \
    && apt-get -o Acquire::Retries=0 install -y --no-install-recommends curl ca-certificates python3 \
    && apt-get -o Acquire::Retries=0 install -y --no-install-recommends --only-upgrade \
        libc6 libc-bin locales libssl3 openssl \
        libkrb5-3 libkrb5support0 libgssapi-krb5-2 libk5crypto3 libexpat1 \
        libsasl2-2 libsasl2-modules-db libssh-4 libnghttp2-14 libsqlite3-0 sqlite3 \
        gcc-12-base libgcc-s1 libstdc++6 \
        python3.10 python3.10-minimal libpython3.10-minimal libpython3.10-stdlib \
        login passwd libtinfo6 libncurses6 libncursesw6 ncurses-base ncurses-bin tar \
    && /usr/local/lib/hobbytree/check-runtime-packages.sh \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 hobbytree \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin hobbytree
WORKDIR /app
COPY --from=build --chown=10001:10001 /tmp/hobbytree.jar /app/hobbytree.jar
COPY --chmod=0555 scripts/docker-entrypoint.sh /app/docker-entrypoint.sh
COPY --chmod=0444 scripts/validate-ec2-config.py /app/validate-ec2-config.py
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
    CMD curl --fail --silent --output /dev/null --max-time 4 http://127.0.0.1:8080/actuator/health || exit 1
ENTRYPOINT ["/app/docker-entrypoint.sh"]
