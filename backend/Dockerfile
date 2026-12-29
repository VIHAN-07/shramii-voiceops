# Build from repository root so both backend/ and data/ are in context:
#   docker build -f backend/Dockerfile -t shramii-voiceops-backend .
# Fast build without PyTorch/sentence-transformers (uses hash_fallback embeddings):
#   docker build -f backend/Dockerfile --build-arg INSTALL_SENTENCE_TRANSFORMERS=false -t shramii-voiceops-backend .

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/backend \
    TZ=Asia/Kolkata

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        gcc \
        libpq-dev \
        curl \
        tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/backend

COPY backend/requirements.txt /app/backend/requirements.txt

# Pre-install CPU-only PyTorch before requirements.txt so sentence-transformers
# does not download multi-GB CUDA wheels.
ARG INSTALL_SENTENCE_TRANSFORMERS=true
RUN pip install --upgrade pip \
    && if [ "$INSTALL_SENTENCE_TRANSFORMERS" = "true" ]; then \
        pip install "torch>=2.2,<3" --index-url https://download.pytorch.org/whl/cpu \
        && pip install -r /app/backend/requirements.txt; \
    else \
        grep -vi '^sentence-transformers' /app/backend/requirements.txt > /tmp/requirements-lite.txt \
        && pip install -r /tmp/requirements-lite.txt \
        && rm -f /tmp/requirements-lite.txt; \
    fi

# Copy application code and shared data directory (data/faq + fine_tuning_samples.jsonl)
COPY backend/ /app/backend/
COPY data/ /app/data/

# Ensure runtime directories exist and run as non-root user
RUN useradd --create-home --shell /bin/bash appuser \
    && mkdir -p /app/chroma_data \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
    CMD curl -fsS http://127.0.0.1:8000/api/v1/health || exit 1

# Run Alembic migrations (when configured), seed fictional demo data safely, and start API.
CMD ["sh", "-c", "if [ -f migrations/alembic.ini ]; then alembic -c migrations/alembic.ini upgrade head; elif [ -f alembic.ini ]; then alembic upgrade head; fi && if [ -f app/database/seed.py ]; then python -m app.database.seed; fi && exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
