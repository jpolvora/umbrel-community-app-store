FROM python:3.13-alpine

RUN apk add --no-cache git \
    && adduser -D -u 1000 app \
    && mkdir -p /data \
    && chown app:app /data

WORKDIR /app
COPY server.py ghtea_cron.py ghtea_store.py ghtea_clients.py ghtea_sync.py ui.html /app/

ENV DATA_DIR=/data \
    HOST=0.0.0.0 \
    PORT=8080 \
    PYTHONUNBUFFERED=1

USER app
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD wget -qO- http://127.0.0.1:8080/healthz || exit 1

CMD ["python3", "server.py"]
