FROM python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::Retries=3 update \
    && apt-get -o Acquire::Retries=3 install -y --no-install-recommends libzstd1=1.5.7+dfsg-1+deb13u1 \
    && rm -rf /var/lib/apt/lists/*
ARG SOURCE_SHA
ARG VARIANT
LABEL org.opencontainers.image.revision=$SOURCE_SHA
LABEL io.hobbytree.purpose="synthetic-rehearsal-only"
COPY app.py /app.py
COPY check_packages.py /check_packages.py
RUN python /check_packages.py
RUN test "$VARIANT" = old -o "$VARIANT" = new -o "$VARIANT" = bad && printf '%s' "$VARIANT" > /variant
USER 0:0
ENV PYTHONDONTWRITEBYTECODE=1
HEALTHCHECK --interval=1s --timeout=2s --retries=2 CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8003/health',timeout=1)"]
ENTRYPOINT ["python", "/app.py"]
