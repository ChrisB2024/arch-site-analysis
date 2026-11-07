#!/bin/sh
# Runs once, as superuser, on the first start of an empty data volume.
# Creates the least-privilege roles from spec §10.3 and the extensions that need superuser.
# Table-level GRANTs come with each Alembic migration.
set -eu

: "${MIGRATOR_DB_PASSWORD:?}" "${APP_API_DB_PASSWORD:?}" "${APP_WORKER_DB_PASSWORD:?}"

# Passwords travel as psql variables (:'name'), never spliced into SQL text.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v migrator_pw="$MIGRATOR_DB_PASSWORD" \
  -v api_pw="$APP_API_DB_PASSWORD" \
  -v worker_pw="$APP_WORKER_DB_PASSWORD" <<'SQL'
CREATE ROLE migrator   LOGIN PASSWORD :'migrator_pw';
CREATE ROLE app_api    LOGIN PASSWORD :'api_pw';
CREATE ROLE app_worker LOGIN PASSWORD :'worker_pw';
CREATE DATABASE archimap OWNER migrator;
REVOKE ALL ON DATABASE archimap FROM PUBLIC;
GRANT CONNECT ON DATABASE archimap TO app_api, app_worker;
SQL

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname archimap <<'SQL'
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS citext;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO app_api, app_worker;
SQL
