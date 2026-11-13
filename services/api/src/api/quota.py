"""The quota hold (spec §6.2): the one transaction that matters. Chris implements
`hold_run` (spec §15).

Submitting a run and spending a credit are the same act. `hold_run` does both in one
transaction, so there is never a run without its hold or a hold without its run, and a
student can never hold or spend more runs in a month than the plan allows (spec §4.2),
however many requests arrive at once.

There is no credit counter anywhere. The hold *is* the run row: the quota is a count of
this month's rows whose status is in `runstate.CHARGED`. A run that fails stops counting
the moment its status changes, which is how a failure "gives the credit back".

`tests/test_quota.py` is the contract.
"""

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncEngine

from sitekit.runstate import CHARGED, Status

QUOTA_TZ = ZoneInfo("America/New_York")  # spec §16-6


class QuotaExceeded(Exception):
    """This month's runs are used up. The API answers 403 `quota_exceeded`."""


class AreaExceedsPlan(Exception):
    """The project is larger than the plan allows. 403 `area_exceeds_plan`."""


class ProjectNotFound(Exception):
    """No such project, it was deleted, or it isn't this user's. 404 (spec S2)."""


class IdempotencyConflict(Exception):
    """The key was already used for a different request. 409 `idempotency_conflict`."""


@dataclass(frozen=True)
class Held:
    run_id: uuid.UUID
    replayed: bool  # True: the key was seen before, and this is the run it made then


def period_start(now: datetime) -> datetime:
    """The first instant of `now`'s calendar month in New York, as an aware datetime."""
    local = now.astimezone(QUOTA_TZ)
    return local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def hold_run(
    engine: AsyncEngine,
    *,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    options: dict,
    options_hash: str,
    snapshot: str,
    idempotency_key: str,
    retry_of: uuid.UUID | None = None,
    now: datetime | None = None,
) -> Held:
    """Create a `queued` run for this project if the user's plan allows it.

    One transaction (`async with engine.begin() as conn:`), in this order:

    TODO(Chris):
    1. Lock the user's row: `SELECT plan_id FROM users WHERE id = :uid FOR UPDATE`.
       Everything below now happens for one request per user at a time.
    2. Idempotency. Look for a run with this (user_id, idempotency_key).
       - same options_hash → return Held(that run's id, replayed=True). No new row,
         no quota check: a retried request must get its answer even when the month is
         now full.
       - different options_hash → raise IdempotencyConflict.
    3. Load the project, scoped: id AND user_id AND deleted_at IS NULL.
       Nothing → raise ProjectNotFound.
    4. Load the plan's runs_per_month and max_area_m2.
       project.area_m2 > max_area_m2 → raise AreaExceedsPlan.
    5. Count this user's runs with created_at >= period_start(now) and a status in
       runstate.CHARGED. count >= runs_per_month → raise QuotaExceeded.
    6. INSERT the run (status 'queued') and a usage_events row (kind 'run_held', with
       user_id and run_id). Return Held(new id, replayed=False).

    Raising inside the `async with` rolls everything back, so a refusal leaves no row.
    Use bound parameters for every value (`text("... :uid")`), never string formatting.
    `options` goes in as JSON text: `CAST(:options AS jsonb)` with `json.dumps(options)`.
    Each query is `await conn.execute(text(...), {...})`; see `api/projects.py` for the style.

    Questions to answer before coding:
    - Steps 5 and 6 are "check, then insert". Two requests could both pass the check
      before either inserts. Which step stops that, and why is locking the *user* row
      enough when the rows being counted are in `runs`?
    - Why must step 2 come after step 1 but before step 5?
    - The count uses `created_at`, not `finished_at`. What would a student be able to do
      at 11:59 pm on the last day of the month if it used `finished_at`?
    """
    now = now or datetime.now(UTC)
    async with engine.begin() as conn:
        # 1. Serialize this user's holds.
        plan_id = (
            await conn.execute(
                text("SELECT plan_id FROM users WHERE id = :uid FOR UPDATE"),
                {"uid": user_id},
            )
        ).scalar_one()

        # 2. Idempotency: replay or conflict, before any quota logic.
        prior = (
            await conn.execute(
                text(
                    "SELECT id, options_hash FROM runs "
                    "WHERE user_id = :uid AND idempotency_key = :key"
                ),
                {"uid": user_id, "key": idempotency_key},
            )
        ).first()
        if prior is not None:
            if prior.options_hash != options_hash:
                raise IdempotencyConflict()
            return Held(run_id=prior.id, replayed=True)

        # 3. Project, scoped to this user.
        project = (
            await conn.execute(
                text(
                    "SELECT area_m2 FROM projects "
                    "WHERE id = :pid AND user_id = :uid AND deleted_at is NULL"
                ),
                {"pid": project_id, "uid": user_id},
            )
        ).first()
        if project is None:
            raise ProjectNotFound()

        # 4. Plan limits.
        plan = (
            await conn.execute(
                text("SELECT runs_per_month, max_area_m2 FROM plans WHERE id = :plan_id"),
                {"plan_id": plan_id},
            )
        ).one()
        if project.area_m2 > plan.max_area_m2:
            raise AreaExceedsPlan()

        # 5. Count this month's charged runs.
        used = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM runs "
                    "WHERE user_id = :uid AND created_at >= :start "
                    "AND status IN :charged"
                ).bindparams(bindparam("charged", expanding=True)),
                {"uid": user_id, "start": period_start(now), "charged": [s.value for s in CHARGED]},
            )
        ).scalar_one()
        if used >= plan.runs_per_month:
            raise QuotaExceeded()

        # 6. The run row is the hold; log it.
        run_id = uuid.uuid4()
        await conn.execute(
            text(
                "INSERT INTO runs (id, user_id, project_id, status, options, "
                "options_hash, snapshot, idempotency_key, retry_of, created_at) "
                "VALUES (:id, :uid, :pid, :status, CAST(:options AS jsonb), "
                ":hash, :snapshot, :key, :retry_of, :now)"
            ),
            {
                "id": run_id,
                "uid": user_id,
                "pid": project_id,
                "status": Status.QUEUED.value,
                "options": json.dumps(options),
                "hash": options_hash,
                "snapshot": snapshot,
                "key": idempotency_key,
                "retry_of": retry_of,
                "now": now,
            },
        )
        await conn.execute(
            text(
                "INSERT INTO usage_events (user_id, run_id, kind, at) "
                "VALUES (:uid, :run_id, 'run_held', :now)"
            ),
            {"uid": user_id, "run_id": run_id, "now": now},
        )
        return Held(run_id=run_id, replayed=False)
