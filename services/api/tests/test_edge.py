"""What every request passes first (spec S6, S11, S12), against the test database."""

import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from api import edge
from api.main import create_app

pytestmark = pytest.mark.skipif(
    os.environ.get("TEST_DB_ADDR") is None, reason="needs Postgres: run `make test-db`"
)

ORIGIN = "https://app.test"
SECRET = "p" * 40
PROXIED = {edge.PROXY_HEADER: SECRET}


@pytest.fixture
def app_with(outbox, files, make_settings) -> Callable:
    """Start the real app with some settings changed: `with app_with(x=1) as client:`."""

    @contextmanager
    def start(**changes) -> Iterator[TestClient]:
        app = create_app(probes={}, settings=make_settings(**changes), mailer=outbox, store=files)
        with TestClient(app, base_url="https://api.test", headers={"Origin": ORIGIN}) as c:
            yield c

    return start


def bad_login(client: TestClient, headers: dict | None = None):
    return client.post(
        "/auth/login",
        data={"username": "nobody@example.com", "password": "wrong password!"},
        headers=headers or {},
    )


# --- S12: one way in ------------------------------------------------------------------------


def test_with_a_proxy_secret_direct_requests_are_refused(app_with) -> None:
    with app_with(proxy_secret=SECRET) as client:
        for answer in (
            client.get("/auth/me"),
            client.get("/projects"),
            bad_login(client),
            client.get("/auth/me", headers={edge.PROXY_HEADER: "wrong"}),
            client.get("/auth/me", headers={edge.PROXY_HEADER: SECRET + "x"}),
        ):
            assert answer.status_code == 403
            assert answer.json()["code"] == "direct_access"
            assert answer.headers["cache-control"] == "no-store"


def test_with_the_secret_requests_reach_the_routes(app_with) -> None:
    with app_with(proxy_secret=SECRET) as client:
        assert client.get("/auth/me", headers=PROXIED).status_code == 401  # not 403
        assert bad_login(client, PROXIED).status_code == 400


def test_the_hosts_health_checks_need_no_secret(app_with) -> None:
    with app_with(proxy_secret=SECRET) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/health/ready").status_code == 200


def test_without_a_secret_configured_nothing_is_required(app_with) -> None:
    with app_with() as client:
        assert client.get("/auth/me").status_code == 401


# --- S11: no shared caching ---------------------------------------------------------------


def test_api_answers_are_never_cacheable(client: TestClient, sign_in) -> None:
    assert client.get("/auth/me").headers["cache-control"] == "no-store"
    sign_in()
    for path in ("/projects", "/usage", "/coverage", "/lots/search?q=warren"):
        assert client.get(path).headers["cache-control"] == "no-store", path


# --- S6: rate limits ----------------------------------------------------------------------


def test_too_many_log_ins_from_one_address_are_slowed(app_with) -> None:
    with app_with(rate_limits=True) as client:
        for _ in range(30):
            assert bad_login(client).status_code == 400
        refused = bad_login(client)
        assert refused.status_code == 429
        assert refused.json()["code"] == "rate_limited"
        assert 0 < int(refused.headers["retry-after"]) <= 300
        # Other routes are counted separately.
        assert client.get("/auth/me").status_code == 401


def test_a_forged_forwarded_address_does_not_get_around_the_limit(app_with) -> None:
    with app_with(rate_limits=True) as client:
        for i in range(30):
            bad_login(client, {"X-Forwarded-For": f"10.0.0.{i}"})
        assert bad_login(client, {"X-Forwarded-For": "10.9.9.9"}).status_code == 429


def test_behind_the_proxy_each_student_has_their_own_count(app_with) -> None:
    with app_with(rate_limits=True, proxy_secret=SECRET) as client:
        for _ in range(30):
            bad_login(client, PROXIED | {"X-Forwarded-For": "203.0.113.7, 76.76.21.1"})
        blocked = bad_login(client, PROXIED | {"X-Forwarded-For": "203.0.113.7, 76.76.21.1"})
        assert blocked.status_code == 429
        other = bad_login(client, PROXIED | {"X-Forwarded-For": "198.51.100.4, 76.76.21.1"})
        assert other.status_code == 400


def test_lot_searches_are_counted_per_session(
    app_with, monkeypatch: pytest.MonkeyPatch, outbox
) -> None:
    small = tuple(
        edge.Rule(r.name, r.method, r.path, 3, r.window_s, r.per, r.prefix)
        if r.name == "lot-search"
        else r
        for r in edge.RULES
    )
    monkeypatch.setattr(edge, "RULES", small)
    with app_with(rate_limits=True, skip_email_verification=True) as client:
        for email in ("one@example.com", "two@example.com"):
            client.cookies.clear()
            client.post(
                "/auth/register", json={"email": email, "password": "correct horse battery"}
            )
            client.post(
                "/auth/login", data={"username": email, "password": "correct horse battery"}
            )
            for _ in range(3):
                assert client.get("/lots/search?q=warren").status_code == 200
            assert client.get("/lots/search?q=warren").status_code == 429
        # The second student was not held back by the first one's searches: both got 3.


def test_the_limiter_resets_after_its_window() -> None:
    now = [0.0]
    limiter = edge.Limiter(clock=lambda: now[0])
    key = ("login", "ip", "1.2.3.4")
    assert [limiter.hit(key, 2, 60) for _ in range(3)] == [0.0, 0.0, 60.0]
    now[0] = 59.5
    assert limiter.hit(key, 2, 60) == pytest.approx(0.5)
    now[0] = 60.0
    assert limiter.hit(key, 2, 60) == 0.0


def test_the_limiter_forgets_expired_counters(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(edge, "MAX_KEYS", 10)
    now = [0.0]
    limiter = edge.Limiter(clock=lambda: now[0])
    for i in range(10):
        limiter.hit(("x", "ip", str(i)), 5, 60)
    now[0] = 61.0
    limiter.hit(("x", "ip", "new"), 5, 60)  # the 11th key sweeps the expired ten
    assert len(limiter._windows) == 1
