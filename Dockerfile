# --- etap 1: budowa frontendu (React) ---
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# --- etap 2: aplikacja (Streamlit: Kalkulator na porcie 8501; API + React: Workspace na porcie 8502) ---
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    STREAMLIT_SERVER_FILE_WATCHER_TYPE=none \
    STREAMLIT_SERVER_RUN_ON_SAVE=false \
    PIP_NO_CACHE_DIR=1 \
    LTL_DB_PATH=/data/umoyalogis.db \
    LTL_GEOCACHE_PATH=/data/geocache.json

RUN useradd --create-home --uid 1000 app && mkdir /data && chown app /data
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY --chown=app . .
COPY --from=web --chown=app /web/dist /app/web/dist
# skrypt startowy musi mieć końce linii LF: po checkoucie w Windows (autocrlf) bywa CRLF i wtedy „sh" zgłasza błąd składni
RUN sed -i 's/\r$//' scripts/start.sh
USER app
VOLUME /data
EXPOSE 8501 8502

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8501/_stcore/health', timeout=4).status == 200 and urllib.request.urlopen('http://localhost:8502/api/session', timeout=4).status == 200 else 1)"

# Oba procesy w jednym kontenerze: wspólna baza SQLite (tryb WAL) działa wtedy tak samo niezawodnie jak dotąd.
CMD ["sh", "scripts/start.sh"]
