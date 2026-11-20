"""Fixtures for the tests that need the real database (run with `make test-db`).

One app, one test client. A test becomes a student by calling `sign_in()`, which signs up
a fresh random user, verifies the email and logs the client in as them.
"""

import asyncio
import os
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import asyncpg
import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from api.settings import Settings

ADDR = os.environ.get("TEST_DB_ADDR")
ORIGIN = "https://app.test"
PASSWORD = "correct horse battery"
GOLDEN = Path(__file__).parents[3] / "packages/sitekit/tests/golden/washington-park"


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


class Files:
    """Stands in for the file store."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    def get(self, key: str) -> bytes:
        return self.files[key]


@pytest.fixture
def files() -> Files:
    return Files()


def settings_for(**changes) -> Settings:
    """Settings for an app against the test database, with any field changed."""
    return Settings(
        **{
            "database_url": f"postgresql+asyncpg://app_api:{os.environ['APP_API_DB_PASSWORD']}@{ADDR}/archimap",
            "s3_endpoint_url": "http://unused",
            "s3_bucket": "unused",
            "s3_access_key": "unused",
            "s3_secret_key": "unused",
            "snapshot_dir": GOLDEN / "snapshot",
            "auth_secret": "t" * 32,
            "web_origin": ORIGIN,
            "rate_limits": False,
        }
        | changes
    )


@pytest.fixture
def make_settings() -> Callable[..., Settings]:
    """`make_settings(rate_limits=True)`: the test settings with fields changed."""
    return settings_for


@pytest.fixture
def client(outbox: Outbox, files: Files) -> Iterator[TestClient]:
    settings = Settings(
        database_url=f"postgresql+asyncpg://app_api:{os.environ['APP_API_DB_PASSWORD']}@{ADDR}/archimap",
        s3_endpoint_url="http://unused",
        s3_bucket="unused",
        s3_access_key="unused",
        s3_secret_key="unused",
        snapshot_dir=GOLDEN / "snapshot",
        auth_secret="t" * 32,
        web_origin=ORIGIN,
        rate_limits=False,  # every test signs up students from the same address
    )
    app = create_app(probes={}, settings=settings, mailer=outbox, store=files)
    # https, because the session cookie is Secure and would not be sent back over http.
    with TestClient(app, base_url="https://api.test", headers={"Origin": ORIGIN}) as c:
        yield c


def an_email() -> str:
    return f"{uuid.uuid4().hex}@example.com"


@pytest.fixture
def sign_in(client: TestClient, outbox: Outbox) -> Callable[[], str]:
    """Call it to become a new verified student. Returns their email."""

    def become() -> str:
        client.cookies.clear()
        email = an_email()
        created = client.post("/auth/register", json={"email": email, "password": PASSWORD})
        assert created.status_code == 201
        token = outbox.token("verify")
        assert client.post("/auth/verify", json={"token": token}).status_code == 200
        login = client.post("/auth/login", data={"username": email, "password": PASSWORD})
        assert login.status_code == 204
        return email

    return become


@pytest.fixture
def query() -> Callable:
    """Run SQL as the schema owner, to set up or inspect what the API can't."""

    def run(sql: str, *args):
        async def go():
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

        return asyncio.run(go())

    return run
