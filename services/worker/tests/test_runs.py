"""Claim / heartbeat / commit contract (spec §4.1, §4.2, T4, T5) against the real database
(`make test-db`).

The functions run as the `app_worker` role, exactly as they will in the worker. The tests
set up and inspect data as the schema owner.
"""

import asyncio
import json
import os
import uuid
from datetime import UTC, datetime, timedelta

import asyncpg
import pytest

from worker import runs
from worker.runs import Claimed, Stored

ADDR = os.environ.get("TEST_DB_ADDR")
needs_db = pytest.mark.skipif(ADDR is None, reason="needs Postgres: run `make test-db`")

BOUNDARY = (
    "POLYGON((-74.172 40.743, -74.170 40.743, -74.170 40.745, -74.172 40.745, -74.172 40.743))"
)
SITE = (
    "POLYGON((-74.1715 40.7435, -74.171 40.7435, -74.171 40.744, -74.1715 40.744, "
    "-74.1715 40.7435))"
)
SHA = "a" * 64
OPTIONS = {"layers": ["site_base"], "formats": ["dxf", "3dm"], "unit": "ft"}
LONG_AGO = datetime(2020, 1, 1, tzinfo=UTC)  # older than any run another test left queued


class World:
    """One test's database access: `own` is the schema owner, `worker()` opens a
    connection as the worker's role."""

    def __init__(self, own: asyncpg.Connection) -> None:
        self.own = own
        self.opened: list[asyncpg.Connection] = []

    async def worker(self) -> asyncpg.Connection:
        host, port = ADDR.rsplit(":", 1)
        conn = await asyncpg.connect(
            host=host,
            port=int(port),
            user="app_worker",
            password=os.environ["APP_WORKER_DB_PASSWORD"],
            database="archimap",
        )
        self.opened.append(conn)
        return conn

    async def queued(self, age: int = 0, site: bool = False) -> uuid.UUID:
        """A queued run of a fresh student. A larger `age` makes it older."""
        user = await self.own.fetchval(
            "INSERT INTO users (email, hashed_password) VALUES ($1, 'x') RETURNING id",
            f"{uuid.uuid4().hex}@example.com",
        )
        project = await self.own.fetchval(
            "INSERT INTO projects (user_id, name, area_m2, boundary, site) VALUES "
            "($1, 'Studio', 37000, ST_GeomFromText($2, 4326), ST_GeomFromText($3, 4326)) "
            "RETURNING id",
            user,
            BOUNDARY,
            SITE if site else None,
        )
        return await self.own.fetchval(
            "INSERT INTO runs (project_id, user_id, options, options_hash, snapshot, "
            "idempotency_key, created_at) VALUES ($1, $2, $3::jsonb, $4, 'golden@2026.11', $5, $6) "
            "RETURNING id",
            project,
            user,
            json.dumps(OPTIONS),
            SHA,
            str(uuid.uuid4()),
            LONG_AGO - timedelta(seconds=age),
        )

    async def run(self, run_id: uuid.UUID) -> asyncpg.Record:
        return await self.own.fetchrow("SELECT * FROM runs WHERE id = $1", run_id)

    async def events(self, run_id: uuid.UUID) -> list[str]:
        rows = await self.own.fetch(
            "SELECT kind::text FROM usage_events WHERE run_id = $1 ORDER BY id", run_id
        )
        return [row["kind"] for row in rows]

    async def source(self) -> tuple[str, str]:
        """A source version this run can credit."""
        version = uuid.uuid4().hex
        await self.own.execute(
            "INSERT INTO sources (id, version, name, license, attribution, url, retrieved_at) "
            "VALUES ('test-buildings', $1, 'Buildings', 'ODbL-1.0', '© Someone', 'https://x', "
            "now())",
            version,
        )
        return ("test-buildings", version)

    async def lose(self, run_id: uuid.UUID) -> None:
        """What the reaper does to a run whose worker went quiet: back to the queue."""
        await self.own.execute("UPDATE runs SET status = 'queued' WHERE id = $1", run_id)


def scenario(test):
    """Run an `async def test(world)` against the real database, on an empty queue."""

    def wrapper() -> None:
        async def go() -> None:
            host, port = ADDR.rsplit(":", 1)
            own = await asyncpg.connect(
                host=host,
                port=int(port),
                user="migrator",
                password=os.environ["MIGRATOR_DB_PASSWORD"],
                database="archimap",
            )
            world = World(own)
            try:
                # The queue is shared by every test in the suite: empty it first, so
                # "the oldest queued run" is one this test made.
                await own.execute(
                    "UPDATE runs SET status = 'failed', error_code = 'test_cleanup', "
                    "finished_at = now() WHERE status = 'queued'"
                )
                await test(world)
            finally:
                for conn in world.opened:
                    await conn.close()
                await own.close()

        asyncio.run(go())

    wrapper.__name__ = test.__name__
    return needs_db(wrapper)


def stored(kind: str = "dxf") -> Stored:
    return Stored(id=uuid.uuid4(), kind=kind, bytes=1234, sha256=SHA)


# --- claim -------------------------------------------------------------------------------------


@scenario
async def test_an_empty_queue_gives_nothing(w: World) -> None:
    assert await runs.claim(await w.worker()) is None


@scenario
async def test_claim_takes_the_run_and_marks_it_running(w: World) -> None:
    run_id = await w.queued(site=True)
    claimed = await runs.claim(await w.worker())
    assert isinstance(claimed, Claimed)
    assert (claimed.run_id, claimed.attempt) == (run_id, 1)
    assert (claimed.options, claimed.snapshot) == (OPTIONS, "golden@2026.11")
    assert claimed.boundary["type"] == "Polygon" and claimed.site["type"] == "Polygon"
    assert claimed.boundary["coordinates"][0][0] == [-74.172, 40.743]
    row = await w.run(run_id)
    assert (row["status"], row["attempt"]) == ("running", 1)
    assert row["started_at"] is not None and row["heartbeat_at"] is not None


@scenario
async def test_a_run_without_a_site_lot_claims_with_none(w: World) -> None:
    await w.queued()
    claimed = await runs.claim(await w.worker())
    assert claimed.site is None


@scenario
async def test_the_oldest_run_is_claimed_first(w: World) -> None:
    newer = await w.queued(age=10)
    older = await w.queued(age=20)
    conn = await w.worker()
    assert [(await runs.claim(conn)).run_id, (await runs.claim(conn)).run_id] == [older, newer]
    assert await runs.claim(conn) is None


@scenario
async def test_two_workers_and_one_run_exactly_one_claims_it(w: World) -> None:
    run_id = await w.queued()
    results = await asyncio.gather(runs.claim(await w.worker()), runs.claim(await w.worker()))
    assert [r.run_id for r in results if r is not None] == [run_id]
    assert (await w.run(run_id))["attempt"] == 1


@scenario
async def test_two_workers_and_two_runs_each_gets_one(w: World) -> None:
    both = {await w.queued(age=1), await w.queued(age=2)}
    results = await asyncio.gather(runs.claim(await w.worker()), runs.claim(await w.worker()))
    assert {r.run_id for r in results} == both


@scenario
async def test_a_run_given_back_to_the_queue_is_claimed_with_the_next_attempt(w: World) -> None:
    run_id = await w.queued()
    conn = await w.worker()
    assert (await runs.claim(conn)).attempt == 1
    await w.lose(run_id)
    assert (await runs.claim(conn)).attempt == 2


# --- heartbeat ---------------------------------------------------------------------------------


@scenario
async def test_a_heartbeat_moves_the_clock_and_the_progress(w: World) -> None:
    run_id = await w.queued()
    conn = await w.worker()
    claimed = await runs.claim(conn)
    await w.own.execute("UPDATE runs SET heartbeat_at = $2 WHERE id = $1", run_id, LONG_AGO)
    assert await runs.heartbeat(conn, run_id, claimed.attempt, 40) is True
    row = await w.run(run_id)
    assert row["progress"] == 40 and row["heartbeat_at"] > LONG_AGO


@scenario
async def test_a_stale_workers_heartbeat_changes_nothing(w: World) -> None:
    run_id = await w.queued()
    stale, fresh = await w.worker(), await w.worker()
    first = await runs.claim(stale)
    await w.lose(run_id)
    second = await runs.claim(fresh)
    assert await runs.heartbeat(stale, run_id, first.attempt, 90) is False
    assert (await w.run(run_id))["progress"] == 0
    assert await runs.heartbeat(fresh, run_id, second.attempt, 10) is True


# --- complete ----------------------------------------------------------------------------------


@scenario
async def test_complete_records_files_sources_and_success_together(w: World) -> None:
    run_id = await w.queued()
    conn = await w.worker()
    claimed = await runs.claim(conn)
    dxf, model = stored("dxf"), stored("3dm")
    source = await w.source()
    done = await runs.complete(
        conn, run_id, claimed.attempt, artifacts=[dxf, model], sources=[source]
    )
    assert done is True
    row = await w.run(run_id)
    assert (row["status"], row["progress"], json.loads(row["missing"])) == ("succeeded", 100, [])
    assert row["finished_at"] is not None
    files = await w.own.fetch(
        "SELECT id, kind::text, storage_key, bytes, sha256 FROM artifacts WHERE run_id = $1 "
        "ORDER BY kind",
        run_id,
    )
    assert [tuple(f) for f in files] == [
        (model.id, "3dm", f"runs/{run_id}/{model.id}.3dm", 1234, SHA),
        (dxf.id, "dxf", f"runs/{run_id}/{dxf.id}.dxf", 1234, SHA),
    ]
    credited = await w.own.fetch(
        "SELECT source_id, source_version FROM run_sources WHERE run_id = $1", run_id
    )
    assert [tuple(c) for c in credited] == [source]
    assert await w.events(run_id) == ["run_charged"]


@scenario
async def test_complete_with_something_missing_is_partial(w: World) -> None:
    run_id = await w.queued()
    conn = await w.worker()
    claimed = await runs.claim(conn)
    assert await runs.complete(
        conn, run_id, claimed.attempt, artifacts=[stored()], sources=[], missing=("parcels",)
    )
    row = await w.run(run_id)
    assert (row["status"], json.loads(row["missing"])) == ("partial", ["parcels"])


@scenario
async def test_a_stale_worker_cannot_commit(w: World) -> None:
    run_id = await w.queued()
    stale, fresh = await w.worker(), await w.worker()
    first = await runs.claim(stale)
    await w.lose(run_id)
    await runs.claim(fresh)
    done = await runs.complete(stale, run_id, first.attempt, artifacts=[stored()], sources=[])
    assert done is False
    assert (await w.run(run_id))["status"] == "running"  # still the second worker's
    assert await w.own.fetch("SELECT 1 FROM artifacts WHERE run_id = $1", run_id) == []
    assert await w.events(run_id) == []


@scenario
async def test_a_refused_file_undoes_the_whole_commit(w: World) -> None:
    run_id = await w.queued()
    conn = await w.worker()
    claimed = await runs.claim(conn)
    twice = [stored("dxf"), stored("dxf")]  # the table allows one file per kind per run
    with pytest.raises(asyncpg.UniqueViolationError):
        await runs.complete(conn, run_id, claimed.attempt, artifacts=twice, sources=[])
    assert (await w.run(run_id))["status"] == "running"
    assert await w.own.fetch("SELECT 1 FROM artifacts WHERE run_id = $1", run_id) == []


@scenario
async def test_a_finished_run_cannot_be_completed_again(w: World) -> None:
    run_id = await w.queued()
    conn = await w.worker()
    claimed = await runs.claim(conn)
    assert await runs.complete(conn, run_id, claimed.attempt, artifacts=[stored()], sources=[])
    again = await runs.complete(conn, run_id, claimed.attempt, artifacts=[stored()], sources=[])
    assert again is False
    assert await w.events(run_id) == ["run_charged"]


# --- fail --------------------------------------------------------------------------------------


@scenario
async def test_fail_records_the_code_and_releases_the_credit(w: World) -> None:
    run_id = await w.queued()
    conn = await w.worker()
    claimed = await runs.claim(conn)
    assert await runs.fail(conn, run_id, claimed.attempt, "timeout") is True
    row = await w.run(run_id)
    assert (row["status"], row["error_code"]) == ("failed", "timeout")
    assert row["finished_at"] is not None
    assert await w.events(run_id) == ["run_released"]


@scenario
async def test_a_stale_worker_cannot_fail_the_run(w: World) -> None:
    run_id = await w.queued()
    stale, fresh = await w.worker(), await w.worker()
    first = await runs.claim(stale)
    await w.lose(run_id)
    await runs.claim(fresh)
    assert await runs.fail(stale, run_id, first.attempt, "timeout") is False
    assert (await w.run(run_id))["status"] == "running"
    assert await w.events(run_id) == []
