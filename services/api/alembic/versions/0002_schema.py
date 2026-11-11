"""Phase 2 schema: spec §6.1 tables, the §4.2 constraints, and the §10.3 grants.

Written as plain SQL on purpose: the constraints are the point of this file, and they
should read exactly like the spec.

Not here yet: the password / session columns on `users`. The auth library owns those
(spec §16-4), and its migration follows once that choice is made.

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TYPES = """
CREATE TYPE run_status AS ENUM
    ('queued', 'running', 'succeeded', 'partial', 'failed', 'expired');
CREATE TYPE artifact_kind AS ENUM ('dxf', '3dm', 'svg', 'png', 'pdf');
CREATE TYPE usage_kind AS ENUM
    ('run_held', 'run_charged', 'run_released', 'run_expired', 'artifact_downloaded');
"""

TABLES = """
CREATE TABLE plans (
    id              integer PRIMARY KEY,
    name            text NOT NULL UNIQUE,
    runs_per_month  integer NOT NULL CHECK (runs_per_month > 0),
    max_area_m2     integer NOT NULL CHECK (max_area_m2 > 0)
);
-- The one stub plan (spec §16-5): 10 runs a month, 1 km².
INSERT INTO plans (id, name, runs_per_month, max_area_m2) VALUES (1, 'student', 10, 1000000);

CREATE TABLE users (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email              citext NOT NULL UNIQUE,
    email_verified_at  timestamptz,
    plan_id            integer NOT NULL DEFAULT 1 REFERENCES plans,
    created_at         timestamptz NOT NULL DEFAULT now(),
    deleted_at         timestamptz
);

CREATE TABLE projects (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     uuid NOT NULL REFERENCES users,
    name        varchar(120) NOT NULL CHECK (length(btrim(name)) > 0),
    area_m2     numeric NOT NULL CHECK (area_m2 > 0),
    boundary    geometry(Polygon, 4326) NOT NULL,
    site        geometry(Polygon, 4326),
    created_at  timestamptz NOT NULL DEFAULT now(),
    deleted_at  timestamptz,
    UNIQUE (id, user_id),  -- the target of runs' owner check below
    CONSTRAINT boundary_valid CHECK (ST_IsValid(boundary)),
    CONSTRAINT boundary_vertex_cap CHECK (ST_NPoints(boundary) <= 501),
    CONSTRAINT boundary_no_holes CHECK (ST_NumInteriorRings(boundary) = 0),
    CONSTRAINT boundary_area_ceiling CHECK (ST_Area(boundary::geography) <= 9e6),
    CONSTRAINT site_valid CHECK (site IS NULL OR ST_IsValid(site)),
    CONSTRAINT site_within_boundary CHECK (site IS NULL OR ST_Within(site, boundary))
);
CREATE INDEX projects_user_id ON projects (user_id, created_at);

CREATE TABLE runs (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id       uuid NOT NULL,
    user_id          uuid NOT NULL,
    status           run_status NOT NULL DEFAULT 'queued',
    options          jsonb NOT NULL,
    options_hash     char(64) NOT NULL,
    snapshot         text NOT NULL,
    attempt          integer NOT NULL DEFAULT 0,
    max_attempts     integer NOT NULL DEFAULT 3 CHECK (max_attempts > 0),
    missing          jsonb NOT NULL DEFAULT '[]',
    error_code       text,
    retry_of         uuid REFERENCES runs,
    progress         smallint NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
    idempotency_key  text NOT NULL,
    created_at       timestamptz NOT NULL DEFAULT now(),
    started_at       timestamptz,
    heartbeat_at     timestamptz,
    finished_at      timestamptz,
    -- A run's owner is always its project's owner.
    CONSTRAINT owner_is_project_owner
        FOREIGN KEY (project_id, user_id) REFERENCES projects (id, user_id),
    CONSTRAINT one_run_per_idempotency_key UNIQUE (user_id, idempotency_key),
    CONSTRAINT missing_is_a_list CHECK (jsonb_typeof(missing) = 'array'),
    -- Expired is exempt: it keeps the missing[] of the run it was (spec §16-23).
    CONSTRAINT partial_iff_missing CHECK (
        status = 'expired' OR (status = 'partial') = (jsonb_array_length(missing) > 0)
    ),
    CONSTRAINT failed_iff_error_code CHECK ((status = 'failed') = (error_code IS NOT NULL)),
    CONSTRAINT final_has_finished_at CHECK (
        status NOT IN ('succeeded', 'partial', 'failed', 'expired') OR finished_at IS NOT NULL
    ),
    CONSTRAINT attempt_in_range CHECK (attempt BETWEEN 0 AND max_attempts)
);
CREATE INDEX runs_user_created ON runs (user_id, created_at);
-- The queue (spec §4.1): workers claim the oldest queued run.
CREATE INDEX runs_queue ON runs (created_at) WHERE status = 'queued';
-- What the reaper scans for stale heartbeats.
CREATE INDEX runs_running ON runs (heartbeat_at) WHERE status = 'running';

CREATE TABLE artifacts (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id       uuid NOT NULL REFERENCES runs,
    kind         artifact_kind NOT NULL,
    storage_key  text NOT NULL UNIQUE,
    bytes        bigint NOT NULL CHECK (bytes > 0),
    sha256       char(64) NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, kind),
    -- The key is built from ids only, so no user input can reach a storage path.
    CONSTRAINT storage_key_from_ids
        CHECK (storage_key = 'runs/' || run_id || '/' || id || '.' || kind)
);

CREATE TABLE sources (
    id            text NOT NULL,
    version       text NOT NULL,
    name          text NOT NULL,
    license       text NOT NULL,
    attribution   text NOT NULL,
    url           text NOT NULL,
    coverage      geometry(MultiPolygon, 4326),
    retrieved_at  timestamptz NOT NULL,
    PRIMARY KEY (id, version)
);

CREATE TABLE run_sources (
    run_id          uuid NOT NULL REFERENCES runs,
    source_id       text NOT NULL,
    source_version  text NOT NULL,
    PRIMARY KEY (run_id, source_id),
    -- Also what keeps a source version alive while any run references it (spec §4.3).
    FOREIGN KEY (source_id, source_version) REFERENCES sources (id, version)
);

CREATE TABLE usage_events (
    id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id  uuid REFERENCES users ON DELETE SET NULL,
    run_id   uuid REFERENCES runs ON DELETE SET NULL,
    kind     usage_kind NOT NULL,
    at       timestamptz NOT NULL DEFAULT now(),
    detail   jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX usage_events_user_at ON usage_events (user_id, at);
"""

# Spec §10.3. Anything not granted here is denied: the roles own nothing and PUBLIC has
# no rights on the schema (infra/postgres/init).
GRANTS = """
GRANT SELECT ON plans, artifacts, sources, run_sources TO app_api;
GRANT SELECT, INSERT, UPDATE ON users, projects TO app_api;
GRANT SELECT, INSERT ON runs TO app_api;
GRANT INSERT ON usage_events TO app_api;

GRANT SELECT ON runs, projects, sources TO app_worker;
-- The worker moves a run through its states and can change nothing else about it:
-- not its owner, its options, or its snapshot.
GRANT UPDATE (status, attempt, missing, error_code, progress,
              started_at, heartbeat_at, finished_at) ON runs TO app_worker;
-- Insert only: the worker picks an artifact's id before uploading, so it never reads back.
GRANT INSERT ON artifacts, run_sources TO app_worker;
GRANT INSERT ON usage_events TO app_worker;
"""

DROP = """
DROP TABLE usage_events, run_sources, sources, artifacts, runs, projects, users, plans;
DROP TYPE usage_kind, artifact_kind, run_status;
"""


def _run(block: str) -> None:
    """One statement per round trip: asyncpg prepares each one and refuses several at once.

    Splitting on ";" is safe only because no statement or comment above contains one.
    """
    for statement in block.split(";"):
        if statement.strip():
            op.execute(statement)


def upgrade() -> None:
    for block in (TYPES, TABLES, GRANTS):
        _run(block)


def downgrade() -> None:
    _run(DROP)
