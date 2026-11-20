"""Integration suite (spec §12): the compose stack as a student meets it, over HTTP. API →
Postgres → worker → SeaweedFS → API, nothing faked. Run it with `make test-stack`.

The tests reach under the API only to stage what it can't: a run whose worker died, and
a run that finished a month ago. They do that as the schema owner, through the test
overlay's database port (compose.test.yaml). Storage going down is staged by stopping
its container.

The rest of §12's list is tested a level down, where it can be made to happen on cue:
two workers racing for one run (services/worker/tests/test_runs.py), the hard timeout
(test_job.py). A partial run needs an optional layer the snapshot lacks, so it waits for
Phase 3's layers (§16-23).
"""

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from email.message import Message
from typing import Any

import asyncpg
import pytest

API = os.environ.get("STACK_API")
pytestmark = pytest.mark.skipif(API is None, reason="needs the stack: run `make test-stack`")

ORIGIN = os.environ.get("WEB_ORIGIN", "http://localhost:3000")
COOKIE = "archimap_session"
PASSWORD = "integration suite passphrase"
X, Y, D = -74.1716, 40.7445, 0.0008  # by Washington Park: inside the golden snapshot
BOUNDARY = {
    "type": "Polygon",
    "coordinates": [
        [[X - D, Y - D], [X + D, Y - D], [X + D, Y + D], [X - D, Y + D], [X - D, Y - D]]
    ],
}
FINAL = {"succeeded", "partial", "failed", "expired"}
SWEEP_WAIT_S = 150  # the stack sweeps once a minute (spec §4.1), plus the runs themselves


class Student:
    """A new account on the stack, signed in. Sign-up needs no emailed link locally."""

    def __init__(self) -> None:
        self.cookie: str | None = None
        email = f"{uuid.uuid4().hex}@example.com"
        status, _, _ = self.call("POST", "/auth/register", {"email": email, "password": PASSWORD})
        assert status == 201
        status, _, headers = self.call(
            "POST", "/auth/login", form={"username": email, "password": PASSWORD}
        )
        assert status == 204
        # The cookie is Secure. A browser keeps it on http://localhost; urllib won't, so
        # it is carried by hand.
        for value in headers.get_all("Set-Cookie") or []:
            if value.startswith(f"{COOKIE}="):
                self.cookie = value.split(";")[0].split("=", 1)[1]
        assert self.cookie
        self.id = uuid.UUID(self.call("GET", "/auth/me")[1]["id"])

    def call(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        form: dict | None = None,
        headers: dict | None = None,
    ) -> tuple[int, Any, Message]:
        sent = {"Origin": ORIGIN, **(headers or {})}
        data = None
        if body is not None:
            data, sent["Content-Type"] = json.dumps(body).encode(), "application/json"
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
            sent["Content-Type"] = "application/x-www-form-urlencoded"
        if self.cookie:
            sent["Cookie"] = f"{COOKIE}={self.cookie}"
        url = API + path  # STACK_API: our own http://127.0.0.1 stack
        request = urllib.request.Request(url, data=data, headers=sent, method=method)  # noqa: S310
        try:
            with urllib.request.urlopen(request, timeout=60) as answer:  # noqa: S310
                status, raw, got = answer.status, answer.read(), answer.headers
        except urllib.error.HTTPError as error:
            status, raw, got = error.code, error.read(), error.headers
        if raw and "json" in got.get("Content-Type", ""):
            return status, json.loads(raw), got
        return status, raw, got

    def project(self) -> str:
        status, body, _ = self.call("POST", "/projects", {"name": "Stack", "boundary": BOUNDARY})
        assert status == 201
        return body["id"]

    def submit(self, project_id: str, **options: Any) -> str:
        status, body, _ = self.call(
            "POST",
            f"/projects/{project_id}/runs",
            {"formats": ["dxf", "3dm"], "unit": "ft"} | options,
            headers={"Idempotency-Key": str(uuid.uuid4())},
        )
        assert status == 202
        return body["run_id"]

    def run(self, run_id: str) -> dict:
        return self.call("GET", f"/runs/{run_id}")[1]

    def runs_left(self) -> int:
        return self.call("GET", "/usage")[1]["runs_left"]


def wait_for(student: Student, run_id: str, timeout: float = 120) -> dict:
    """The run, once it reaches a final state."""
    deadline = time.monotonic() + timeout
    while (run := student.run(run_id))["status"] not in FINAL:
        assert time.monotonic() < deadline, f"run {run_id} is still {run['status']}"
        time.sleep(1)
    return run


def owner(sql: str, *args: Any) -> list[asyncpg.Record]:
    """SQL as the schema owner, through the test overlay's port."""

    async def go() -> list[asyncpg.Record]:
        host, port = os.environ["TEST_DB_ADDR"].rsplit(":", 1)
        conn = await asyncpg.connect(
            host=host,
            port=int(port),
            user="migrator",
            password=os.environ["MIGRATOR_DB_PASSWORD"],
            database="archimap",
        )
        try:
            return await conn.fetch(sql, *args)
        finally:
            await conn.close()

    return asyncio.run(go())


# --- the happy path ----------------------------------------------------------------------


def test_a_site_by_the_park_runs_and_its_files_download() -> None:
    student = Student()
    before = student.runs_left()
    run = wait_for(student, student.submit(student.project()))
    assert run["status"] in ("succeeded", "partial"), run
    assert sorted(a["kind"] for a in run["artifacts"]) == ["3dm", "dxf"]
    for artifact in run["artifacts"]:
        status, data, headers = student.call("GET", artifact["url"])
        assert status == 200
        assert (len(data), hashlib.sha256(data).hexdigest()) == (
            artifact["bytes"],
            artifact["sha256"],
        )
        assert headers["Cache-Control"] == "private, no-store"
    assert student.runs_left() == before - 1


def test_a_solid_void_run_gives_the_site_base_and_its_sheets() -> None:
    student = Student()
    run_id = student.submit(
        student.project(),
        layers=["solid_void"],
        formats=["dxf", "svg", "png", "pdf"],
    )
    run = wait_for(student, run_id)
    assert run["status"] in ("succeeded", "partial"), run
    assert [(a["layer"], a["kind"]) for a in run["artifacts"]] == [
        ("site_base", "dxf"),
        ("solid_void", "pdf"),
        ("solid_void", "png"),
        ("solid_void", "svg"),
    ]
    starts = {"dxf": b"", "pdf": b"%PDF", "png": b"\x89PNG", "svg": b"<?xml"}
    for artifact in run["artifacts"]:
        status, data, headers = student.call("GET", artifact["url"])
        assert status == 200
        assert (len(data), hashlib.sha256(data).hexdigest()) == (
            artifact["bytes"],
            artifact["sha256"],
        )
        assert data.startswith(starts[artifact["kind"]]), artifact["kind"]
        assert "sandbox" in headers["Content-Security-Policy"]


# --- what the sweep handles: dead workers and old runs (spec §4.1) ------------------------


@pytest.fixture(scope="module")
def swept() -> dict:
    """Stage a run whose worker died once, one whose worker died on its last attempt, and
    a run that finished 31 days ago; then let the stack's own sweep deal with all three."""
    student = Student()
    old = wait_for(student, student.submit(student.project()))
    assert old["status"] in ("succeeded", "partial"), old
    left = student.runs_left()

    def crashed(attempt: int) -> str:
        """A run like `old`, that a worker claimed `attempt` times and then went silent on
        two minutes ago."""
        (row,) = owner(
            "INSERT INTO runs (project_id, user_id, options, options_hash, snapshot, "
            "idempotency_key, status, attempt, started_at, heartbeat_at) "
            "SELECT project_id, user_id, options, options_hash, snapshot, $2, 'running', $3, "
            "now() - interval '2 minutes', now() - interval '2 minutes' "
            "FROM runs WHERE id = $1 RETURNING id",
            uuid.UUID(old["id"]),
            str(uuid.uuid4()),
            attempt,
        )
        return str(row["id"])

    once, thrice = crashed(1), crashed(3)
    assert student.runs_left() == left - 2  # both still hold a run
    owner(
        "UPDATE runs SET finished_at = now() - interval '31 days' WHERE id = $1",
        uuid.UUID(old["id"]),
    )

    deadline = time.monotonic() + SWEEP_WAIT_S
    want = {once: {"succeeded", "partial"}, thrice: {"failed"}, old["id"]: {"expired"}}
    while any(student.run(run_id)["status"] not in end for run_id, end in want.items()):
        assert time.monotonic() < deadline, {r: student.run(r)["status"] for r in want}
        time.sleep(2)
    return {
        "student": student,
        "once": student.run(once),
        "thrice": student.run(thrice),
        "old": student.run(old["id"]),
        "old_files": [a["url"] for a in old["artifacts"]],
        "left": left,
    }


def test_a_run_whose_worker_died_runs_again_and_succeeds(swept: dict) -> None:
    run = swept["once"]
    assert sorted(a["kind"] for a in run["artifacts"]) == ["3dm", "dxf"]
    (row,) = owner("SELECT attempt FROM runs WHERE id = $1", uuid.UUID(run["id"]))
    assert row["attempt"] == 2


def test_a_run_whose_worker_died_three_times_fails_and_is_free(swept: dict) -> None:
    assert swept["thrice"]["error_code"] == "worker_lost"
    # The run that ran again is charged; the one that failed is not.
    assert swept["student"].runs_left() == swept["left"] - 1


def test_a_run_finished_a_month_ago_expires_and_its_files_are_gone(swept: dict) -> None:
    assert swept["old"]["artifacts"] == []
    for url in swept["old_files"]:
        assert swept["student"].call("GET", url)[0] == 404
    (row,) = owner(
        "SELECT count(*) AS n FROM artifacts WHERE run_id = $1", uuid.UUID(swept["old"]["id"])
    )
    assert row["n"] == 0


# --- storage down (last: it stops a container) -------------------------------------------


@pytest.mark.skipif(shutil.which("docker") is None, reason="stops a container: needs docker")
def test_with_storage_down_a_run_fails_and_is_free() -> None:
    student = Student()
    project_id = student.project()
    before = student.runs_left()
    compose = ["docker", "compose", "-f", "compose.yaml", "-f", "compose.test.yaml"]
    subprocess.run([*compose, "stop", "s3"], check=True, capture_output=True)  # noqa: S603
    try:
        run = wait_for(student, student.submit(project_id))
        assert (run["status"], run["error_code"]) == ("failed", "internal_error")
        assert student.runs_left() == before
    finally:
        subprocess.run([*compose, "start", "s3"], check=True, capture_output=True)  # noqa: S603
        deadline = time.monotonic() + 120
        while student.call("GET", "/health/ready")[0] != 200:
            assert time.monotonic() < deadline, "storage didn't come back"
            time.sleep(2)
