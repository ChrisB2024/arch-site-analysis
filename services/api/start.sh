#!/bin/sh
# What the API image runs. One image, two jobs, picked by API_ROLE:
#   serve   (default) the HTTP API, on $PORT or 8000
#   migrate apply the Alembic migrations and exit: hosted, its own one-shot service,
#           so no running service holds the migrator's credentials (spec §10.3)
set -eu
case "${API_ROLE:-serve}" in
  serve) exec uvicorn --factory api.main:app --host 0.0.0.0 --port "${PORT:-8000}" ;;
  migrate) exec alembic upgrade head ;;
  *) echo "unknown API_ROLE: ${API_ROLE}" >&2; exit 2 ;;
esac
