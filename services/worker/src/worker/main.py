"""The worker process: a loop over the `runs` table (spec §4.1, §5.4, M9).

There is no queue service. A `queued` row in `runs` is the job, and a worker takes one by
claiming the row. Start with `python -m worker.main`.

Each pass of the loop:
1. proves the database still answers,
2. marks itself alive (the container health check reads the file's age),
3. claims one queued run, if there is one, and carries it to a final state (`job.work`).

Once a minute, between passes, it also sweeps (`sweep.py`): runs whose worker was lost go
back to the queue, and runs finished 30 days ago expire.

The role this connects as, `app_worker`, can read runs and projects and update a run's
state columns, and nothing else (spec §10.3).
"""

import asyncio
import logging
import math
import os
import signal
import time
from pathlib import Path

import asyncpg

from sitekit.sources.snapshot import Snapshot
from worker import job, runs, sweep
from worker.storage import S3Store, Store, open_snapshot

POLL_S = 1.0  # how often an idle worker looks for a queued run (spec §5.4)
RECONNECT_S = 5.0
ALIVE_FILE = Path(os.environ.get("WORKER_ALIVE_FILE", "/tmp/worker-alive"))  # noqa: S108
ALIVE_MAX_AGE_S = 30

log = logging.getLogger("worker")


def mark_alive() -> None:
    ALIVE_FILE.touch()  # a local file: microseconds, not worth a thread


async def tick(
    conn: asyncpg.Connection, snapshot: Snapshot | None = None, store: Store | None = None
) -> bool:
    """One pass of the loop. Returns whether it did a run (so the caller needn't wait
    before looking for the next). Raises if the database doesn't answer."""
    await conn.execute("SELECT 1")
    mark_alive()
    if snapshot is None or store is None:
        return False
    claimed = await runs.claim(conn)
    if claimed is None:
        return False
    await job.work(conn, claimed, snapshot, store)
    mark_alive()
    return True


async def serve(
    dsn: str, stop: asyncio.Event, snapshot: Snapshot | None = None, store: Store | None = None
) -> None:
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
            if snapshot is not None:
                await job.mirror_sources(conn, snapshot)
            swept_at = -math.inf
            while not stop.is_set():
                # Housekeeping between runs (spec §4.1): lost runs, then expired ones.
                if store is not None and time.monotonic() - swept_at >= sweep.EVERY_S:
                    await sweep.sweep(conn, store)
                    swept_at = time.monotonic()
                if not await tick(conn, snapshot, store):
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
    store = S3Store()
    # Opening verifies every file against the manifest (spec §9 failure modes).
    snapshot = open_snapshot(store.get)
    await serve(os.environ["DATABASE_URL"], stop, snapshot, store)


def alive() -> bool:
    """Health check: has the loop completed a pass recently?"""
    import time

    try:
        return time.time() - ALIVE_FILE.stat().st_mtime < ALIVE_MAX_AGE_S
    except FileNotFoundError:
        return False


if __name__ == "__main__":
    asyncio.run(_main())
