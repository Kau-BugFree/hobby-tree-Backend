# Input is the production index. Build tooling verifies its amd64 manifest.
FROM 494915081306.dkr.ecr.ap-northeast-2.amazonaws.com/hobbytree/ai-next-activity@sha256:ae18ec381f5f97392fd733ce04c4ad8c17588f74b8c8850c440a3315a0182292
USER 0:0
RUN apk upgrade --no-cache \
    && apk add --no-cache 'busybox>=1.37.0-r32' 'krb5-libs>=1.22.4-r0' 'sqlite-libs>=3.54.1-r0' \
    && python -c "import sqlite3; assert sqlite3.sqlite_version_info >= (3,54,1)"
USER 10001:10001
