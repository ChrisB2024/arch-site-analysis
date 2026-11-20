"""The worker's housekeeping, once a minute between runs (spec §4.1, §4.3).

- `reap`: a `running` run whose heartbeat is older than 30 s has lost its worker (a crash,
  a deploy, a killed container). It goes back to the queue for another attempt, or on its
  last attempt fails with `worker_lost`, which gives the student's run back.
- `expire`: 30 days after a run finished, its files are deleted from storage, then the run
  becomes `expired` and its artifact rows go with it. The run row stays: it was charged,
  and it still says what was delivered.

Every worker sweeps, so several may sweep at once. That is safe: every status comes from
`sitekit.runstate.transition`, rows are taken with `FOR UPDATE SKIP LOCKED`, and every
update is guarded by the status (and attempt) it was read with, so nothing moves twice.
"""

import asyncio
import json
import logging

import asyncpg

from sitekit.runstate import Event, RunState, Status, transition
from worker.storage import Store

EVERY_S = 60.0  # spec §4.1: the reaper checks every minute
LOST_AFTER_S = 30  # spec §4.1: running with no heartbeat for this long = worker lost
EXPIRE_AFTER_DAYS = 30  # spec §4.1
EXPIRE_BATCH = 50  # runs expired per sweep; any more wait for the next one

log = logging.getLogger("worker.sweep")


async def reap(conn: asyncpg.Connection) -> tuple[int, int]:
    """Requeue or fail every run whose worker went quiet. Returns (requeued, failed).

    A worker that was only slow, not dead, finds out at its next heartbeat: the run is no
    longer `running` with its attempt, so it stops and commits nothing (`job.work`).
    """
    requeued = failed = 0
    async with conn.transaction():
        lost = await conn.fetch(
            "SELECT id, user_id, attempt, max_attempts FROM runs "
            "WHERE status = 'running' AND heartbeat_at < now() - make_interval(secs => $1) "
            "ORDER BY heartbeat_at FOR UPDATE SKIP LOCKED",
            LOST_AFTER_S,
        )
        for row in lost:
            state = RunState(Status.RUNNING, row["attempt"], row["max_attempts"])
            new = transition(state, Event.LOSE)
            if new.status is Status.QUEUED:
                await conn.execute(
                    "UPDATE runs SET status = $3, progress = 0 "
                    "WHERE id = $1 AND status = 'running' AND attempt = $2",
                    row["id"],
                    row["attempt"],
                    new.status.value,
                )
                requeued += 1
                continue
            await conn.execute(
                "UPDATE runs SET status = $3, error_code = $4, finished_at = now() "
                "WHERE id = $1 AND status = 'running' AND attempt = $2",
                row["id"],
                row["attempt"],
                new.status.value,
                new.error_code,
            )
            # A failed run is free (spec §4.1): the same release as `runs.fail`.
            await conn.execute(
                "INSERT INTO usage_events (user_id, run_id, kind) VALUES ($1, $2, 'run_released')",
                row["user_id"],
                row["id"],
            )
            failed += 1
    return requeued, failed


async def expire(conn: asyncpg.Connection, store: Store) -> int:
    """Expire runs that finished more than 30 days ago. Returns how many.

    Files first, then the status (spec §4.1): a run is never `expired` while its files are
    still stored. A file that can't be deleted leaves its run as it was, for the next sweep.
    """
    due = await conn.fetch(
        "SELECT id, status::text AS status, missing FROM runs "
        "WHERE status IN ('succeeded', 'partial') "
        "AND finished_at < now() - make_interval(days => $1) "
        "ORDER BY finished_at LIMIT $2",
        EXPIRE_AFTER_DAYS,
        EXPIRE_BATCH,
    )
    expired = 0
    for row in due:
        missing = row["missing"]
        missing = json.loads(missing) if isinstance(missing, str) else missing
        new = transition(RunState(Status(row["status"]), missing=tuple(missing)), Event.EXPIRE)
        keys = await conn.fetch("SELECT storage_key FROM artifacts WHERE run_id = $1", row["id"])
        try:
            for key in keys:
                await asyncio.to_thread(store.delete, key["storage_key"])
        except Exception:
            log.exception("run %s: its files could not be deleted; next sweep", row["id"])
            continue
        async with conn.transaction():
            moved = await conn.execute(
                "UPDATE runs SET status = $3 WHERE id = $1 AND status = $2",
                row["id"],
                row["status"],
                new.status.value,
            )
            if moved != "UPDATE 1":
                continue  # another worker expired it first
            await conn.execute("DELETE FROM artifacts WHERE run_id = $1", row["id"])
        expired += 1
    return expired


async def sweep(conn: asyncpg.Connection, store: Store) -> None:
    """One round of housekeeping, logged when it did something.

    A sweep that fails is logged and tried again a minute later: it must never stop the
    worker doing runs. Only a lost connection is passed up, for the loop to reconnect.
    """
    try:
        requeued, failed = await reap(conn)
        if requeued or failed:
            log.warning(
                "lost runs: %s back in the queue, %s failed (worker_lost)", requeued, failed
            )
        expired = await expire(conn, store)
        if expired:
            log.info("expired %s runs", expired)
    except asyncpg.PostgresConnectionError:
        raise
    except Exception:
        if conn.is_closed():
            raise
        log.exception("sweep failed; runs carry on, next sweep in a minute")
