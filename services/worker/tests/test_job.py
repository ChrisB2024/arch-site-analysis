"""A claimed run, end to end (spec §4.1, §4.2, M9): the real pipeline on the golden
snapshot, the real database (`make test-db`), and an in-memory file store.
"""

import asyncio
import hashlib
import json
import os
import threading
import uuid
from pathlib import Path

import asyncpg
import pytest

from sitekit.sources.snapshot import Snapshot
from worker import job, runs
from worker.storage import MemoryStore

ADDR = os.environ.get("TEST_DB_ADDR")
pytestmark = pytest.mark.skipif(ADDR is None, reason="needs Postgres: run `make test-db`")

GOLDEN = Path(__file__).parents[3] / "packages/sitekit/tests/golden/washington-park"
OPTIONS = {"layers": ["site_base"], "formats": ["3dm", "dxf"], "unit": "ft"}


def square(x: float, y: float, d: float = 0.0008) -> str:
    ring = [(x - d, y - d), (x + d, y - d), (x + d, y + d), (x - d, y + d), (x - d, y - d)]
    return "POLYGON((" + ", ".join(f"{px} {py}" for px, py in ring) + "))"


BY_THE_PARK = square(-74.1716, 40.7445)  # inside the golden snapshot's data
ELSEWHERE = square(-74.25, 40.78)  # in Essex County, but the golden snapshot has no data there


async def connect(user: str, password_var: str) -> asyncpg.Connection:
    host, port = ADDR.rsplit(":", 1)
    return await asyncpg.connect(
        host=host,
        port=int(port),
        user=user,
        password=os.environ[password_var],
        database="archimap",
    )


def scenario(test):
    def wrapper() -> None:
        async def go() -> None:
            own = await connect("migrator", "MIGRATOR_DB_PASSWORD")
            worker = await connect("app_worker", "APP_WORKER_DB_PASSWORD")
            try:
                await own.execute(
                    "UPDATE runs SET status = 'failed', error_code = 'test_cleanup', "
                    "finished_at = now() WHERE status = 'queued'"
                )
                await test(own, worker)
            finally:
                await worker.close()
                await own.close()

        asyncio.run(go())

    wrapper.__name__ = test.__name__
    return wrapper


async def queued(own: asyncpg.Connection, boundary: str, options: dict = OPTIONS) -> uuid.UUID:
    user = await own.fetchval(
        "INSERT INTO users (email, hashed_password) VALUES ($1, 'x') RETURNING id",
        f"{uuid.uuid4().hex}@example.com",
    )
    project = await own.fetchval(
        "INSERT INTO projects (user_id, name, area_m2, boundary) "
        "VALUES ($1, 'Studio', 24000, ST_GeomFromText($2, 4326)) RETURNING id",
        user,
        boundary,
    )
    return await own.fetchval(
        "INSERT INTO runs (project_id, user_id, options, options_hash, snapshot, "
        "idempotency_key) VALUES ($1, $2, $3::jsonb, $4, 'golden-washington-park@2026.11', $5) "
        "RETURNING id",
        project,
        user,
        json.dumps(options),
        "a" * 64,
        str(uuid.uuid4()),
    )


@pytest.fixture(scope="module")
def snapshot() -> Snapshot:
    return Snapshot.open(GOLDEN / "snapshot")


def test_a_run_by_the_park_ends_with_its_files_stored_and_credited(snapshot: Snapshot) -> None:
    @scenario
    async def check(own: asyncpg.Connection, worker: asyncpg.Connection) -> None:
        run_id = await queued(own, BY_THE_PARK)
        store = MemoryStore()
        await job.mirror_sources(worker, snapshot)
        await job.work(worker, await runs.claim(worker), snapshot, store)

        run = await own.fetchrow("SELECT * FROM runs WHERE id = $1", run_id)
        assert run["status"] in ("succeeded", "partial")
        assert (run["status"] == "partial") == bool(json.loads(run["missing"]))
        assert (run["progress"], run["error_code"]) == (100, None)

        files = await own.fetch("SELECT * FROM artifacts WHERE run_id = $1", run_id)
        assert sorted(f["kind"] for f in files) == ["3dm", "dxf"]
        assert sorted(store.files) == sorted(f["storage_key"] for f in files)
        for f in files:
            data = store.files[f["storage_key"]]
            assert (len(data), hashlib.sha256(data).hexdigest()) == (f["bytes"], f["sha256"])
            assert f["id"] == job.artifact_id(run_id, f["layer"], f["kind"])

        credited = await own.fetch("SELECT source_id FROM run_sources WHERE run_id = $1", run_id)
        assert {"overture-buildings", "usgs-3dep-1m"} <= {c["source_id"] for c in credited}

    check()


def test_a_diagram_run_stores_each_sheet_as_its_own_file(snapshot: Snapshot) -> None:
    @scenario
    async def check(own: asyncpg.Connection, worker: asyncpg.Connection) -> None:
        options = {
            "layers": ["site_base", "solid_void"],
            "formats": ["dxf", "pdf", "svg"],
            "unit": "ft",
            "style": "plain",
        }
        run_id = await queued(own, BY_THE_PARK, options)
        store = MemoryStore()
        await job.mirror_sources(worker, snapshot)
        await job.work(worker, await runs.claim(worker), snapshot, store)

        assert (await own.fetchval("SELECT error_code FROM runs WHERE id = $1", run_id)) is None
        files = await own.fetch(
            "SELECT * FROM artifacts WHERE run_id = $1 ORDER BY layer, kind::text", run_id
        )
        assert [(f["layer"], f["kind"]) for f in files] == [
            ("site_base", "dxf"),
            ("solid_void", "pdf"),
            ("solid_void", "svg"),
        ]
        assert len({f["id"] for f in files}) == 3
        for f in files:
            assert f["id"] == job.artifact_id(run_id, f["layer"], f["kind"])
            data = store.files[f["storage_key"]]
            assert (len(data), hashlib.sha256(data).hexdigest()) == (f["bytes"], f["sha256"])
        sheet = store.files[files[2]["storage_key"]]
        assert sheet.startswith(b"<?xml") and b"FIG-SOLID" in sheet

    check()


def test_a_site_the_snapshot_has_no_data_for_fails_and_stores_nothing(
    snapshot: Snapshot,
) -> None:
    @scenario
    async def check(own: asyncpg.Connection, worker: asyncpg.Connection) -> None:
        run_id = await queued(own, ELSEWHERE)
        store = MemoryStore()
        await job.work(worker, await runs.claim(worker), snapshot, store)
        run = await own.fetchrow("SELECT * FROM runs WHERE id = $1", run_id)
        assert (run["status"], run["error_code"]) == ("failed", "data_unavailable")
        assert store.files == {}
        assert await own.fetch("SELECT 1 FROM artifacts WHERE run_id = $1", run_id) == []

    check()


def test_a_broken_store_fails_the_run_instead_of_losing_it(snapshot: Snapshot) -> None:
    class Down:
        def put(self, key: str, data: bytes) -> None:
            raise ConnectionError("storage is down")

    @scenario
    async def check(own: asyncpg.Connection, worker: asyncpg.Connection) -> None:
        run_id = await queued(own, BY_THE_PARK)
        await job.work(worker, await runs.claim(worker), snapshot, Down())
        run = await own.fetchrow("SELECT * FROM runs WHERE id = $1", run_id)
        assert (run["status"], run["error_code"]) == ("failed", "internal_error")

    check()


def test_a_run_taken_away_mid_flight_commits_nothing(
    snapshot: Snapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(job, "HEARTBEAT_S", 0.01)

    @scenario
    async def check(own: asyncpg.Connection, worker: asyncpg.Connection) -> None:
        run_id = await queued(own, BY_THE_PARK)
        claimed = await runs.claim(worker)
        # The reaper gives the run back to the queue before this worker's first heartbeat.
        await own.execute("UPDATE runs SET status = 'queued' WHERE id = $1", run_id)
        await job.work(worker, claimed, snapshot, MemoryStore())
        run = await own.fetchrow("SELECT * FROM runs WHERE id = $1", run_id)
        assert run["status"] == "queued"
        assert await own.fetch("SELECT 1 FROM artifacts WHERE run_id = $1", run_id) == []

    check()


def test_a_run_past_the_hard_timeout_fails_and_the_worker_must_restart(
    snapshot: Snapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(job, "HARD_TIMEOUT_S", 0.2)
    release = threading.Event()

    def never_done(*_: object) -> None:  # a pipeline stuck in a loop
        release.wait(5)
        raise RuntimeError("released by the test")

    monkeypatch.setattr(job, "_build", never_done)

    @scenario
    async def check(own: asyncpg.Connection, worker: asyncpg.Connection) -> None:
        run_id = await queued(own, BY_THE_PARK)
        try:
            # A thread can't be killed: the worker gives up the run, then must exit (T5).
            with pytest.raises(job.Stuck):
                await job.work(worker, await runs.claim(worker), snapshot, MemoryStore())
        finally:
            release.set()
        run = await own.fetchrow("SELECT * FROM runs WHERE id = $1", run_id)
        assert (run["status"], run["error_code"]) == ("failed", "timeout")
        events = await own.fetch("SELECT kind::text FROM usage_events WHERE run_id = $1", run_id)
        assert [e["kind"] for e in events] == ["run_released"]

    check()


def test_mirroring_sources_twice_changes_nothing(snapshot: Snapshot) -> None:
    @scenario
    async def check(own: asyncpg.Connection, worker: asyncpg.Connection) -> None:
        await job.mirror_sources(worker, snapshot)
        before = await own.fetch("SELECT * FROM sources ORDER BY id, version")
        await job.mirror_sources(worker, snapshot)
        assert await own.fetch("SELECT * FROM sources ORDER BY id, version") == before
        assert {"overture-buildings", "usgs-3dep-1m"} <= {row["id"] for row in before}

    check()
