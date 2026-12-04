# syntax=docker/dockerfile:1

FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && /usr/local/bin/python -m pip install --no-cache-dir --upgrade pip "setuptools>=78.1.1" wheel \
    && python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY backend/pyproject.toml /build/backend/pyproject.toml
COPY backend/app /build/backend/app
COPY backend/alembic.ini /build/backend/alembic.ini
COPY backend/alembic /build/backend/alembic

RUN pip install --upgrade pip "setuptools>=78.1.1" wheel \
    && pip install /build/backend


FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONPATH="/app/backend" \
    DATA_DIR="/app/data" \
    DB_PATH="/data/db/tripmate.db"

RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && /usr/local/bin/python -m pip install --no-cache-dir --upgrade "pip>=25.0" "setuptools>=78.1.1" "wheel>=0.45.1" \
    && groupadd --system tripmate \
    && useradd --system --gid tripmate --create-home --home-dir /home/tripmate tripmate \
    && mkdir -p /app/backend /app/data /app/storage /data/db /data/backups

COPY --from=builder /opt/venv /opt/venv
RUN /opt/venv/bin/python -m pip install --no-cache-dir --upgrade "pip>=25.0" "setuptools>=78.1.1" "wheel>=0.45.1" \
    && /opt/venv/bin/python -m pip uninstall -y pip \
    && /usr/local/bin/python -m pip uninstall -y pip \
    && rm -rf /usr/local/lib/python3.12/ensurepip
COPY backend/pyproject.toml /app/backend/pyproject.toml
COPY backend/alembic.ini /app/backend/alembic.ini
COPY backend/alembic /app/backend/alembic
COPY backend/app /app/backend/app
COPY scripts/backup_sqlite.py /app/scripts/backup_sqlite.py
COPY --chmod=0555 data /app/data

RUN chown -R tripmate:tripmate /app/storage /data \
    && chmod -R a+rX /app/backend /app/scripts /app/data

WORKDIR /app/backend
USER tripmate

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.environ.get('PORT', '8000')}/api/v1/health\", timeout=3)"]

# Run Alembic migrations automatically, then start single-worker Uvicorn for SQLite safety.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
