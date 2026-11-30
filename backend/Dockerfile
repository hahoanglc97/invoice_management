FROM python:3.12-slim-bookworm AS dependencies
WORKDIR /app
COPY backend/requirements.lock ./
RUN python -m venv /app/.venv \
    && /app/.venv/bin/python -m pip install --no-cache-dir --only-binary=:all: -r requirements.lock \
    && /app/.venv/bin/python -m pip check

FROM python:3.12-slim-bookworm
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-vie tesseract-ocr-eng fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd --gid 10001 invoice && useradd --uid 10001 --gid 10001 --no-create-home invoice \
    && install -d -o invoice -g invoice -m 0700 /data /data/originals /data/temporary /data/derivatives
COPY --from=dependencies /app/.venv /app/.venv
COPY backend/app app
COPY backend/alembic.ini ./
COPY backend/migrations migrations
USER 10001:10001
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--limit-concurrency", "32", "--no-proxy-headers", "--no-access-log", "--no-server-header"]
