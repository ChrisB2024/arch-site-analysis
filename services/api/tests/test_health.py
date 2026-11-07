import anyio
from fastapi.testclient import TestClient

from api.main import create_app


async def ok() -> None:
    return None


async def broken() -> None:
    raise ConnectionError("db at 10.0.0.5 refused password=hunter2")


async def hangs() -> None:
    await anyio.sleep(60)


def client(probes) -> TestClient:
    return TestClient(create_app(probes=probes))


def test_liveness_needs_no_dependencies() -> None:
    with client({"db": broken}) as c:
        response = c.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_when_all_probes_pass() -> None:
    with client({"db": ok, "redis": ok, "s3": ok}) as c:
        response = c.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_not_ready_names_component_but_never_leaks_error_text() -> None:
    with client({"db": broken, "redis": ok}) as c:
        response = c.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "failed": ["db"]}
    assert "hunter2" not in response.text
    assert "10.0.0.5" not in response.text


def test_slow_dependency_times_out_instead_of_hanging(monkeypatch) -> None:
    monkeypatch.setattr("api.health.PROBE_TIMEOUT_S", 0.05)
    with client({"s3": hangs}) as c:
        response = c.get("/health/ready")
    assert response.status_code == 503
    assert response.json()["failed"] == ["s3"]


def test_docs_and_schema_are_not_exposed() -> None:
    with client({}) as c:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert c.get(path).status_code == 404, path
