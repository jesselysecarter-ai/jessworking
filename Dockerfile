FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN useradd -m appuser

COPY app/ ./app/
COPY templates/ ./templates/
COPY static/ ./static/
COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh

RUN chown -R appuser /app

ENV DB_PATH=/data/app.db
ENV SCREENSHOT_DIR=/data/screenshots

EXPOSE 8000

# Stays root here: /data is a Railway volume mounted at container start,
# owned by root regardless of build-time chown. The entrypoint fixes
# /data's ownership at runtime, then drops to appuser before exec'ing
# uvicorn, so the app process itself still runs unprivileged.
ENTRYPOINT ["/docker-entrypoint.sh"]
