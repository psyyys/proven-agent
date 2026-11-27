# syntax=docker/dockerfile:1

FROM node:22-bookworm-slim AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PROVEN_WORKSPACE=/app/workspace \
    PROVEN_DATA_DIR=/app/data \
    PROVEN_HOST=0.0.0.0 \
    PROVEN_PORT=8000

WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md LICENSE ./
COPY proven ./proven
COPY scripts ./scripts
RUN pip install . && python scripts/fetch_datasets.py --pack business

RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/workspace \
    && chown appuser:appuser /app/workspace
COPY --from=frontend /build/frontend/dist ./frontend/dist

USER appuser
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; port=os.environ.get('PORT') or os.environ.get('PROVEN_PORT', '8000'); urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=3)"
CMD ["python", "scripts/demo_server.py"]
