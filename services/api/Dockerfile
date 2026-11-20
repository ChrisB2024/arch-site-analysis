# syntax=docker/dockerfile:1
# Build context: repo root (needs the workspace pyproject.toml + uv.lock).
FROM ghcr.io/astral-sh/uv:0.10.12@sha256:72ab0aeb448090480ccabb99fb5f52b0dc3c71923bffb5e2e26517a1c27b7fec AS uv

FROM python:3.13.18-slim-trixie@sha256:09a17cad02668ae61ece136b4fd36ac3849e14f670ebedb637ea3e15580525bc AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY packages/sitekit packages/sitekit
COPY services/api services/api
# Every workspace member's pyproject must exist for uv to read the lock.
COPY services/worker/pyproject.toml services/worker/pyproject.toml
# No cache mount: Railway requires one tagged with a literal service id, and the API image
# is built by two services. The layer cache still skips this step when uv.lock is unchanged.
RUN uv sync --frozen --no-dev --no-editable --no-cache --package archimap-api

FROM python:3.13.18-slim-trixie@sha256:09a17cad02668ae61ece136b4fd36ac3849e14f670ebedb637ea3e15580525bc
# rasterio's bundled GDAL needs libexpat, which the slim image leaves out.
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --uid 10001 app
COPY --from=build /app/.venv /app/.venv
COPY services/api/alembic.ini /app/services/api/alembic.ini
COPY services/api/alembic /app/services/api/alembic
COPY --chmod=755 services/api/start.sh /app/services/api/start.sh
# Where the data snapshot lives (spec §7): the local stack mounts one here read-only;
# hosted, SNAPSHOT_KEY names a published one that start-up fetches from the bucket.
RUN install -d -o app /snapshot
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 SNAPSHOT_DIR=/snapshot
WORKDIR /app/services/api
USER app
EXPOSE 8000
# API_ROLE=migrate runs the migrations instead (start.sh).
CMD ["/app/services/api/start.sh"]
