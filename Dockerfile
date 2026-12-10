# Build from the REPOSITORY ROOT:   docker build -t shellsort-assistant .
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Run as a normal user. The database lives on a volume OUTSIDE the code directory.
RUN useradd --system --create-home --uid 10001 app \
 && mkdir -p /var/lib/shellsort && chown app:app /var/lib/shellsort

WORKDIR /app/backend

COPY backend/requirements.txt .
RUN pip install -r requirements.txt

# Fail the build now (not at first visitor) if this Python's SQLite lacks FTS5, which the knowledge search needs.
RUN python -c "import sqlite3; sqlite3.connect(':memory:').execute('CREATE VIRTUAL TABLE t USING fts5(x)')"

COPY backend/app ./app
COPY backend/data/knowledge ./data/knowledge
COPY backend/data/pricing.yaml ./data/pricing.yaml
COPY backend/scripts ./scripts
COPY frontend/public /app/frontend/public

# Safe defaults. Secrets (LLM_API_KEY etc.) are NEVER baked in: pass them at run time (env_file / platform secrets).
ENV DATABASE_PATH=/var/lib/shellsort/app.db \
    ENABLE_DOCS=false \
    ESTIMATOR_ENABLED=false \
    LOG_LEVEL=INFO

USER app
EXPOSE 8000
VOLUME /var/lib/shellsort

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python scripts/healthcheck.py http://127.0.0.1:8000/ready

# One worker on purpose: SQLite and the in-memory rate limits assume a single process.
# --no-proxy-headers: client IPs are resolved by the app's own TRUSTED_PROXY_COUNT setting, not by uvicorn.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-proxy-headers", "--timeout-graceful-shutdown", "20"]