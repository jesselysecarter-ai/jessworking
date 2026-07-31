FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN useradd -m appuser

COPY app/ ./app/
COPY templates/ ./templates/
COPY static/ ./static/

RUN chown -R appuser /app

ENV DB_PATH=/data/app.db
ENV SCREENSHOT_DIR=/data/screenshots

EXPOSE 8000

USER appuser

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
