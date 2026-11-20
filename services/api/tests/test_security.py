"""The spec §12 security suite, swept over every route of the real app, so a route added
later is checked without anyone remembering to (S1, S2, §10.1). Needs `make test-db`.

The narrower cases live beside the code they guard, and §12 lists where: body cap and
polygon bombs (test_projects, sitekit test_geometry), CSRF Origin and forged tokens
(test_auth), rate limits and the proxy secret (test_edge).
"""

import os
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from fastapi_users.jwt import decode_jwt, generate_jwt
from fastapi_users.manager import RESET_PASSWORD_TOKEN_AUDIENCE, VERIFY_USER_TOKEN_AUDIENCE

pytestmark = pytest.mark.skipif(
    os.environ.get("TEST_DB_ADDR") is None, reason="needs Postgres: run `make test-db`"
)

SECRET = "t" * 32  # the test settings' auth_secret (conftest)
PASSWORD = "correct horse battery"
X, Y, D = -74.1716, 40.7445, 0.0008
BOUNDARY = {
    "type": "Polygon",
    "coordinates": [
        [[X - D, Y - D], [X + D, Y - D], [X + D, Y + D], [X - D, Y + D], [X - D, Y - D]]
    ],
}

# Reachable without a session: the host's health checks and the ways into an account.
PUBLIC = {
    ("GET", "/health"),
    ("GET", "/health/ready"),
    ("POST", "/auth/register"),
    ("POST", "/auth/login"),
    ("POST", "/auth/forgot-password"),
    ("POST", "/auth/reset-password"),
    ("POST", "/auth/request-verify-token"),
    ("POST", "/auth/verify"),
}

# Every route that names a student's project or run, with a request it would accept from
# the owner. A new route with an id in its path fails `test_every_route_with_an_id_is_here`
# until it is added, so it can't skip the 404 check.
OWNED = {
    ("GET", "/projects/{project_id}"): {},
    ("DELETE", "/projects/{project_id}"): {},
    ("GET", "/projects/{project_id}/runs"): {},
    ("POST", "/projects/{project_id}/runs"): {"json": {"formats": ["dxf"]}},
    ("GET", "/runs/{run_id}"): {},
    ("GET", "/runs/{run_id}/files/{kind}"): {},
    ("GET", "/runs/{run_id}/files/{layer}/{kind}"): {},
    ("POST", "/runs/{run_id}/retry"): {},
}


HTTP_METHODS = {"get", "put", "post", "delete", "patch"}


def routes(client: TestClient) -> set[tuple[str, str]]:
    """Every route as (method, path), from the app's own OpenAPI schema: FastAPI's public
    account of its route table, included routers and all. The URL that would serve it
    stays off (S1); building it in-process is fine."""
    return {
        (method.upper(), path)
        for path, operations in client.app.openapi()["paths"].items()
        for method in operations
        if method in HTTP_METHODS
    }


def test_no_route_can_hide_from_the_sweep() -> None:
    """A route left out of the schema would escape every check below."""
    source = Path(__file__).parents[1] / "src" / "api"
    assert [p.name for p in source.rglob("*.py") if "include_in_schema" in p.read_text()] == []


def fill(path: str, project_id=None, run_id=None) -> str:
    sheet = "{layer}" in path  # a diagram's sheet, else a site base file
    return path.format(
        project_id=project_id or uuid.uuid4(),
        run_id=run_id or uuid.uuid4(),
        layer="solid_void",
        kind="svg" if sheet else "dxf",
    )


def a_key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


# --- unauthenticated → 401 everywhere but the public routes ------------------------------------


def test_the_public_routes_are_exactly_these(client: TestClient) -> None:
    assert routes(client) >= PUBLIC  # no stale entry quietly widening the list


def test_every_other_route_needs_a_session(client: TestClient) -> None:
    guarded = sorted(routes(client) - PUBLIC)
    assert len(guarded) >= 15  # the sweep really found the app's routes
    for method, path in guarded:
        answer = client.request(method, fill(path), json={}, headers=a_key())
        assert (method, path, answer.status_code) == (method, path, 401)
        assert answer.json()["code"] == "unauthenticated"


# --- another student's things → 404 on every route, identical to things that don't exist ---


def test_every_route_with_an_id_is_here(client: TestClient) -> None:
    assert {route for route in routes(client) if "{" in route[1]} == set(OWNED)


def test_another_students_things_are_404_on_every_route(
    client: TestClient, sign_in, query, files
) -> None:
    sign_in()  # the owner
    created = client.post("/projects", json={"name": "Mine", "boundary": BOUNDARY})
    project_id = created.json()["id"]
    done, failed = (
        client.post(
            f"/projects/{project_id}/runs", json={"formats": ["dxf"]}, headers=a_key()
        ).json()["run_id"]
        for _ in range(2)
    )
    finish(query, files, done)
    query(
        "UPDATE runs SET status = 'failed', error_code = 'internal_error', finished_at = now() "
        "WHERE id = $1",
        uuid.UUID(failed),
    )

    sign_in()  # someone else
    for (method, path), extra in OWNED.items():
        run_id = failed if path.endswith("/retry") else done  # each the owner could use
        theirs = client.request(method, fill(path, project_id, run_id), headers=a_key(), **extra)
        nobodys = client.request(method, fill(path), headers=a_key(), **extra)
        assert (method, path, theirs.status_code) == (method, path, 404)
        assert theirs.json() == nobodys.json()  # nothing says the id exists

    # And none of it touched the owner's things.
    (row,) = query(
        "SELECT p.deleted_at, count(r.id) AS runs FROM projects p "
        "LEFT JOIN runs r ON r.project_id = p.id WHERE p.id = $1 GROUP BY p.deleted_at",
        uuid.UUID(project_id),
    )
    assert (row["deleted_at"], row["runs"]) == (None, 2)


def finish(query, files, run_id: str) -> None:
    """Make the run look finished, with a DXF and a solid-void SVG stored."""
    query(
        "UPDATE runs SET status = 'succeeded', progress = 100, finished_at = now() WHERE id = $1",
        uuid.UUID(run_id),
    )
    for layer, kind, data in (
        ("site_base", "dxf", b"0\nSECTION\n"),
        ("solid_void", "svg", b"<svg/>"),
    ):
        artifact = uuid.uuid4()
        key = f"runs/{run_id}/{artifact}.{kind}"
        files.files[key] = data
        query(
            "INSERT INTO artifacts (id, run_id, layer, kind, storage_key, bytes, sha256) "
            "VALUES ($1, $2, $3, $4::artifact_kind, $5, $6, $7)",
            artifact,
            uuid.UUID(run_id),
            layer,
            kind,
            key,
            len(data),
            "a" * 64,
        )


# --- expired links are refused (S2) ------------------------------------------------------------


def expired(token: str, audience: str) -> str:
    """The same token, signed the same way, but past its lifetime."""
    data = decode_jwt(token, SECRET, [audience])
    data.pop("exp")
    return generate_jwt(data, SECRET, lifetime_seconds=-60)


def test_an_expired_verification_link_is_refused(client: TestClient, outbox) -> None:
    email = f"{uuid.uuid4().hex}@example.com"
    assert client.post("/auth/register", json={"email": email, "password": PASSWORD}).is_success
    token = outbox.token("verify")
    late = client.post("/auth/verify", json={"token": expired(token, VERIFY_USER_TOKEN_AUDIENCE)})
    assert late.status_code == 400
    assert client.post("/auth/verify", json={"token": token}).status_code == 200  # in time


def test_an_expired_reset_link_is_refused(client: TestClient, outbox, sign_in) -> None:
    email = sign_in()
    assert client.post("/auth/forgot-password", json={"email": email}).status_code == 202
    late = expired(outbox.token("reset"), RESET_PASSWORD_TOKEN_AUDIENCE)
    answer = client.post("/auth/reset-password", json={"token": late, "password": "x" * 20})
    assert answer.status_code == 400
    client.cookies.clear()
    login = client.post("/auth/login", data={"username": email, "password": PASSWORD})
    assert login.status_code == 204  # the password didn't change
