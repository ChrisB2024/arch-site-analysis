"""A failing sweep must never stop the worker doing runs (spec §4.1). No database needed:
the sweep's SQL is tested against Postgres in test_runs.py."""

import asyncio
import contextlib
import logging

import asyncpg
import pytest

from worker import sweep
from worker.storage import MemoryStore


class Broken:
    """A connection whose queries all fail with `error`."""

    def __init__(self, error: Exception, closed: bool = False) -> None:
        self.error = error
        self.closed = closed

    def transaction(self) -> contextlib.nullcontext:
        return contextlib.nullcontext()

    async def fetch(self, *_: object) -> list:
        raise self.error

    def is_closed(self) -> bool:
        return self.closed


def test_a_failing_sweep_is_logged_and_the_worker_carries_on(caplog) -> None:
    conn = Broken(asyncpg.InsufficientPrivilegeError("permission denied for table artifacts"))
    with caplog.at_level(logging.ERROR, logger="worker.sweep"):
        asyncio.run(sweep.sweep(conn, MemoryStore()))
    assert "sweep failed" in caplog.text


@pytest.mark.parametrize(
    "conn",
    [
        Broken(asyncpg.ConnectionDoesNotExistError("gone")),
        Broken(ConnectionResetError("reset"), closed=True),
    ],
)
def test_a_lost_connection_is_passed_up_so_the_loop_reconnects(conn: Broken) -> None:
    with pytest.raises((asyncpg.PostgresConnectionError, OSError)):
        asyncio.run(sweep.sweep(conn, MemoryStore()))
