FROM python:3.12-alpine@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89
ARG AI_REVISION
LABEL org.opencontainers.image.source="https://github.com/Kau-BugFree/hobby-tree-AI" \
      org.opencontainers.image.revision=$AI_REVISION
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /service
RUN apk add --no-cache --upgrade 'krb5-libs>=1.22.3-r0' 'libcrypto3>=3.5.9-r2' 'libssl3>=3.5.9-r2' 'zlib>=1.4-r0'
COPY requirements.txt constraints.txt ./
RUN python -m pip install --no-cache-dir --only-binary=:all: --upgrade pip==26.3 \
    && python -m pip install --no-cache-dir --only-binary=:all: -c constraints.txt -r requirements.txt \
    && python -m pip check \
    && python -m pip uninstall --yes pip \
    && rm -f /usr/local/lib/python3.12/ensurepip/_bundled/pip-*.whl
COPY next_activity/ next_activity/
COPY server.py .
USER 10001:10001
EXPOSE 8010
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s CMD ["python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8010/healthz',timeout=3).close()"]
ENTRYPOINT ["python", "-m", "uvicorn", "server:create_app", "--factory", "--host", "0.0.0.0", "--port", "8010", "--no-access-log"]
