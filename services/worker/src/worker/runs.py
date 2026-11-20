"""Claim, heartbeat, commit (spec §4.1, §4.2, M9). Chris implements these (spec §15).

The `runs` table is the queue. A worker owns a run from the moment it claims it until it
commits a result, and it proves ownership with the **attempt number** the claim gave it:

- `claim` bumps `attempt`. If the worker then stalls and the reaper hands the run to
  someone else, that claim bumps it again.
- Every later write says `WHERE id = :id AND status = 'running' AND attempt = :mine`.
  A stalled worker that wakes up matches no row, so it changes nothing.

Every status comes from `sitekit.runstate.transition`: never write one by hand.

Each function takes an open asyncpg connection, logged in as `app_worker`. That role can
read `runs` and `projects`, update a run's state columns, and insert into `artifacts`,
`run_sources` and `usage_events`. It cannot do anything else (spec §10.3).

`tests/test_runs.py` is the contract.
"""

import json
import uuid
from dataclasses import dataclass

import asyncpg

from sitekit.runstate import Event, RunState, Status, transition


@dataclass(frozen=True)
class Claimed:
    """Everything the pipeline needs, read in the same transaction as the claim."""

    run_id: uuid.UUID
    attempt: int  # the ownership token: pass it back to every function below
    options: dict
    snapshot: str  # the snapshot label the run was submitted against
    boundary: dict  # GeoJSON Polygon
    site: dict | None  # GeoJSON Polygon


@dataclass(frozen=True)
class Stored:
    """A file already uploaded to storage. The worker picks `id` before uploading, so the
    storage key (`runs/{run_id}/{id}.{kind}`) is known without reading anything back."""

    id: uuid.UUID
    layer: str  # 'site_base', or the diagram it is a sheet of, e.g. 'solid_void'
    kind: str  # 'dxf', '3dm', 'svg', ...
    bytes: int
    sha256: str


def _json(value):
    """asyncpg hands back json/jsonb and ST_AsGeoJSON as text unless a codec is set."""
    return json.loads(value) if isinstance(value, str) else value


async def claim(conn: asyncpg.Connection) -> Claimed | None:
    """Take the oldest queued run, or return None when the queue is empty.

    One transaction (`async with conn.transaction():`):

    TODO(Chris):
    1. Pick and lock one row:
       `SELECT ... FROM runs WHERE status = 'queued' ORDER BY created_at, id
        LIMIT 1 FOR UPDATE SKIP LOCKED`. No row → return None.
    2. Build a `RunState` from the row and ask `transition(state, Event.CLAIM)` what it
       becomes.
    3. `UPDATE runs SET status, attempt, started_at = now(), heartbeat_at = now()
        WHERE id = :id AND status = 'queued'`, using the values from step 2.
    4. Read the project's boundary and site as GeoJSON
       (`ST_AsGeoJSON(boundary, 7)`), and return `Claimed`.

    Questions to answer before coding:
    - Two workers run step 1 at the same instant with one queued run. What does each one
      get, and what would the second one do without `SKIP LOCKED`?
    - Why read the boundary inside the same transaction as the claim?
    """
    async with conn.transaction():
        row = await conn.fetchrow(
            "SELECT id, project_id, attempt, max_attempts, options, snapshot "
            "FROM runs WHERE status = 'queued' "
            "ORDER BY created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED"
        )
        if row is None:
            return None

        state = RunState(Status.QUEUED, attempt=row["attempt"], max_attempts=row["max_attempts"])
        new = transition(state, Event.CLAIM)

        await conn.execute(
            "UPDATE runs SET status = $2, attempt = $3, "
            "started_at = now(), heartbeat_at = now() "
            "WHERE id = $1 AND status = 'queued'",
            row["id"],
            new.status.value,
            new.attempt,
        )

        project = await conn.fetchrow(
            "SELECT ST_AsGeoJSON(boundary, 7) AS boundary, "
            "ST_AsGeoJSON(site, 7) AS site FROM projects WHERE id = $1",
            row["project_id"],
        )
        return Claimed(
            run_id=row["id"],
            attempt=new.attempt,
            options=_json(row["options"]),
            snapshot=row["snapshot"],
            boundary=_json(project["boundary"]),
            site=_json(project["site"]) if project["site"] is not None else None,
        )


async def heartbeat(
    conn: asyncpg.Connection, run_id: uuid.UUID, attempt: int, progress: int
) -> bool:
    """Say "still working" and report progress (0 to 100). Returns whether the run is still
    ours: False means the reaper gave it away, and the caller must stop and commit nothing.

    TODO(Chris): one UPDATE of `heartbeat_at` and `progress`, guarded by
    `status = 'running' AND attempt = :mine`. The answer is whether it matched a row
    (asyncpg returns the string "UPDATE 1" or "UPDATE 0").

    Question: the reaper calls a run lost after 30 s without a heartbeat (spec §4.1).
    This worker beats every 10 s. Why not every 29 s?
    """
    result = await conn.execute(
        "UPDATE runs SET heartbeat_at = now(), progress = $3 "
        "WHERE id = $1 AND status = 'running' AND attempt = $2",
        run_id,
        attempt,
        progress,
    )
    return result == "UPDATE 1"


async def complete(
    conn: asyncpg.Connection,
    run_id: uuid.UUID,
    attempt: int,
    *,
    artifacts: list[Stored],
    sources: list[tuple[str, str]],  # (source id, version) used by this run
    missing: tuple[str, ...] = (),  # optional layers the snapshot couldn't provide
) -> bool:
    """Record a finished run: its files, its sources and its final status, all or nothing
    (spec T4). Returns False, having written nothing, if the run is no longer ours.

    One transaction:

    TODO(Chris):
    1. `transition(RunState(RUNNING, attempt), Event.COMPLETE, missing=missing)` gives
       the status: `succeeded`, or `partial` when something is missing.
    2. `UPDATE runs SET status, missing, progress = 100, finished_at = now()
        WHERE id = :id AND status = 'running' AND attempt = :mine`.
       No row matched → return False **before** inserting anything.
    3. INSERT one `artifacts` row per file. `storage_key` must be exactly
       `runs/{run_id}/{artifact.id}.{kind}`: a DB check refuses anything else.
    4. INSERT one `run_sources` row per source.
    5. INSERT a `usage_events` row, kind `run_charged`, with the run's user_id.
    6. Return True.

    `missing` is stored as a JSON list: `json.dumps(list(missing))` cast to jsonb.

    Questions to answer before coding:
    - The files are uploaded *before* this function runs. What would a student see if
      the order were reversed and the upload then failed?
    - Why must step 2 come before steps 3 to 5, rather than checking ownership with a
      SELECT first?
    """
    new = transition(RunState(Status.RUNNING, attempt), Event.COMPLETE, missing=missing)
    async with conn.transaction():
        user_id = await conn.fetchval(
            "UPDATE runs SET status = $3, missing = $4::jsonb, "
            "progress = 100, finished_at = now() "
            "WHERE id = $1 AND status = 'running' AND attempt = $2 "
            "RETURNING user_id",
            run_id,
            attempt,
            new.status.value,
            json.dumps(list(missing)),
        )
        if user_id is None:
            return False

        await conn.executemany(
            "INSERT INTO artifacts (id, run_id, layer, kind, bytes, sha256, storage_key) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7)",
            [
                (
                    a.id,
                    run_id,
                    a.layer,
                    a.kind,
                    a.bytes,
                    a.sha256,
                    f"runs/{run_id}/{a.id}.{a.kind}",
                )
                for a in artifacts
            ],
        )
        await conn.executemany(
            "INSERT INTO run_sources (run_id, source_id, source_version) VALUES ($1, $2, $3)",
            [(run_id, source_id, version) for source_id, version in sources],
        )
        await conn.execute(
            "INSERT INTO usage_events (user_id, run_id, kind) VALUES ($1, $2, 'run_charged')",
            user_id,
            run_id,
        )
        return True


async def fail(conn: asyncpg.Connection, run_id: uuid.UUID, attempt: int, error_code: str) -> bool:
    """Record a failed run and give the credit back. Returns False if the run is no
    longer ours.

    One transaction:

    TODO(Chris):
    1. `transition(RunState(RUNNING, attempt), Event.FAIL, error_code=error_code)`.
    2. `UPDATE runs SET status, error_code, finished_at = now()` with the same guard as
       `complete`. No row matched → return False.
    3. INSERT a `usage_events` row, kind `run_released`.

    Question: nothing here touches a credit counter. How does the student get the
    credit back? (See `api/quota.py`.)
    """
    new = transition(RunState(Status.RUNNING, attempt), Event.FAIL, error_code=error_code)

    async with conn.transaction():
        user_id = await conn.fetchval(
            "UPDATE runs SET status = $3, error_code = $4, finished_at = now() "
            "WHERE id = $1 AND status = 'running' AND attempt = $2 "
            "RETURNING user_id",
            run_id,
            attempt,
            new.status.value,
            new.error_code,
        )
        if user_id is None:
            return False

        await conn.execute(
            "INSERT INTO usage_events (user_id, run_id, kind) VALUES ($1, $2, 'run_released')",
            user_id,
            run_id,
        )
        return True
