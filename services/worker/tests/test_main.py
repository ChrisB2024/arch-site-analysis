"""Worker loop tests: it stays up through database trouble and reports its own health."""

import asyncio
import os
import time
from pathlib import Path

import asyncpg
import pytest

from worker import job, main, sweep
from worker.storage import MemoryStore


class FakeConn:
    def __init__(self, fail_after: int | None = None) -> None:
        self.calls = 0
        self.fail_after = fail_after
        self.closed = False

    async def execute(self, sql: str) -> None:
        self.calls += 1
        if self.fail_after is not None and self.calls > self.fail_after:
            raise asyncpg.ConnectionDoesNotExistError("gone")

    async def close(self, **_: float) -> None:
        self.closed = True


@pytest.fixture(autouse=True)
def fast(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(main, "POLL_S", 0.001)
    monkeypatch.setattr(main, "RECONNECT_S", 0.001)
    monkeypatch.setattr(main, "ALIVE_FILE", tmp_path / "alive")


def serve_with(monkeypatch: pytest.MonkeyPatch, connections: list, store=None) -> list:
    """Run the loop against a scripted series of connection attempts, then stop it."""
    handed_out = []

    async def run() -> None:
        stop = asyncio.Event()

        async def connect(dsn: str, **_: float) -> FakeConn:
            if not connections:
                stop.set()
                raise OSError("no more scripted connections")
            nxt = connections.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            handed_out.append(nxt)
            return nxt

        monkeypatch.setattr(main.asyncpg, "connect", connect)
        await asyncio.wait_for(main.serve("postgresql://x", stop, store=store), timeout=5)

    asyncio.run(run())
    return handed_out


def test_a_pass_marks_the_worker_alive() -> None:
    assert not main.alive()
    asyncio.run(main.tick(FakeConn()))
    assert main.alive()


def test_a_stale_alive_file_means_unhealthy() -> None:
    asyncio.run(main.tick(FakeConn()))
    old = time.time() - main.ALIVE_MAX_AGE_S - 1
    os.utime(main.ALIVE_FILE, (old, old))
    assert not main.alive()


def test_a_database_that_is_down_at_start_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    conns = serve_with(monkeypatch, [OSError("refused"), FakeConn(fail_after=2)])
    assert conns[0].calls == 3  # two good passes, then the failure


def test_a_lost_connection_is_closed_and_replaced(monkeypatch: pytest.MonkeyPatch) -> None:
    first, second = serve_with(monkeypatch, [FakeConn(fail_after=1), FakeConn(fail_after=1)])
    assert first.closed and second.closed
    assert second.calls == 2


def test_each_connection_sweeps_first_then_once_a_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    swept = []

    async def fake_sweep(conn: FakeConn, store: MemoryStore) -> None:
        swept.append(conn)

    monkeypatch.setattr(main.sweep, "sweep", fake_sweep)
    conns = serve_with(monkeypatch, [FakeConn(fail_after=3), FakeConn(fail_after=3)], MemoryStore())
    assert swept == conns  # once each: the next sweep would be a minute later


def test_the_limits_match_the_spec() -> None:
    assert job.HARD_TIMEOUT_S == 300
    assert job.HEARTBEAT_S * 3 <= 30  # three missed heartbeats before a run counts as lost
    assert sweep.LOST_AFTER_S == 30 and sweep.EVERY_S == 60 and sweep.EXPIRE_AFTER_DAYS == 30
