FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TOKENIZERS_PARALLELISM=false \
    HF_HUB_DISABLE_TELEMETRY=1 \
    HOST=0.0.0.0 \
    PORT=8000 \
    KB_DIR=/app/kb \
    CHROMA_DIR=/app/data/chroma \
    EMBEDDING_CACHE_DIR=/app/data/models \
    DATABASE_PATH=/app/data/shopease.db \
    BUG_FLAGS=""

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 shopease \
    && useradd --uid 10001 --gid shopease --create-home shopease \
    && mkdir -p /app/data \
    && chown shopease:shopease /app/data

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir torch==2.7.0 --index-url https://download.pytorch.org/whl/cpu \
    && python -m pip install --no-cache-dir -r requirements.txt \
    && python -m pip check

COPY --chown=shopease:shopease app/ ./app/
COPY --chown=shopease:shopease static/ ./static/
COPY --chown=shopease:shopease kb/ ./kb/
COPY --chown=shopease:shopease utils/ ./utils/

USER shopease
EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s --start-period=300s --retries=3 \
    CMD ["python", "-m", "utils.healthcheck"]
CMD ["python", "-m", "utils.container_start"]
