"""The worker process: a loop over the `runs` table (spec §4.1, §5.4, M9).

There is no queue service. A `queued` row in `runs` is the job, and a worker takes one by
claiming the row. Start with `python -m worker.main`.

Each pass of the loop:
1. proves the database still answers,
2. marks itself alive (the container health check reads the file's age),
3. Phase 2, M9 (Chris): claim one run, run the pipeline with heartbeats, upload, commit.

The role this connects as, `app_worker`, can read runs and projects and update a run's
state columns, and nothing else (spec §10.3).
"""

import asyncio
import logging
import os
import signal
from pathlib import Path

import asyncpg

POLL_S = 1.0  # how often an idle worker looks for a queued run (spec §5.4)
HARD_TIMEOUT_S = 300  # spec T5: hard limit for one run; the p95 target is 60 s
HEARTBEAT_S = 10  # a run is lost after 30 s without one (spec §4.1)
RECONNECT_S = 5.0
ALIVE_FILE = Path(os.environ.get("WORKER_ALIVE_FILE", "/tmp/worker-alive"))  # noqa: S108
ALIVE_MAX_AGE_S = 30

log = logging.getLogger("worker")


def mark_alive() -> None:
    ALIVE_FILE.touch()  # a local file: microseconds, not worth a thread


async def tick(conn: asyncpg.Connection) -> None:
    """One pass of the loop. Raises if the database doesn't answer."""
    await conn.execute("SELECT 1")
    mark_alive()
    # Phase 2, M9: claim → pipeline → upload → commit goes here.


async def serve(dsn: str, stop: asyncio.Event) -> None:
    """Run until `stop` is set. A lost connection is retried, never fatal: the database
    restarting must not need a human to restart every worker."""
    while not stop.is_set():
        try:
            conn = await asyncpg.connect(dsn, timeout=10)
        except (OSError, asyncpg.PostgresError, TimeoutError):
            log.warning("database unreachable, retrying in %s s", RECONNECT_S)
            await _sleep(stop, RECONNECT_S)
            continue
        try:
            while not stop.is_set():
                await tick(conn)
                await _sleep(stop, POLL_S)
        except (OSError, asyncpg.PostgresError):
            log.warning("database connection lost, reconnecting")
        finally:
            await conn.close(timeout=5)


async def _sleep(stop: asyncio.Event, seconds: float) -> None:
    """Sleep, but wake at once when asked to stop."""
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except TimeoutError:
        pass


async def _main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await serve(os.environ["DATABASE_URL"], stop)


def alive() -> bool:
    """Health check: has the loop completed a pass recently?"""
    import time

    try:
        return time.time() - ALIVE_FILE.stat().st_mtime < ALIVE_MAX_AGE_S
    except FileNotFoundError:
        return False


if __name__ == "__main__":
    asyncio.run(_main())
