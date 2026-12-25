FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DASHBOARD_CONFIG_PATH=/data/config/config.json \
    DASHBOARD_OUTPUT_DIR=/data/output \
    DASHBOARD_MEDIA_DIR=/data/media

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    curl \
    fonts-dejavu-core \
    fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt \
    && playwright install chromium \
    && playwright install-deps chromium

COPY backend /app/backend
COPY frontend /app/frontend

RUN mkdir -p /data/config /data/output /data/media

EXPOSE 8087

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
  CMD curl -fsS http://127.0.0.1:8087/api/health || exit 1

WORKDIR /app/backend
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8087"]
