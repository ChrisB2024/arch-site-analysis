"""Lot routes (spec §5.6, S1, S10) against the real database (`make test-db`)."""

import os
import uuid

import pytest
from fastapi.testclient import TestClient
from shapely.geometry import shape

pytestmark = pytest.mark.skipif(
    os.environ.get("TEST_DB_ADDR") is None, reason="needs Postgres: run `make test-db`"
)

FT = 0.3048
LOT_FIELDS = {"id", "address", "also", "place", "block", "lot", "area_m2", "outline"}
WARREN_132 = "0714_376_5"  # 132 Warren St, Newark: block 376, lot 5
WARREN_130 = "0714_376_6"  # its neighbour
BROAD_447 = "0714_31_7"  # 447 Broad St, which the tax records call 447 MAYOR GIBSON


def search(client: TestClient, q: str):
    return client.get("/lots/search", params={"q": q})


def outline(client: TestClient, lot_ids: list[str], context_m: float = 500 * FT):
    return client.post("/lots/outline", json={"lot_ids": lot_ids, "context_m": context_m})


# --- S1: every lot route needs a login ----------------------------------------------------


def test_lot_routes_need_a_login(client: TestClient) -> None:
    assert search(client, "132 warren st").status_code == 401
    assert client.get("/lots", params={"bbox": "-74.18,40.74,-74.17,40.75"}).status_code == 401
    assert outline(client, [WARREN_132]).status_code == 401


# --- search -------------------------------------------------------------------------------


def test_an_address_finds_its_lot(client: TestClient, sign_in) -> None:
    sign_in()
    answer = search(client, "132 Warren Street, Newark, NJ 07102")
    assert answer.status_code == 200
    lots = answer.json()["lots"]
    assert lots[0]["id"] == WARREN_132
    assert {k: lots[0][k] for k in ("address", "also", "place", "block", "lot")} == {
        "address": "132 Warren St",
        "also": None,
        "place": "Newark City",
        "block": "376",
        "lot": "5",
    }
    assert shape(lots[0]["outline"]).geom_type == "Polygon"
    assert len(lots) <= 8


def test_a_renamed_street_is_found_by_its_map_name(client: TestClient, sign_in) -> None:
    sign_in()
    (lot, *_) = search(client, "447 broad st").json()["lots"]
    assert (lot["id"], lot["address"], lot["also"]) == (
        BROAD_447,
        "447 Mayor Gibson",
        "Broad Street",
    )


def test_a_lot_tells_a_student_only_where_it_is(client: TestClient, sign_in) -> None:
    """Spec S10: no value, sale, owner or use from the tax record ever leaves the API."""
    sign_in()
    for q in ("132 warren st", "james", "447 broad"):
        for lot in search(client, q).json()["lots"]:
            assert set(lot) == LOT_FIELDS
    view = client.get("/lots", params={"bbox": "-74.1790,40.7405,-74.1770,40.7420"}).json()
    assert view["lots"] and all(set(lot) == LOT_FIELDS for lot in view["lots"])


@pytest.mark.parametrize("q", ["", "zzzz", "newark nj"])
def test_a_search_with_no_address_finds_nothing(client: TestClient, sign_in, q: str) -> None:
    sign_in()
    assert search(client, q).json() == {"lots": []}


def test_an_overlong_search_is_refused(client: TestClient, sign_in) -> None:
    sign_in()
    assert search(client, "x" * 201).status_code == 422


# --- the map view ---------------------------------------------------------------------------


def test_the_lots_in_a_map_view(client: TestClient, sign_in) -> None:
    sign_in()
    answer = client.get("/lots", params={"bbox": "-74.1790,40.7405,-74.1770,40.7420"})
    assert answer.status_code == 200
    body = answer.json()
    assert body["truncated"] is False
    ids = [lot["id"] for lot in body["lots"]]
    assert WARREN_132 in ids and ids == sorted(ids)
    far = client.get("/lots", params={"bbox": "-73.0,40.0,-72.9,40.1"}).json()
    assert far == {"lots": [], "truncated": False}


@pytest.mark.parametrize(
    "bbox",
    [
        "",
        "1,2,3",
        "a,b,c,d",
        "nan,40,-74,41",
        "-74,40,inf,41",
        "-74,41,-75,40",  # west of east, south of north: backwards
        "-200,40,-74,41",
        "-74,-95,-73,41",
        "-74,40,-74,41",  # no width
    ],
)
def test_a_bad_map_view_is_refused(client: TestClient, sign_in, bbox: str) -> None:
    sign_in()
    answer = client.get("/lots", params={"bbox": bbox})
    assert answer.status_code == 422
    assert answer.json()["code"] == "bad_bbox"


# --- site and analysis area -----------------------------------------------------------------


def test_a_picked_lot_becomes_a_site_and_saves_as_a_project(client: TestClient, sign_in) -> None:
    sign_in()
    answer = outline(client, [WARREN_132], 250 * FT)
    assert answer.status_code == 200
    proposal = answer.json()
    site, boundary = shape(proposal["site"]), shape(proposal["boundary"])
    assert boundary.contains(site)
    assert proposal["site_area_m2"] == pytest.approx(258.6, abs=0.2)
    assert 20_000 < proposal["boundary_area_m2"] < 60_000
    # The proposal saves as it is: the project's own validation accepts it unchanged.
    saved = client.post(
        "/projects",
        json={"name": "132 Warren St", "boundary": proposal["boundary"], "site": proposal["site"]},
    )
    assert saved.status_code == 201
    project = saved.json()
    assert shape(project["site"]).equals(site)
    assert shape(project["boundary"]).equals(boundary)


def test_neighbouring_lots_merge(client: TestClient, sign_in) -> None:
    sign_in()
    one = outline(client, [WARREN_132]).json()
    two = outline(client, [WARREN_130, WARREN_132]).json()
    assert two["site_area_m2"] > one["site_area_m2"]
    assert two == outline(client, [WARREN_132, WARREN_130, WARREN_132]).json()


@pytest.mark.parametrize(
    ("lot_ids", "code"),
    [
        (["no-such-lot"], "unknown_lot"),
        ([WARREN_132, BROAD_447], "lots_not_adjacent"),
    ],
)
def test_lots_that_cannot_be_a_site_are_refused_with_a_reason(
    client: TestClient, sign_in, lot_ids: list[str], code: str
) -> None:
    sign_in()
    answer = outline(client, lot_ids)
    assert answer.status_code == 422
    assert answer.json()["code"] == code
    assert answer.json()["message"]


@pytest.mark.parametrize(
    "body",
    [
        {"lot_ids": [], "context_m": 150},
        {"lot_ids": [WARREN_132], "context_m": 10},
        {"lot_ids": [WARREN_132], "context_m": 501},
        {"lot_ids": [WARREN_132]},
        {"lot_ids": ["../../etc/passwd"], "context_m": 150},
        {"lot_ids": [WARREN_132] * 101, "context_m": 150},
        {"lot_ids": [WARREN_132], "context_m": 150, "site": "anything"},
    ],
)
def test_a_malformed_request_is_422(client: TestClient, sign_in, body: dict) -> None:
    sign_in()
    assert client.post("/lots/outline", json=body).status_code == 422


def test_an_area_over_the_students_plan_is_too_large(client: TestClient, sign_in, query) -> None:
    email = sign_in()
    plan_id = 1000 + uuid.uuid4().int % 1_000_000
    query(
        "INSERT INTO plans (id, name, runs_per_month, max_area_m2) VALUES ($1, $2, 10, 50000)",
        plan_id,
        f"small-{plan_id}",
    )
    query("UPDATE users SET plan_id = $1 WHERE email = $2", plan_id, email)
    answer = outline(client, [WARREN_132], 500 * FT)
    assert (answer.status_code, answer.json()["code"]) == (422, "too_large")
    assert outline(client, [WARREN_132], 250 * FT).status_code == 200
