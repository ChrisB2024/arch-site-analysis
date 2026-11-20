"""Run route tests (spec §5.3, §4.1, S2) against the real database (`make test-db`)."""

import json
import os
import uuid

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.skipif(
    os.environ.get("TEST_DB_ADDR") is None, reason="needs Postgres: run `make test-db`"
)

X, Y, D = -74.1716, 40.7445, 0.0008
BOUNDARY = {
    "type": "Polygon",
    "coordinates": [
        [[X - D, Y - D], [X + D, Y - D], [X + D, Y + D], [X - D, Y + D], [X - D, Y - D]]
    ],
}
BODY = {"formats": ["dxf", "3dm"], "unit": "ft"}


def project(client: TestClient) -> str:
    created = client.post("/projects", json={"name": "Studio 5", "boundary": BOUNDARY})
    assert created.status_code == 201
    return created.json()["id"]


def submit(client: TestClient, project_id: str, key: str | None = None, **changes):
    headers = {"Idempotency-Key": key or str(uuid.uuid4())}
    return client.post(f"/projects/{project_id}/runs", json=BODY | changes, headers=headers)


def run_row(query, run_id: str):
    (row,) = query("SELECT * FROM runs WHERE id = $1", uuid.UUID(run_id))
    return row


def fail(query, run_id: str) -> None:
    query(
        "UPDATE runs SET status = 'failed', error_code = 'write_failed', finished_at = now() "
        "WHERE id = $1",
        uuid.UUID(run_id),
    )


# --- submit ------------------------------------------------------------------------------------


def test_submit_queues_a_run_and_it_can_be_read_back(client: TestClient, sign_in, query) -> None:
    sign_in()
    answer = submit(client, project(client))
    assert answer.status_code == 202
    run_id = answer.json()["run_id"]
    row = run_row(query, run_id)
    assert (row["status"], row["attempt"], row["retry_of"]) == ("queued", 0, None)
    assert row["snapshot"] == "golden-washington-park@2026.11"
    run = client.get(f"/runs/{run_id}").json()
    assert run.pop("created_at").startswith(str(row["created_at"].year))
    assert run == {
        "id": run_id,
        "status": "queued",
        "progress": 0,
        "layers": ["site_base"],
        "formats": ["3dm", "dxf"],
        "unit": "ft",
        "style": None,
        "missing": [],
        "error_code": None,
        "artifacts": [],
        "sources": [],
    }


def test_options_are_stored_in_one_canonical_form(client: TestClient, sign_in, query) -> None:
    sign_in()
    answer = submit(client, project(client), formats=["dxf", "3dm", "dxf"], unit="m")
    stored = json.loads(run_row(query, answer.json()["run_id"])["options"])
    assert stored == {"layers": ["site_base"], "formats": ["3dm", "dxf"], "unit": "m"}


@pytest.mark.parametrize(
    "changes",
    [
        {"formats": []},
        {"formats": ["exe"]},
        {"formats": ["svg"]},  # a sheet of no diagram
        {"layers": ["solid_void"]},  # a diagram with no sheet format
        {"layers": ["climate"]},  # not built yet
        {"unit": "furlong"},
        {"style": "ink"},  # not a preset
        {"area_m2": 1},  # unknown fields are refused, not ignored
    ],
)
def test_a_bad_body_is_422_and_makes_no_run(client: TestClient, sign_in, query, changes) -> None:
    email = sign_in()
    assert submit(client, project(client), **changes).status_code == 422
    assert (
        query("SELECT 1 FROM runs r JOIN users u ON u.id = r.user_id WHERE u.email = $1", email)
        == []
    )


DIAGRAM = {"layers": ["solid_void"], "formats": ["pdf", "dxf"]}


def test_a_diagram_run_is_queued_with_its_style(client: TestClient, sign_in, query) -> None:
    sign_in()
    answer = submit(client, project(client), **DIAGRAM)
    assert answer.status_code == 202
    run_id = answer.json()["run_id"]
    stored = json.loads(run_row(query, run_id)["options"])
    assert stored == {
        "layers": ["site_base", "solid_void"],
        "formats": ["dxf", "pdf"],
        "unit": "ft",
        "style": "plain",
    }
    run = client.get(f"/runs/{run_id}").json()
    assert (run["layers"], run["style"]) == (["site_base", "solid_void"], "plain")


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"formats": ["svg", "png"]}, "pick a diagram"),
        ({"layers": ["solid_void"], "formats": ["3dm"]}, "pick SVG, PNG or PDF"),
    ],
)
def test_options_the_pipeline_refuses_say_what_to_fix(
    client: TestClient, sign_in, changes, says
) -> None:
    sign_in()
    answer = submit(client, project(client), **changes)
    assert (answer.status_code, answer.json()["code"]) == (422, "invalid_options")
    assert says in answer.json()["message"]


def test_a_style_without_a_diagram_is_the_same_request(client: TestClient, sign_in) -> None:
    sign_in()
    project_id = project(client)
    first = submit(client, project_id, key="k1")
    again = submit(client, project_id, key="k1", style="plain")
    assert again.json() == first.json()


@pytest.mark.parametrize("key", [None, "", "has space", "x" * 129])
def test_a_missing_or_malformed_key_is_422(client: TestClient, sign_in, key) -> None:
    sign_in()
    headers = {} if key is None else {"Idempotency-Key": key}
    answer = client.post(f"/projects/{project(client)}/runs", json=BODY, headers=headers)
    assert answer.status_code == 422


def test_logged_out_is_401(client: TestClient, sign_in) -> None:
    sign_in()
    project_id = project(client)
    run_id = submit(client, project_id).json()["run_id"]
    client.cookies.clear()
    assert submit(client, project_id).status_code == 401
    assert client.get(f"/runs/{run_id}").status_code == 401
    retry = client.post(f"/runs/{run_id}/retry", headers={"Idempotency-Key": "k"})
    assert retry.status_code == 401


# --- refusals from the hold ----------------------------------------------------------------------


def test_over_quota_is_403_quota_exceeded(client: TestClient, sign_in) -> None:
    sign_in()
    project_id = project(client)
    for _ in range(10):
        assert submit(client, project_id).status_code == 202
    answer = submit(client, project_id)
    assert (answer.status_code, answer.json()["code"]) == (403, "quota_exceeded")


def test_a_project_over_the_plans_area_is_403(client: TestClient, sign_in, query) -> None:
    sign_in()
    project_id = project(client)
    query("UPDATE projects SET area_m2 = 1000001 WHERE id = $1", uuid.UUID(project_id))
    answer = submit(client, project_id)
    assert (answer.status_code, answer.json()["code"]) == (403, "area_exceeds_plan")


def test_unknown_deleted_or_malformed_project_is_404(client: TestClient, sign_in) -> None:
    sign_in()
    deleted = project(client)
    assert client.delete(f"/projects/{deleted}").status_code == 204
    for project_id in (deleted, str(uuid.uuid4()), "not-a-uuid"):
        assert submit(client, project_id).status_code == 404


# --- idempotency ---------------------------------------------------------------------------------


def test_the_same_key_and_body_gives_the_same_run(client: TestClient, sign_in) -> None:
    sign_in()
    project_id = project(client)
    first = submit(client, project_id, key="k1")
    # Same choices, spelled differently: still the same request.
    again = submit(client, project_id, key="k1", formats=["3dm", "dxf"], layers=["site_base"])
    assert again.status_code == 202
    assert again.json() == first.json()


def test_the_same_key_with_a_different_body_is_409(client: TestClient, sign_in) -> None:
    sign_in()
    project_id = project(client)
    submit(client, project_id, key="k1")
    answer = submit(client, project_id, key="k1", unit="m")
    assert (answer.status_code, answer.json()["code"]) == (409, "idempotency_conflict")


# --- S2: another student's run does not exist ------------------------------------------------


def test_another_students_project_and_run_are_404(client: TestClient, sign_in, query) -> None:
    sign_in()
    theirs = project(client)
    their_run = submit(client, theirs).json()["run_id"]
    fail(query, their_run)
    sign_in()  # now someone else
    assert submit(client, theirs).status_code == 404
    assert client.get(f"/runs/{their_run}").status_code == 404
    retry = client.post(f"/runs/{their_run}/retry", headers={"Idempotency-Key": "k"})
    assert retry.status_code == 404
    assert query("SELECT 1 FROM runs WHERE retry_of = $1", uuid.UUID(their_run)) == []


def test_an_unknown_or_malformed_run_id_is_404(client: TestClient, sign_in) -> None:
    sign_in()
    for run_id in (str(uuid.uuid4()), "not-a-uuid"):
        assert client.get(f"/runs/{run_id}").status_code == 404
        retry = client.post(f"/runs/{run_id}/retry", headers={"Idempotency-Key": "k"})
        assert retry.status_code == 404


def test_a_run_of_a_deleted_project_is_404(client: TestClient, sign_in) -> None:
    sign_in()
    project_id = project(client)
    run_id = submit(client, project_id).json()["run_id"]
    assert client.delete(f"/projects/{project_id}").status_code == 204
    assert client.get(f"/runs/{run_id}").status_code == 404


# --- reading a finished run ----------------------------------------------------------------------


def test_a_partial_run_lists_what_is_missing_and_its_sources(
    client: TestClient, sign_in, query
) -> None:
    sign_in()
    run_id = submit(client, project(client)).json()["run_id"]
    version = uuid.uuid4().hex  # sources are shared by every test: keep this one unique
    query(
        "INSERT INTO sources (id, version, name, license, attribution, url, retrieved_at) "
        "VALUES ('test-buildings', $1, 'Buildings', 'ODbL-1.0 (see spec §16)', '© Someone', "
        "'https://x', now())",
        version,
    )
    query(
        "INSERT INTO run_sources (run_id, source_id, source_version) "
        "VALUES ($1, 'test-buildings', $2)",
        uuid.UUID(run_id),
        version,
    )
    query(
        "UPDATE runs SET status = 'partial', missing = '[\"parcels\"]', progress = 100, "
        "finished_at = now() WHERE id = $1",
        uuid.UUID(run_id),
    )
    run = client.get(f"/runs/{run_id}").json()
    assert (run["status"], run["progress"]) == ("partial", 100)
    assert run["missing"] == [{"layer": "parcels", "reason": "no_coverage"}]
    assert run["sources"] == [
        {
            "id": "test-buildings",
            "version": version,
            "license": "ODbL-1.0",  # our own note left out (spec §5.5)
            "attribution": "© Someone",
        }
    ]


# --- retry ---------------------------------------------------------------------------------------


def test_retrying_a_failed_run_makes_a_new_run_with_the_same_options(
    client: TestClient, sign_in, query
) -> None:
    sign_in()
    project_id = project(client)
    first = submit(client, project_id, unit="m").json()["run_id"]
    fail(query, first)
    answer = client.post(f"/runs/{first}/retry", headers={"Idempotency-Key": "r1"})
    assert answer.status_code == 202
    second = answer.json()["run_id"]
    assert second != first
    new, old = run_row(query, second), run_row(query, first)
    assert (new["status"], new["retry_of"], new["project_id"]) == (
        "queued",
        uuid.UUID(first),
        old["project_id"],
    )
    assert json.loads(new["options"]) == json.loads(old["options"])
    # Sending the retry again answers with the same new run.
    again = client.post(f"/runs/{first}/retry", headers={"Idempotency-Key": "r1"})
    assert again.json()["run_id"] == second


def test_only_a_failed_run_can_be_retried(client: TestClient, sign_in) -> None:
    sign_in()
    run_id = submit(client, project(client)).json()["run_id"]
    answer = client.post(f"/runs/{run_id}/retry", headers={"Idempotency-Key": "r1"})
    assert (answer.status_code, answer.json()["code"]) == (409, "not_failed")


def test_the_first_submits_key_cannot_be_replayed_as_its_retry(
    client: TestClient, sign_in, query
) -> None:
    sign_in()
    first = submit(client, project(client), key="k1").json()["run_id"]
    fail(query, first)
    answer = client.post(f"/runs/{first}/retry", headers={"Idempotency-Key": "k1"})
    assert (answer.status_code, answer.json()["code"]) == (409, "idempotency_conflict")


def test_a_retry_needs_a_free_credit(client: TestClient, sign_in, query) -> None:
    sign_in()
    project_id = project(client)
    failed = submit(client, project_id).json()["run_id"]
    fail(query, failed)  # failed runs are free, so ten more still fit
    for _ in range(10):
        assert submit(client, project_id).status_code == 202
    answer = client.post(f"/runs/{failed}/retry", headers={"Idempotency-Key": "r1"})
    assert (answer.status_code, answer.json()["code"]) == (403, "quota_exceeded")


# --- downloads (spec S5) -------------------------------------------------------------------------


def finish(
    query,
    files,
    run_id: str,
    kind: str = "dxf",
    data: bytes = b"0\nSECTION\n",
    layer: str = "site_base",
    status: str = "succeeded",
) -> str:
    """Make the run look finished, with one more stored file. Returns its download path."""
    artifact = uuid.uuid4()
    key = f"runs/{run_id}/{artifact}.{kind}"
    files.files[key] = data
    query(
        "UPDATE runs SET status = $2::run_status, progress = 100, finished_at = now() "
        "WHERE id = $1",
        uuid.UUID(run_id),
        status,
    )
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
    if layer == "site_base":
        return f"/runs/{run_id}/files/{kind}"
    return f"/runs/{run_id}/files/{layer}/{kind}"


def test_a_finished_run_lists_its_files_and_they_download(
    client: TestClient, sign_in, query, files
) -> None:
    sign_in()
    run_id = submit(client, project(client)).json()["run_id"]
    path = finish(query, files, run_id, data=b"the drawing")
    assert client.get(f"/runs/{run_id}").json()["artifacts"] == [
        {"layer": "site_base", "kind": "dxf", "url": path, "bytes": 11, "sha256": "a" * 64}
    ]
    got = client.get(path)
    assert (got.status_code, got.content) == (200, b"the drawing")
    # No file name from the server: the web app names it after the project (spec S4).
    assert got.headers["content-disposition"] == "attachment"
    assert got.headers["cache-control"] == "private, no-store"
    events = query(
        "SELECT kind::text FROM usage_events WHERE run_id = $1 ORDER BY id", uuid.UUID(run_id)
    )
    assert [e["kind"] for e in events] == ["run_held", "artifact_downloaded"]


def test_a_diagram_runs_sheets_are_listed_after_the_site_base_and_download(
    client: TestClient, sign_in, query, files
) -> None:
    sign_in()
    run_id = submit(client, project(client), **DIAGRAM).json()["run_id"]
    pdf = finish(query, files, run_id, "pdf", b"%PDF-1.4", layer="solid_void")
    dxf = finish(query, files, run_id, "dxf", b"the drawing")
    svg = finish(query, files, run_id, "svg", b"<svg/>", layer="solid_void")
    listed = client.get(f"/runs/{run_id}").json()["artifacts"]
    assert [(a["layer"], a["kind"], a["url"]) for a in listed] == [
        ("site_base", "dxf", dxf),
        ("solid_void", "pdf", pdf),
        ("solid_void", "svg", svg),
    ]
    assert svg == f"/runs/{run_id}/files/solid_void/svg"
    got = client.get(svg)
    assert (got.status_code, got.content) == (200, b"<svg/>")
    assert got.headers["content-type"].startswith("image/svg+xml")
    assert got.headers["content-disposition"] == "attachment"
    assert "sandbox" in got.headers["content-security-policy"]
    assert client.get(pdf).headers["content-type"] == "application/pdf"
    # Each file has one path: no sheet by the short one, no site base by the long one.
    for path in (
        f"/runs/{run_id}/files/svg",
        f"/runs/{run_id}/files/site_base/dxf",
        f"/runs/{run_id}/files/solid_void/dxf",
        f"/runs/{run_id}/files/climate/svg",
    ):
        assert client.get(path).status_code == 404


def test_nobody_else_can_download_it(client: TestClient, sign_in, query, files) -> None:
    sign_in()
    path = finish(query, files, submit(client, project(client)).json()["run_id"])
    client.cookies.clear()
    assert client.get(path).status_code == 401
    sign_in()  # someone else
    assert client.get(path).status_code == 404


def test_a_file_that_is_not_there_is_404(client: TestClient, sign_in, query, files) -> None:
    sign_in()
    run_id = submit(client, project(client)).json()["run_id"]
    assert client.get(f"/runs/{run_id}/files/dxf").status_code == 404  # still queued
    finish(query, files, run_id)
    for kind in ("3dm", "exe", "..%2F..%2Fetc"):
        assert client.get(f"/runs/{run_id}/files/{kind}").status_code == 404


def test_an_expired_or_deleted_runs_file_is_404(client: TestClient, sign_in, query, files) -> None:
    sign_in()
    project_id = project(client)
    expired = submit(client, project_id).json()["run_id"]
    path = finish(query, files, expired)
    query("UPDATE runs SET status = 'expired' WHERE id = $1", uuid.UUID(expired))
    assert client.get(path).status_code == 404
    assert client.get(f"/runs/{expired}").json()["artifacts"] == []

    kept = finish(query, files, submit(client, project_id).json()["run_id"])
    assert client.delete(f"/projects/{project_id}").status_code == 204
    assert client.get(kept).status_code == 404


# --- a project's runs ------------------------------------------------------------------------


def test_a_projects_runs_are_listed_newest_first(client: TestClient, sign_in, query, files) -> None:
    sign_in()
    project_id = project(client)
    first = submit(client, project_id, unit="m").json()["run_id"]
    fail(query, first)
    second = submit(client, project_id, formats=["dxf"]).json()["run_id"]
    path = finish(query, files, second)
    query(
        "UPDATE runs SET created_at = created_at - interval '1 hour' WHERE id = $1",
        uuid.UUID(first),
    )
    listed = client.get(f"/projects/{project_id}/runs")
    assert listed.status_code == 200
    runs = listed.json()
    assert [r["id"] for r in runs] == [second, first]
    assert (runs[0]["status"], runs[0]["formats"], runs[0]["unit"]) == ("succeeded", ["dxf"], "ft")
    assert [a["url"] for a in runs[0]["artifacts"]] == [path]
    assert (runs[1]["status"], runs[1]["unit"], runs[1]["artifacts"]) == ("failed", "m", [])
    # The list and the single read agree.
    assert client.get(f"/runs/{second}").json() == runs[0]


def test_a_new_project_has_no_runs(client: TestClient, sign_in) -> None:
    sign_in()
    assert client.get(f"/projects/{project(client)}/runs").json() == []


def test_another_students_or_a_deleted_projects_runs_are_404(client: TestClient, sign_in) -> None:
    sign_in()
    theirs = project(client)
    submit(client, theirs)
    sign_in()  # someone else
    assert client.get(f"/projects/{theirs}/runs").status_code == 404
    mine = project(client)
    assert client.delete(f"/projects/{mine}").status_code == 204
    for project_id in (mine, str(uuid.uuid4()), "not-a-uuid"):
        assert client.get(f"/projects/{project_id}/runs").status_code == 404
