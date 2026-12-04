# syntax=docker/dockerfile:1
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt requirements-dev.txt ./
# Dev extras (pytest, httpx) are small and let `docker compose exec api pytest` verify a clean machine
RUN --mount=type=cache,target=/root/.cache/pip pip install -r requirements-dev.txt

# Non-root user; /var/lib/nrw holds the SQLite DB and trained models (named volume)
RUN useradd --create-home --uid 1000 nrw && mkdir -p /var/lib/nrw/models && chown -R nrw:nrw /var/lib/nrw

COPY app ./app
COPY tests ./tests
COPY pytest.ini .

USER nrw
EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/healthz', timeout=2).status == 200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
