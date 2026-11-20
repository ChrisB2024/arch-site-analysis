# syntax=docker/dockerfile:1
# Postgres + PostGIS for hosts that can't mount files (Railway). Same image as the local
# stack, with the role setup baked in: it runs once, on the first start of an empty volume.
# Build context: repo root.
FROM imresamu/postgis:18-3.6.1-alpine3.23@sha256:6ec19e5672b393ee555af707cb59fd0f7fc3a9742b6066b1ba39b1597d239498
COPY --chmod=755 infra/postgres/init/ /docker-entrypoint-initdb.d/
