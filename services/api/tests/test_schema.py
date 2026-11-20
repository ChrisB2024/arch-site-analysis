"""Schema tests (spec §4.2, §6.1, §10.3): the database itself refuses the impossible states.

These need the real Postgres from the compose stack, so they are skipped unless
TEST_DB_ADDR is set. `make test-db` starts the database, migrates it and runs them.
Every test runs in a transaction that is rolled back, so they leave nothing behind.
"""

import json
import os
import uuid
from collections.abc import AsyncIterator

import asyncpg
import pytest

ADDR = os.environ.get("TEST_DB_ADDR")
pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(ADDR is None, reason="needs Postgres: run `make test-db`"),
]


def ring(points: list[tuple[float, float]]) -> str:
    return "POLYGON((" + ", ".join(f"{x} {y}" for x, y in [*points, points[0]]) + "))"


# A 200 m square in downtown Newark, and a 50 m lot inside it.
BOUNDARY = ring([(-74.172, 40.743), (-74.170, 40.743), (-74.170, 40.745), (-74.172, 40.745)])
SITE = ring([(-74.1715, 40.7435), (-74.171, 40.7435), (-74.171, 40.744), (-74.1715, 40.744)])
SHA = "a" * 64


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def connect(role: str) -> asyncpg.Connection:
    host, port = ADDR.rsplit(":", 1)
    password = os.environ[f"{role.upper()}_DB_PASSWORD"]
    return await asyncpg.connect(
        host=host, port=int(port), user=role, password=password, database="archimap"
    )


@pytest.fixture
async def db() -> AsyncIterator[asyncpg.Connection]:
    """A connection as the schema owner, inside a transaction that is always rolled back."""
    conn = await connect("migrator")
    tx = conn.transaction()
    await tx.start()
    try:
        yield conn
    finally:
        await tx.rollback()
        await conn.close()


async def refused(conn: asyncpg.Connection, constraint: str, sql: str, *args) -> None:
    """Assert `sql` is rejected by exactly `constraint`, leaving the transaction usable."""
    with pytest.raises(asyncpg.IntegrityConstraintViolationError) as info:
        async with conn.transaction():
            await conn.execute(sql, *args)
    assert info.value.constraint_name == constraint


async def a_user(conn: asyncpg.Connection) -> uuid.UUID:
    return await conn.fetchval(
        "INSERT INTO users (email, hashed_password) VALUES ($1, 'x') RETURNING id",
        f"{uuid.uuid4()}@example.test",
    )


async def a_project(conn: asyncpg.Connection, user: uuid.UUID, boundary: str = BOUNDARY, site=None):
    return await conn.fetchval(
        "INSERT INTO projects (user_id, name, area_m2, boundary, site) "
        "VALUES ($1, 'Studio', 37000, ST_GeomFromText($2, 4326), ST_GeomFromText($3, 4326)) "
        "RETURNING id",
        user,
        boundary,
        site,
    )


RUN = (
    "INSERT INTO runs (project_id, user_id, options, options_hash, snapshot, idempotency_key, "
    "status, missing, error_code, finished_at, attempt) "
    "VALUES ($1, $2, '{}', $3, 'golden@2026.11', $4, $5, $6::jsonb, $7, $8, $9) RETURNING id"
)


async def a_run(
    conn: asyncpg.Connection,
    project: uuid.UUID,
    user: uuid.UUID,
    status: str = "queued",
    *,
    missing: tuple[str, ...] = (),
    error_code: str | None = None,
    finished: bool | None = None,
    attempt: int = 0,
    key: str | None = None,
) -> uuid.UUID:
    if finished is None:
        finished = status in {"succeeded", "partial", "failed", "expired"}
    return await conn.fetchval(
        RUN.replace("$8", "CASE WHEN $8 THEN now() END"),
        project,
        user,
        SHA,
        key or str(uuid.uuid4()),
        status,
        json.dumps(list(missing)),
        error_code,
        finished,
        attempt,
    )


@pytest.fixture
async def owned(db: asyncpg.Connection) -> tuple[uuid.UUID, uuid.UUID]:
    user = await a_user(db)
    return user, await a_project(db, user)


# --- runs: the states that must never exist (spec §4.2) -----------------------------------------


@pytest.mark.parametrize(
    ("status", "kwargs"),
    [
        ("queued", {}),
        ("running", {"attempt": 1}),
        ("succeeded", {}),
        ("partial", {"missing": ("parcels",)}),
        ("failed", {"error_code": "data_unavailable"}),
        ("expired", {}),
        ("expired", {"missing": ("parcels",)}),  # was partial: keeps its list (§16-23)
    ],
)
async def test_every_real_run_state_is_accepted(db, owned, status: str, kwargs: dict) -> None:
    user, project = owned
    assert await a_run(db, project, user, status, **kwargs)


@pytest.mark.parametrize(
    ("constraint", "status", "kwargs"),
    [
        ("partial_iff_missing", "partial", {}),
        ("partial_iff_missing", "succeeded", {"missing": ("parcels",)}),
        ("partial_iff_missing", "queued", {"missing": ("parcels",)}),
        ("failed_iff_error_code", "failed", {}),
        ("failed_iff_error_code", "succeeded", {"error_code": "write_failed"}),
        ("final_has_finished_at", "succeeded", {"finished": False}),
        ("final_has_finished_at", "expired", {"finished": False}),
        ("attempt_in_range", "running", {"attempt": 4}),
        ("attempt_in_range", "queued", {"attempt": -1}),
    ],
)
async def test_impossible_run_states_are_refused(
    db, owned, constraint: str, status: str, kwargs: dict
) -> None:
    user, project = owned
    with pytest.raises(asyncpg.CheckViolationError) as info:
        async with db.transaction():
            await a_run(db, project, user, status, **kwargs)
    assert info.value.constraint_name == constraint


async def test_missing_must_be_a_list(db, owned) -> None:
    user, project = owned
    run = await a_run(db, project, user)
    await refused(
        db, "missing_is_a_list", "UPDATE runs SET missing = '{\"a\": 1}' WHERE id = $1", run
    )


async def test_a_run_cannot_belong_to_someone_elses_project(db, owned) -> None:
    _, project = owned
    stranger = await a_user(db)
    with pytest.raises(asyncpg.ForeignKeyViolationError) as info:
        async with db.transaction():
            await a_run(db, project, stranger)
    assert info.value.constraint_name == "owner_is_project_owner"


async def test_an_idempotency_key_makes_one_run_per_user(db, owned) -> None:
    user, project = owned
    await a_run(db, project, user, key="k1")
    with pytest.raises(asyncpg.UniqueViolationError) as info:
        async with db.transaction():
            await a_run(db, project, user, key="k1")
    assert info.value.constraint_name == "one_run_per_idempotency_key"
    # Another student may use the same key.
    other = await a_user(db)
    assert await a_run(db, await a_project(db, other), other, key="k1")


# --- projects: the last line behind M1 ----------------------------------------------------------


async def test_a_good_project_with_a_site_is_accepted(db) -> None:
    assert await a_project(db, await a_user(db), BOUNDARY, SITE)


@pytest.mark.parametrize(
    ("constraint", "boundary", "site"),
    [
        (
            "boundary_valid",  # a bowtie
            ring([(-74.172, 40.743), (-74.170, 40.745), (-74.170, 40.743), (-74.172, 40.745)]),
            None,
        ),
        (
            "boundary_vertex_cap",  # 600 points on a 100 m circle
            "CIRCLE",
            None,
        ),
        (
            "boundary_no_holes",
            BOUNDARY[:-1] + ", " + SITE.removeprefix("POLYGON("),
            None,
        ),
        (
            "boundary_area_ceiling",  # about 4.2 km by 5.5 km
            ring([(-74.20, 40.72), (-74.15, 40.72), (-74.15, 40.77), (-74.20, 40.77)]),
            None,
        ),
        (
            "site_within_boundary",  # the lot shifted outside
            BOUNDARY,
            ring([(-74.169, 40.7435), (-74.168, 40.7435), (-74.168, 40.744), (-74.169, 40.744)]),
        ),
    ],
)
async def test_bad_project_geometry_is_refused(db, constraint: str, boundary: str, site) -> None:
    user = await a_user(db)
    if boundary == "CIRCLE":
        boundary = await db.fetchval(
            "SELECT ST_AsText(ST_Buffer(ST_GeomFromText('POINT(-74.171 40.744)', 4326), 0.001, 150))"  # noqa: E501
        )
    with pytest.raises(asyncpg.CheckViolationError) as info:
        async with db.transaction():
            await a_project(db, user, boundary, site)
    assert info.value.constraint_name == constraint


# --- artifacts: storage keys come from ids only -------------------------------------------------

ARTIFACT = (
    "INSERT INTO artifacts (id, run_id, kind, storage_key, bytes, sha256) "
    "VALUES ($1, $2, $3, $4, 1024, $5)"
)


async def test_a_storage_key_built_from_ids_is_accepted(db, owned) -> None:
    user, project = owned
    run, artifact = await a_run(db, project, user, "succeeded"), uuid.uuid4()
    await db.execute(ARTIFACT, artifact, run, "3dm", f"runs/{run}/{artifact}.3dm", SHA)


@pytest.mark.parametrize(
    "key",
    [
        "runs/{run}/../../etc/passwd",
        "runs/{run}/{artifact}.dxf",  # the kind doesn't match
        "runs/{other}/{artifact}.3dm",  # another run's folder
        "runs/{run}/Studio 5.3dm",  # a name instead of an id
    ],
)
async def test_any_other_storage_key_is_refused(db, owned, key: str) -> None:
    user, project = owned
    run, artifact = await a_run(db, project, user, "succeeded"), uuid.uuid4()
    key = key.format(run=run, artifact=artifact, other=uuid.uuid4())
    await refused(db, "storage_key_from_ids", ARTIFACT, artifact, run, "3dm", key, SHA)


# --- artifacts: each file says which layer it is (Phase 3) ------------------------------------

LAYERED = (
    "INSERT INTO artifacts (id, run_id, layer, kind, storage_key, bytes, sha256) "
    "VALUES ($1, $2, $3, $4, $5, 1024, $6)"
)


async def test_a_run_has_its_site_base_and_a_sheet_per_diagram_and_format(db, owned) -> None:
    user, project = owned
    run = await a_run(db, project, user, "succeeded")
    for layer, kind in [
        ("site_base", "dxf"),
        ("site_base", "3dm"),
        ("solid_void", "pdf"),
        ("solid_void", "svg"),
        ("climate", "pdf"),  # the same format for another diagram
    ]:
        artifact = uuid.uuid4()
        await db.execute(LAYERED, artifact, run, layer, kind, f"runs/{run}/{artifact}.{kind}", SHA)


async def test_a_file_written_before_sheets_is_site_base(db, owned) -> None:
    user, project = owned
    run, artifact = await a_run(db, project, user, "succeeded"), uuid.uuid4()
    await db.execute(ARTIFACT, artifact, run, "dxf", f"runs/{run}/{artifact}.dxf", SHA)
    assert await db.fetchval("SELECT layer FROM artifacts WHERE id = $1", artifact) == "site_base"


@pytest.mark.parametrize(
    ("layer", "kind", "constraint"),
    [
        ("site_base", "pdf", "site_base_iff_cad"),  # a sheet of no diagram
        ("solid_void", "3dm", "site_base_iff_cad"),  # a CAD file filed as a diagram
        ("../solid_void", "pdf", "layer_is_a_name"),
        ("Solid_Void", "pdf", "layer_is_a_name"),
        ("", "pdf", "layer_is_a_name"),
    ],
)
async def test_a_file_under_the_wrong_layer_is_refused(
    db, owned, layer: str, kind: str, constraint: str
) -> None:
    user, project = owned
    run, artifact = await a_run(db, project, user, "succeeded"), uuid.uuid4()
    key = f"runs/{run}/{artifact}.{kind}"
    await refused(db, constraint, LAYERED, artifact, run, layer, kind, key, SHA)


async def test_one_file_per_layer_and_kind(db, owned) -> None:
    user, project = owned
    run = await a_run(db, project, user, "succeeded")
    first, second = uuid.uuid4(), uuid.uuid4()
    await db.execute(LAYERED, first, run, "solid_void", "pdf", f"runs/{run}/{first}.pdf", SHA)
    with pytest.raises(asyncpg.UniqueViolationError) as info:
        async with db.transaction():
            await db.execute(
                LAYERED, second, run, "solid_void", "pdf", f"runs/{run}/{second}.pdf", SHA
            )
    assert info.value.constraint_name == "one_file_per_layer_and_kind"


# --- roles: least privilege (spec §10.3) --------------------------------------------------------

DENIED = [
    ("app_api", "UPDATE usage_events SET kind = 'run_released'"),
    ("app_api", "DELETE FROM usage_events"),
    ("app_api", "SELECT * FROM usage_events"),
    (
        "app_api",
        "INSERT INTO artifacts (run_id, kind, storage_key, bytes, sha256) "
        "VALUES (gen_random_uuid(), 'dxf', 'x', 1, 'x')",
    ),
    ("app_api", "UPDATE runs SET status = 'succeeded'"),
    ("app_api", "DELETE FROM runs"),
    ("app_api", "DELETE FROM projects"),
    ("app_api", "UPDATE plans SET runs_per_month = 1000"),
    ("app_api", "CREATE TABLE loot (x int)"),
    ("app_api", "DROP TABLE runs"),
    ("app_worker", "SELECT * FROM users"),
    ("app_worker", "SELECT * FROM plans"),
    ("app_worker", "UPDATE runs SET user_id = gen_random_uuid()"),
    ("app_worker", "UPDATE runs SET options = '{}'"),
    ("app_worker", "UPDATE runs SET snapshot = 'other'"),
    (
        "app_worker",
        "INSERT INTO runs (project_id, user_id, options, options_hash, snapshot, "
        "idempotency_key) VALUES (gen_random_uuid(), gen_random_uuid(), '{}', 'x', 'x', 'x')",
    ),
    ("app_worker", "UPDATE projects SET name = 'x'"),
    ("app_worker", "SELECT sha256 FROM artifacts"),  # expiry reads storage keys only
    ("app_worker", "UPDATE artifacts SET bytes = 1"),
    ("app_worker", "DELETE FROM run_sources"),
    ("app_worker", "UPDATE usage_events SET kind = 'run_released'"),
    ("app_worker", "CREATE TABLE loot (x int)"),
]

ALLOWED = [
    ("app_api", "SELECT count(*) FROM runs"),
    ("app_api", "SELECT 1 FROM users FOR UPDATE"),
    ("app_api", "SELECT * FROM artifacts"),
    ("app_api", "SELECT * FROM plans"),
    ("app_api", "INSERT INTO usage_events (kind) VALUES ('run_held')"),
    ("app_worker", "SELECT * FROM runs"),
    ("app_worker", "SELECT * FROM projects"),
    ("app_worker", "UPDATE runs SET heartbeat_at = now() WHERE false"),
    ("app_worker", "UPDATE runs SET status = 'running', attempt = attempt + 1 WHERE false"),
    ("app_worker", "INSERT INTO usage_events (kind) VALUES ('run_charged')"),
    # Expiry (spec §4.1): read an expired run's storage keys, then delete its artifacts.
    ("app_worker", "SELECT run_id, storage_key FROM artifacts WHERE false"),
    ("app_worker", "DELETE FROM artifacts WHERE false"),
]


@pytest.mark.parametrize(("role", "sql"), DENIED)
async def test_a_role_cannot_do_what_it_was_not_granted(role: str, sql: str) -> None:
    conn = await connect(role)
    try:
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            async with conn.transaction():
                await conn.execute(sql)
    finally:
        await conn.close()


@pytest.mark.parametrize(("role", "sql"), ALLOWED)
async def test_a_role_can_do_its_job(role: str, sql: str) -> None:
    conn = await connect(role)
    tx = conn.transaction()
    await tx.start()
    try:
        await conn.execute(sql)
    finally:
        await tx.rollback()
        await conn.close()
