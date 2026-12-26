FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    INKYCAL_CHROMIUM_BIN=/usr/bin/chromium \
    DASHBOARDS_CONFIG_PATH=/data/config/config.json \
    DASHBOARDS_OUTPUT_DIR=/data/output \
    DASHBOARDS_MEDIA_DIR=/data/media \
    DASHBOARDS_VIDEO_DIR=/data/videos \
    DASHBOARD_FRONTEND_DIR=/app/frontend

RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium \
    ffmpeg \
    curl \
    fonts-dejavu-core \
    fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

COPY backend /app/backend
COPY frontend /app/frontend

RUN mkdir -p /data/config /data/output /data/media /data/videos

EXPOSE 8087

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
  CMD curl -fsS http://127.0.0.1:8087/api/health || exit 1

WORKDIR /app/backend
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8087"]
