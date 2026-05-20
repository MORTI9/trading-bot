FROM python:3.12-slim

WORKDIR /app

# Persistent storage mount point (only /data survives reboots on Yandex VMs).
RUN mkdir -p /data && chmod 777 /data

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app/src \
    TRADING_BOT_DATA_DIR=/data

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/

# Non-root user; /data must remain writable when volume is mounted.
RUN useradd --create-home --uid 1000 appuser \
    && chown -R appuser:appuser /app /data
USER appuser

CMD ["python", "src/main.py"]
