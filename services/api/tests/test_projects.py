"""Project route tests (spec §5.3, S2, S3) against the real database (`make test-db`)."""

import json
import os
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.skipif(
    os.environ.get("TEST_DB_ADDR") is None, reason="needs Postgres: run `make test-db`"
)

GOLDEN = Path(__file__).parents[3] / "packages/sitekit/tests/golden/washington-park"
ORIGIN = "https://app.test"

# Inside the golden snapshot's coverage: a block by Washington Park, and a lot inside it.
X, Y = -74.1716, 40.7445


def square(x: float, y: float, d: float) -> dict:
    ring = [[x - d, y - d], [x + d, y - d], [x + d, y + d], [x - d, y + d], [x - d, y - d]]
    return {"type": "Polygon", "coordinates": [ring]}


BOUNDARY = square(X, Y, 0.0008)  # about 135 m by 180 m
SITE = square(X, Y, 0.0002)


def create(client: TestClient, **changes):
    body = {"name": "Studio 5", "boundary": BOUNDARY} | changes
    return client.post("/projects", json=body)


# --- create, read, list, delete ----------------------------------------------------------------


def test_create_then_read_back(client: TestClient, sign_in) -> None:
    sign_in()
    created = create(client, name="  Studio 5 - Broad St  ", site=SITE)
    assert created.status_code == 201
    project = created.json()
    assert set(project) == {"id", "name", "area_km2", "boundary", "site", "created_at"}
    assert project["name"] == "Studio 5 - Broad St"  # trimmed
    assert project["area_km2"] == pytest.approx(0.0240, abs=0.002)
    assert project["boundary"]["type"] == "Polygon" and project["site"]["type"] == "Polygon"
    assert client.get(f"/projects/{project['id']}").json() == project


def test_what_is_stored_is_the_validated_polygon(client: TestClient, sign_in) -> None:
    sign_in()
    noisy = json.loads(json.dumps(BOUNDARY))
    noisy["coordinates"][0][1][0] += 1e-10  # below the 7-decimal rounding
    noisy["crs"] = {"evil": "<script>"}  # extra members are not carried along
    project = create(client, boundary=noisy).json()
    assert project["boundary"]["coordinates"] == create(client).json()["boundary"]["coordinates"]
    assert "script" not in json.dumps(project)


def test_list_shows_my_projects_newest_first(client: TestClient, sign_in) -> None:
    sign_in()
    first = create(client, name="first").json()["id"]
    second = create(client, name="second").json()["id"]
    assert [p["id"] for p in client.get("/projects").json()] == [second, first]


def test_delete_hides_the_project_but_keeps_the_row(client: TestClient, sign_in, query) -> None:
    sign_in()
    project = create(client).json()["id"]
    assert client.delete(f"/projects/{project}").status_code == 204
    assert client.get(f"/projects/{project}").status_code == 404
    assert client.get("/projects").json() == []
    assert client.delete(f"/projects/{project}").status_code == 404  # already gone
    (row,) = query("SELECT deleted_at FROM projects WHERE id = $1", uuid.UUID(project))
    assert row["deleted_at"] is not None


# --- S2: another student's project does not exist ----------------------------------------------


def test_another_students_project_is_404_everywhere(client: TestClient, sign_in, query) -> None:
    sign_in()
    theirs = create(client).json()["id"]
    sign_in()  # now someone else
    assert client.get(f"/projects/{theirs}").status_code == 404
    assert client.delete(f"/projects/{theirs}").status_code == 404
    assert client.get("/projects").json() == []
    # ...and the delete really did nothing.
    (row,) = query("SELECT deleted_at FROM projects WHERE id = $1", uuid.UUID(theirs))
    assert row["deleted_at"] is None


def test_a_missing_and_a_foreign_project_look_identical(client: TestClient, sign_in) -> None:
    sign_in()
    theirs = create(client).json()["id"]
    sign_in()
    foreign = client.get(f"/projects/{theirs}")
    missing = client.get(f"/projects/{uuid.uuid4()}")
    assert (foreign.status_code, foreign.json()) == (missing.status_code, missing.json())


@pytest.mark.parametrize("bad_id", ["not-a-uuid", "1", "'; DROP TABLE projects; --"])
def test_a_malformed_id_is_just_not_found(client: TestClient, sign_in, bad_id: str) -> None:
    sign_in()
    assert client.get(f"/projects/{bad_id}").status_code == 404


def test_the_owner_cannot_be_set_by_the_request(client: TestClient, sign_in) -> None:
    sign_in()
    response = create(client, user_id=str(uuid.uuid4()))
    assert response.status_code == 422  # unknown fields are refused, not ignored


# --- S1: no session, no projects ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/projects"),
        ("POST", "/projects"),
        ("GET", f"/projects/{uuid.uuid4()}"),
        ("DELETE", f"/projects/{uuid.uuid4()}"),
    ],
)
def test_every_project_route_needs_a_session(client: TestClient, method: str, path: str) -> None:
    response = client.request(method, path, json={"name": "x", "boundary": BOUNDARY})
    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"


# --- S3: polygons are validated, and the answer says what to fix -------------------------------

BOWTIE = {
    "type": "Polygon",
    "coordinates": [
        [[X - 0.001, Y - 0.001], [X + 0.001, Y + 0.001], [X + 0.001, Y - 0.001],
         [X - 0.001, Y + 0.001], [X - 0.001, Y - 0.001]]
    ],
}  # fmt: skip


@pytest.mark.parametrize(
    ("changes", "code", "says"),
    [
        ({"boundary": BOWTIE}, "self_intersection", "outline crosses itself"),
        ({"boundary": {"type": "Point", "coordinates": [X, Y]}}, "not_polygon", "outline"),
        ({"boundary": "POLYGON((0 0, 1 1, 1 0, 0 0))"}, "not_polygon", "outline"),
        ({"boundary": None}, "not_polygon", "outline"),
        ({"boundary": square(X, Y, 0.00005)}, "too_small", "too small"),
        ({"boundary": square(X, Y, 0.02)}, "too_large", "plan allows"),
        # Midtown Manhattan: outside Essex and Hudson counties.
        ({"boundary": square(-73.985, 40.75, 0.0008)}, "out_of_coverage", "outside the area"),
        ({"site": square(X + 0.002, Y, 0.0002)}, "site_outside_boundary", "site lot"),
        ({"site": BOWTIE}, "self_intersection", "site lot crosses itself"),
    ],
)
def test_a_bad_polygon_is_422_with_its_code(
    client: TestClient, sign_in, changes: dict, code: str, says: str
) -> None:
    sign_in()
    response = create(client, **changes)
    assert response.status_code == 422
    assert response.json()["code"] == code
    assert says in response.json()["message"]
    assert client.get("/projects").json() == []  # nothing was stored


def test_too_many_vertices_is_refused(client: TestClient, sign_in) -> None:
    sign_in()
    import math

    ring = [
        [X + 0.0008 * math.cos(2 * math.pi * i / 600), Y + 0.0008 * math.sin(2 * math.pi * i / 600)]
        for i in range(600)
    ]
    response = create(client, boundary={"type": "Polygon", "coordinates": [[*ring, ring[0]]]})
    assert (response.status_code, response.json()["code"]) == (422, "too_many_vertices")


@pytest.mark.parametrize("name", ["", "   ", "x" * 121, None, 5])
def test_a_bad_name_is_422(client: TestClient, sign_in, name) -> None:
    sign_in()
    response = create(client, name=name)
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"


def test_a_hostile_name_is_stored_as_plain_text(client: TestClient, sign_in) -> None:
    sign_in()
    name = "<script>alert(1)</script>'; DROP TABLE projects; --"
    project = create(client, name=name).json()
    assert client.get(f"/projects/{project['id']}").json()["name"] == name
    assert client.get(f"/projects/{project['id']}").headers["content-type"] == "application/json"


# --- the body cap (spec §5.3) ------------------------------------------------------------------


def test_a_body_over_64_kb_is_refused_before_any_work(client: TestClient, sign_in) -> None:
    sign_in()
    ring = [[X + i * 1e-7, Y + (i % 2) * 1e-4] for i in range(100_000)]  # the vertex bomb
    response = create(client, boundary={"type": "Polygon", "coordinates": [[*ring, ring[0]]]})
    assert response.status_code == 413
    assert response.json()["code"] == "body_too_large"


def test_a_body_that_hides_its_length_is_cut_off_too(client: TestClient, sign_in) -> None:
    sign_in()

    def chunks():
        for _ in range(100):
            yield b"x" * 1024

    response = client.post(
        "/projects", content=chunks(), headers={"content-type": "application/json"}
    )
    assert response.status_code == 413


def test_a_body_just_under_the_cap_is_read(client: TestClient, sign_in) -> None:
    sign_in()
    response = client.post(
        "/projects",
        content=b" " * 60_000 + json.dumps({"name": "padded", "boundary": BOUNDARY}).encode(),
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 201
