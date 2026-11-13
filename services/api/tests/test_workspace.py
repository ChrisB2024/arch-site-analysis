"""What the workspace shows beside the map: runs left this month (`GET /usage`) and where
a site can be drawn (`GET /coverage`), spec §5.2, §5.3. Needs `make test-db`."""

import os
import uuid
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from shapely.geometry import Point, shape

pytestmark = pytest.mark.skipif(
    os.environ.get("TEST_DB_ADDR") is None, reason="needs Postgres: run `make test-db`"
)

X, Y, D = -74.1716, 40.7445, 0.0008


def square(x: float, y: float, d: float = D) -> dict:
    ring = [[x - d, y - d], [x + d, y - d], [x + d, y + d], [x - d, y + d], [x - d, y - d]]
    return {"type": "Polygon", "coordinates": [ring]}


def a_run(client: TestClient) -> str:
    project_id = client.post("/projects", json={"name": "S", "boundary": square(X, Y)}).json()["id"]
    answer = client.post(
        f"/projects/{project_id}/runs",
        json={"formats": ["dxf"]},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert answer.status_code == 202
    return answer.json()["run_id"]


# --- usage -------------------------------------------------------------------------------------


def test_a_new_student_has_the_whole_month(client: TestClient, sign_in) -> None:
    sign_in()
    usage = client.get("/usage").json()
    assert (usage["runs_left"], usage["runs_limit"], usage["max_area_km2"]) == (10, 10, 1.0)
    end = datetime.fromisoformat(usage["period_end"])
    assert (end.day, end.hour, end.minute) == (1, 0, 0)  # midnight on the 1st, New York
    assert end.utcoffset().total_seconds() in (-4 * 3600, -5 * 3600)
    assert end > datetime.now(end.tzinfo)


def test_a_run_uses_a_credit_and_a_failed_one_gives_it_back(
    client: TestClient, sign_in, query
) -> None:
    sign_in()
    run_id = a_run(client)
    assert client.get("/usage").json()["runs_left"] == 9
    query(
        "UPDATE runs SET status = 'failed', error_code = 'timeout', finished_at = now() "
        "WHERE id = $1",
        uuid.UUID(run_id),
    )
    assert client.get("/usage").json()["runs_left"] == 10


def test_usage_needs_a_login(client: TestClient) -> None:
    assert client.get("/usage").status_code == 401


# --- where a site can be drawn -----------------------------------------------------------------


def test_the_data_area_is_published_and_holds_the_golden_site(client: TestClient, sign_in) -> None:
    sign_in()
    answer = client.get("/coverage")
    assert answer.status_code == 200
    body = answer.json()
    assert body["snapshot"] == "golden-washington-park@2026.11"
    area = shape(body["data_area"])
    assert area.geom_type in ("Polygon", "MultiPolygon")
    assert area.contains(Point(X, Y))
    assert not area.contains(Point(-74.25, 40.78))  # still Essex County, but no data there


def test_a_site_outside_the_data_area_is_refused_when_drawn(client: TestClient, sign_in) -> None:
    sign_in()
    answer = client.post("/projects", json={"name": "S", "boundary": square(-74.25, 40.78)})
    assert answer.status_code == 422
    assert answer.json()["code"] == "out_of_coverage"
    assert "outside the area we have data for" in answer.json()["message"]


def test_coverage_needs_a_login(client: TestClient) -> None:
    assert client.get("/coverage").status_code == 401
