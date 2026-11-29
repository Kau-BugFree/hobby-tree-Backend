FROM python:3.12-slim@sha256:4840d514c583a4d3d8cad3940e68dee6f0f6f3635c12fcd0a3d74c21a5b93a54
ARG SOURCE_SHA
ARG VARIANT
LABEL org.opencontainers.image.revision=$SOURCE_SHA
LABEL io.hobbytree.purpose="synthetic-rehearsal-only"
COPY app.py /app.py
RUN test "$VARIANT" = old -o "$VARIANT" = new -o "$VARIANT" = bad && printf '%s' "$VARIANT" > /variant
USER 0:0
ENV PYTHONDONTWRITEBYTECODE=1
HEALTHCHECK --interval=1s --timeout=2s --retries=2 CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8003/health',timeout=1)"]
ENTRYPOINT ["python", "/app.py"]
