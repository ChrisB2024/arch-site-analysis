"""Auth tests (spec S1, S2, §5.3, §10.1 B1) against the real database.

Skipped unless TEST_DB_ADDR is set: run them with `make test-db`. Each test signs up its
own random user, so tests don't see each other's data.
"""

import hashlib
import os
import uuid
from collections.abc import Iterator

import asyncpg
import pytest
from fastapi.testclient import TestClient

from api import auth
from api.main import create_app
from api.settings import Settings

ADDR = os.environ.get("TEST_DB_ADDR")
pytestmark = pytest.mark.skipif(ADDR is None, reason="needs Postgres: run `make test-db`")

ORIGIN = "https://app.test"
PASSWORD = "correct horse battery"


class Outbox:
    """Stands in for the mail provider and keeps what would have been sent."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send(self, to: str, kind: str, link: str) -> None:
        self.sent.append((to, kind, link))

    def token(self, kind: str) -> str:
        link = next(link for _, k, link in reversed(self.sent) if k == kind)
        return link.split("token=")[1]


@pytest.fixture
def outbox() -> Outbox:
    return Outbox()


@pytest.fixture
def client(outbox: Outbox) -> Iterator[TestClient]:
    settings = Settings(
        database_url=f"postgresql+asyncpg://app_api:{os.environ['APP_API_DB_PASSWORD']}@{ADDR}/archimap",
        s3_endpoint_url="http://unused",
        s3_bucket="unused",
        s3_access_key="unused",
        s3_secret_key="unused",
        auth_secret="t" * 32,
        web_origin=ORIGIN,
    )
    app = create_app(probes={}, settings=settings, mailer=outbox)
    # https, because the session cookie is Secure and would not be sent back over http.
    with TestClient(app, base_url="https://api.test", headers={"Origin": ORIGIN}) as c:
        yield c


def an_email() -> str:
    return f"{uuid.uuid4().hex}@example.com"


def register(client: TestClient, email: str, password: str = PASSWORD):
    return client.post("/auth/register", json={"email": email, "password": password})


def login(client: TestClient, email: str, password: str = PASSWORD):
    return client.post("/auth/login", data={"username": email, "password": password})


def a_verified_user(client: TestClient, outbox: Outbox) -> str:
    email = an_email()
    assert register(client, email).status_code == 201
    assert client.post("/auth/verify", json={"token": outbox.token("verify")}).status_code == 200
    return email


def query(sql: str, *args):
    import asyncio

    async def run():
        host, port = ADDR.rsplit(":", 1)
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

    return asyncio.run(run())


# --- the whole path ----------------------------------------------------------------------------


def test_sign_up_verify_log_in_log_out(client: TestClient, outbox: Outbox) -> None:
    email = an_email()
    created = register(client, email)
    assert created.status_code == 201
    assert created.json()["email"] == email and created.json()["is_verified"] is False
    assert "password" not in created.text

    # The verification mail went to that address, with a link into the web app.
    to, kind, link = outbox.sent[-1]
    assert (to, kind) == (email, "verify") and link.startswith(f"{ORIGIN}/verify?token=")

    assert client.post("/auth/verify", json={"token": outbox.token("verify")}).status_code == 200
    assert login(client, email).status_code == 204
    assert client.get("/auth/me").json()["email"] == email

    assert client.post("/auth/logout").status_code == 204
    assert client.get("/auth/me").status_code == 401


# --- S1: nothing without a verified session ----------------------------------------------------


def test_no_session_is_401_with_the_standard_error_body(client: TestClient) -> None:
    response = client.get("/auth/me")
    assert response.status_code == 401
    assert response.json() == {"code": "unauthenticated", "message": "Log in to continue."}


def test_an_unverified_account_cannot_log_in(client: TestClient) -> None:
    email = an_email()
    register(client, email)
    response = login(client, email)
    assert response.status_code == 400
    assert response.json()["code"] == "login_user_not_verified"


def test_wrong_password_and_unknown_email_look_the_same(client: TestClient, outbox: Outbox) -> None:
    email = a_verified_user(client, outbox)
    wrong = login(client, email, "not the password")
    unknown = login(client, an_email())
    assert wrong.status_code == unknown.status_code == 400
    assert wrong.json() == unknown.json()
    assert wrong.json()["code"] == "login_bad_credentials"


def test_a_made_up_cookie_is_not_a_session(client: TestClient) -> None:
    client.cookies.set(auth.COOKIE_NAME, "A" * 43)
    assert client.get("/auth/me").status_code == 401


def test_a_deleted_user_is_logged_out(client: TestClient, outbox: Outbox) -> None:
    email = a_verified_user(client, outbox)
    login(client, email)
    query("UPDATE users SET deleted_at = now() WHERE email = $1", email)
    assert client.get("/auth/me").status_code == 401
    assert login(client, email).status_code == 400


# --- sessions ----------------------------------------------------------------------------------


def test_the_session_cookie_is_locked_down(client: TestClient, outbox: Outbox) -> None:
    response = login(client, a_verified_user(client, outbox))
    cookie = response.headers["set-cookie"].lower()
    assert cookie.startswith(f"{auth.COOKIE_NAME}=")
    assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie


def test_the_database_holds_only_the_hash_of_the_token(client: TestClient, outbox: Outbox) -> None:
    email = a_verified_user(client, outbox)
    login(client, email)
    token = client.cookies[auth.COOKIE_NAME]
    rows = query(
        "SELECT token_hash FROM sessions s JOIN users u ON u.id = s.user_id WHERE u.email = $1",
        email,
    )
    assert [r["token_hash"] for r in rows] == [hashlib.sha256(token.encode()).hexdigest()]
    assert token not in str(rows)


def test_log_out_ends_the_session_on_the_server(client: TestClient, outbox: Outbox) -> None:
    login(client, a_verified_user(client, outbox))
    token = client.cookies[auth.COOKIE_NAME]
    client.post("/auth/logout")
    client.cookies.set(auth.COOKIE_NAME, token)  # a copy kept by someone else
    assert client.get("/auth/me").status_code == 401


def test_an_expired_session_is_refused(client: TestClient, outbox: Outbox) -> None:
    email = a_verified_user(client, outbox)
    login(client, email)
    query(
        "UPDATE sessions SET expires_at = now() - interval '1 second' "
        "WHERE user_id = (SELECT id FROM users WHERE email = $1)",
        email,
    )
    assert client.get("/auth/me").status_code == 401


# --- passwords ---------------------------------------------------------------------------------


@pytest.mark.parametrize("password", ["short", "x" * 129])
def test_a_password_of_the_wrong_length_is_refused(client: TestClient, password: str) -> None:
    response = register(client, an_email(), password)
    assert response.status_code == 400
    assert response.json()["code"] == "register_invalid_password"
    assert password not in response.text


def test_a_password_containing_the_email_name_is_refused(client: TestClient) -> None:
    assert register(client, "studiofive@example.com", "studiofive-2026").status_code == 400


def test_passwords_are_stored_as_argon2_hashes(client: TestClient) -> None:
    email = an_email()
    register(client, email)
    (row,) = query("SELECT hashed_password FROM users WHERE email = $1", email)
    assert row["hashed_password"].startswith("$argon2id$")


def test_reset_changes_the_password_and_ends_every_session(
    client: TestClient, outbox: Outbox
) -> None:
    email = a_verified_user(client, outbox)
    login(client, email)
    assert client.post("/auth/forgot-password", json={"email": email}).status_code == 202
    reset = client.post(
        "/auth/reset-password",
        json={"token": outbox.token("reset"), "password": "a brand new password"},
    )
    assert reset.status_code == 200
    assert client.get("/auth/me").status_code == 401  # the old session is gone
    assert login(client, email).status_code == 400  # and so is the old password
    assert login(client, email, "a brand new password").status_code == 204


def test_forgot_password_never_says_whether_the_email_exists(
    client: TestClient, outbox: Outbox
) -> None:
    response = client.post("/auth/forgot-password", json={"email": an_email()})
    assert response.status_code == 202
    assert outbox.sent == []


def test_a_forged_token_is_refused(client: TestClient) -> None:
    for path, body in [
        ("/auth/verify", {"token": "not.a.token"}),
        ("/auth/reset-password", {"token": "not.a.token", "password": PASSWORD}),
    ]:
        assert client.post(path, json=body).status_code == 400


# --- the request cannot grant itself anything ----------------------------------------------------


def test_sign_up_cannot_set_privileged_fields(client: TestClient) -> None:
    email = an_email()
    response = client.post(
        "/auth/register",
        json={
            "email": email,
            "password": PASSWORD,
            "is_superuser": True,
            "is_verified": True,
            "plan_id": 99,
        },
    )
    assert response.status_code == 201
    (row,) = query("SELECT is_superuser, is_verified, plan_id FROM users WHERE email = $1", email)
    assert (row["is_superuser"], row["is_verified"], row["plan_id"]) == (False, False, 1)


def test_emails_are_unique_ignoring_case(client: TestClient) -> None:
    email = an_email()
    register(client, email)
    again = register(client, email.upper())
    assert again.status_code == 400
    assert again.json()["code"] == "register_user_already_exists"


# --- CSRF (spec §10.1 B1) ----------------------------------------------------------------------


@pytest.mark.parametrize("origin", ["https://evil.test", None])
def test_a_write_from_another_origin_is_refused(client: TestClient, origin: str | None) -> None:
    headers = {"Origin": origin} if origin else {}
    client.headers.pop("Origin")
    response = client.post(
        "/auth/register", json={"email": an_email(), "password": PASSWORD}, headers=headers
    )
    assert response.status_code == 403
    assert response.json()["code"] == "bad_origin"


def test_reads_need_no_origin(client: TestClient) -> None:
    client.headers.pop("Origin")
    assert client.get("/health").status_code == 200


# --- errors never echo input ---------------------------------------------------------------------


def test_a_malformed_body_is_422_and_names_only_the_field(client: TestClient) -> None:
    response = client.post("/auth/register", json={"email": "<script>alert(1)</script>"})
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"
    assert "script" not in response.text
