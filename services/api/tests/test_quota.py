"""Quota hold contract (spec §6.2, §4.2, §12) against the real database (`make test-db`).

`hold_run` runs as the `app_api` role, exactly as it will inside the API. The tests set
up and inspect data as the schema owner.
"""

import asyncio
import json
import os
import uuid
from datetime import UTC, datetime

import asyncpg
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from api import quota
from api.quota import (
    AreaExceedsPlan,
    Held,
    IdempotencyConflict,
    ProjectNotFound,
    QuotaExceeded,
    hold_run,
    period_start,
)

ADDR = os.environ.get("TEST_DB_ADDR")
needs_db = pytest.mark.skipif(ADDR is None, reason="needs Postgres: run `make test-db`")

LIMIT = 10  # the stub plan (spec §16-5)
HASH_A, HASH_B = "a" * 64, "b" * 64
BOUNDARY = (
    "POLYGON((-74.172 40.743, -74.170 40.743, -74.170 40.745, -74.172 40.745, -74.172 40.743))"
)
NOW = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)


class World:
    """One test's database access: `engine` is the API's role, `own` is the schema owner."""

    def __init__(self, engine: AsyncEngine, own: asyncpg.Connection) -> None:
        self.engine, self.own = engine, own

    async def user(self) -> uuid.UUID:
        return await self.own.fetchval(
            "INSERT INTO users (email, hashed_password) VALUES ($1, 'x') RETURNING id",
            f"{uuid.uuid4().hex}@example.com",
        )

    async def project(self, user: uuid.UUID, area_m2: float = 37_000) -> uuid.UUID:
        return await self.own.fetchval(
            "INSERT INTO projects (user_id, name, area_m2, boundary) "
            "VALUES ($1, 'Studio', $2, ST_GeomFromText($3, 4326)) RETURNING id",
            user,
            area_m2,
            BOUNDARY,
        )

    async def student(self) -> tuple[uuid.UUID, uuid.UUID]:
        user = await self.user()
        return user, await self.project(user)

    async def existing_runs(
        self, user: uuid.UUID, project: uuid.UUID, n: int, status: str, created: datetime = NOW
    ) -> None:
        """Runs already in the table, as if earlier submissions had made them."""
        for _ in range(n):
            await self.own.execute(
                "INSERT INTO runs (project_id, user_id, options, options_hash, snapshot, "
                "idempotency_key, status, created_at, finished_at, error_code, missing) "
                "VALUES ($1, $2, '{}', $3, 's@1', $4, $5::run_status, $6::timestamptz, "
                "CASE WHEN $5::text IN ('succeeded','partial','failed','expired') "
                "     THEN $6::timestamptz END, "
                "CASE WHEN $5::text = 'failed' THEN 'write_failed' END, "
                "CASE WHEN $5::text = 'partial' THEN '[\"parcels\"]'::jsonb ELSE '[]'::jsonb END)",
                project,
                user,
                HASH_A,
                str(uuid.uuid4()),
                status,
                created,
            )

    async def hold(self, user: uuid.UUID, project: uuid.UUID, **changes) -> Held:
        args = {
            "user_id": user,
            "project_id": project,
            "options": {"formats": ["dxf"], "unit": "ft"},
            "options_hash": HASH_A,
            "snapshot": "golden@2026.11",
            "idempotency_key": str(uuid.uuid4()),
            "now": NOW,
        } | changes
        return await hold_run(self.engine, **args)

    async def runs(self, user: uuid.UUID) -> list[asyncpg.Record]:
        return await self.own.fetch("SELECT * FROM runs WHERE user_id = $1", user)

    async def events(self, user: uuid.UUID) -> list[asyncpg.Record]:
        return await self.own.fetch("SELECT * FROM usage_events WHERE user_id = $1", user)


def run_scenario(test) -> None:
    """Run an `async def test(world)` against the real database."""

    async def go() -> None:
        host, port = ADDR.rsplit(":", 1)
        engine = create_async_engine(
            f"postgresql+asyncpg://app_api:{os.environ['APP_API_DB_PASSWORD']}@{ADDR}/archimap",
            pool_size=20,
        )
        own = await asyncpg.connect(
            host=host,
            port=int(port),
            user="migrator",
            password=os.environ["MIGRATOR_DB_PASSWORD"],
            database="archimap",
        )
        try:
            await test(World(engine, own))
        finally:
            await own.close()
            await engine.dispose()

    asyncio.run(go())


def scenario(test):
    def wrapper() -> None:
        run_scenario(test)

    wrapper.__name__ = test.__name__
    return needs_db(wrapper)


# --- the period (already implemented: a pure helper) --------------------------------------------


@pytest.mark.parametrize(
    ("now", "start"),
    [
        ("2026-11-15T12:00:00+00:00", "2026-11-01T00:00:00-04:00"),  # Nov 1 is still daylight time
        ("2026-11-01T03:59:59+00:00", "2026-10-01T00:00:00-04:00"),  # 11:59 pm Oct 31 in New York
        ("2026-11-01T04:00:00+00:00", "2026-11-01T00:00:00-04:00"),  # midnight in New York
        ("2027-01-01T04:59:59+00:00", "2026-12-01T00:00:00-05:00"),  # winter: UTC-5
    ],
)
def test_the_month_starts_at_midnight_in_new_york(now: str, start: str) -> None:
    assert period_start(datetime.fromisoformat(now)) == datetime.fromisoformat(start)
    assert period_start(datetime.fromisoformat(now)).tzinfo is quota.QUOTA_TZ


# --- a hold makes exactly one queued run ---------------------------------------------------------


@scenario
async def test_a_hold_creates_a_queued_run_and_logs_it(w: World) -> None:
    user, project = await w.student()
    held = await w.hold(user, project, idempotency_key="k1")
    assert held.replayed is False
    (run,) = await w.runs(user)
    assert (run["id"], run["status"], run["project_id"]) == (held.run_id, "queued", project)
    assert (run["attempt"], run["progress"], run["idempotency_key"]) == (0, 0, "k1")
    assert json.loads(run["options"]) == {"formats": ["dxf"], "unit": "ft"}
    assert (run["options_hash"], run["snapshot"]) == (HASH_A, "golden@2026.11")
    (event,) = await w.events(user)
    assert (event["kind"], event["run_id"]) == ("run_held", held.run_id)


# --- the limit -------------------------------------------------------------------------------


@scenario
async def test_the_last_credit_can_be_spent_and_the_next_is_refused(w: World) -> None:
    user, project = await w.student()
    await w.existing_runs(user, project, LIMIT - 1, "succeeded")
    await w.hold(user, project)
    with pytest.raises(QuotaExceeded):
        await w.hold(user, project)
    assert len(await w.runs(user)) == LIMIT


@scenario
async def test_ten_submits_at_once_with_one_credit_left_make_one_run(w: World) -> None:
    user, project = await w.student()
    await w.existing_runs(user, project, LIMIT - 1, "succeeded")
    results = await asyncio.gather(
        *(w.hold(user, project) for _ in range(10)), return_exceptions=True
    )
    unexpected = [r for r in results if not isinstance(r, Held | QuotaExceeded)]
    if unexpected:
        raise unexpected[0]
    assert sum(isinstance(r, Held) for r in results) == 1
    assert sum(isinstance(r, QuotaExceeded) for r in results) == 9
    assert len(await w.runs(user)) == LIMIT


@scenario
async def test_one_students_runs_never_count_against_another(w: World) -> None:
    busy, busy_project = await w.student()
    await w.existing_runs(busy, busy_project, LIMIT, "succeeded")
    user, project = await w.student()
    assert await w.hold(user, project)


@needs_db
@pytest.mark.parametrize("status", ["queued", "running", "succeeded", "partial", "expired"])
def test_every_charged_status_counts(status: str) -> None:
    async def check(w: World) -> None:
        user, project = await w.student()
        await w.existing_runs(user, project, LIMIT, status)
        with pytest.raises(QuotaExceeded):
            await w.hold(user, project)

    run_scenario(check)


@scenario
async def test_failed_runs_are_free(w: World) -> None:
    user, project = await w.student()
    await w.existing_runs(user, project, LIMIT + 5, "failed")
    assert await w.hold(user, project)


@scenario
async def test_last_months_runs_do_not_count(w: World) -> None:
    user, project = await w.student()
    last_night = datetime(2026, 11, 1, 3, 59, tzinfo=UTC)  # 11:59 pm Oct 31 in New York
    await w.existing_runs(user, project, LIMIT, "succeeded", created=last_night)
    assert await w.hold(user, project)


@scenario
async def test_a_run_made_just_after_midnight_new_york_counts(w: World) -> None:
    user, project = await w.student()
    this_month = datetime(2026, 11, 1, 4, 0, tzinfo=UTC)  # midnight Nov 1 in New York
    await w.existing_runs(user, project, LIMIT, "succeeded", created=this_month)
    with pytest.raises(QuotaExceeded):
        await w.hold(user, project)


# --- the project -----------------------------------------------------------------------------


@scenario
async def test_a_project_over_the_plans_area_is_refused(w: World) -> None:
    user = await w.user()
    project = await w.project(user, area_m2=1_000_001)
    with pytest.raises(AreaExceedsPlan):
        await w.hold(user, project)
    assert await w.runs(user) == []


@scenario
async def test_a_project_exactly_at_the_plans_area_is_allowed(w: World) -> None:
    user = await w.user()
    assert await w.hold(user, await w.project(user, area_m2=1_000_000))


@scenario
async def test_someone_elses_project_is_not_found(w: World) -> None:
    _, theirs = await w.student()
    user = await w.user()
    with pytest.raises(ProjectNotFound):
        await w.hold(user, theirs)
    assert await w.runs(user) == []


@scenario
async def test_a_deleted_or_unknown_project_is_not_found(w: World) -> None:
    user, project = await w.student()
    await w.own.execute("UPDATE projects SET deleted_at = now() WHERE id = $1", project)
    for missing in (project, uuid.uuid4()):
        with pytest.raises(ProjectNotFound):
            await w.hold(user, missing)


# --- a refusal leaves nothing behind ---------------------------------------------------------


@scenario
async def test_a_refused_hold_writes_no_run_and_no_event(w: World) -> None:
    user, project = await w.student()
    await w.existing_runs(user, project, LIMIT, "succeeded")
    with pytest.raises(QuotaExceeded):
        await w.hold(user, project)
    assert len(await w.runs(user)) == LIMIT
    assert await w.events(user) == []


# --- idempotency (spec §5.3) -------------------------------------------------------------------


@scenario
async def test_the_same_key_and_body_returns_the_same_run(w: World) -> None:
    user, project = await w.student()
    first = await w.hold(user, project, idempotency_key="k1")
    again = await w.hold(user, project, idempotency_key="k1")
    assert again == Held(first.run_id, replayed=True)
    assert len(await w.runs(user)) == 1
    assert len(await w.events(user)) == 1  # the replay held nothing new


@scenario
async def test_the_same_key_with_a_different_body_is_a_conflict(w: World) -> None:
    user, project = await w.student()
    await w.hold(user, project, idempotency_key="k1", options_hash=HASH_A)
    with pytest.raises(IdempotencyConflict):
        await w.hold(user, project, idempotency_key="k1", options_hash=HASH_B)
    assert len(await w.runs(user)) == 1


@scenario
async def test_a_replay_is_answered_even_when_the_month_is_full(w: World) -> None:
    user, project = await w.student()
    await w.existing_runs(user, project, LIMIT - 1, "succeeded")
    first = await w.hold(user, project, idempotency_key="k1")  # spends the last credit
    assert await w.hold(user, project, idempotency_key="k1") == Held(first.run_id, replayed=True)


@scenario
async def test_ten_copies_of_one_request_make_one_run(w: World) -> None:
    user, project = await w.student()
    results = await asyncio.gather(
        *(w.hold(user, project, idempotency_key="k1") for _ in range(10))
    )
    assert len({r.run_id for r in results}) == 1
    assert sum(not r.replayed for r in results) == 1
    assert len(await w.runs(user)) == 1


@scenario
async def test_two_students_may_use_the_same_key(w: World) -> None:
    a, a_project = await w.student()
    b, b_project = await w.student()
    first = await w.hold(a, a_project, idempotency_key="k1")
    second = await w.hold(b, b_project, idempotency_key="k1")
    assert first.run_id != second.run_id and not second.replayed
