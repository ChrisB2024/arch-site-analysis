import asyncio
import importlib

import pytest


@pytest.fixture
def worker_main(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("REDIS_URL", "redis://:secret@redis:6379/0")
    import worker.main

    return importlib.reload(worker.main)


def test_reads_redis_from_env(worker_main) -> None:
    settings = worker_main.WorkerSettings.redis_settings
    assert (settings.host, settings.port, settings.database) == ("redis", 6379, 0)
    assert settings.password == "secret"


def test_arq_never_retries_on_its_own(worker_main) -> None:
    # The reaper owns retries (spec §4.1). If ARQ also retried, two workers could own a run.
    assert worker_main.WorkerSettings.max_tries == 1


def test_hard_timeout_matches_spec(worker_main) -> None:
    assert worker_main.WorkerSettings.job_timeout == 300


def test_ping_job(worker_main) -> None:
    assert asyncio.run(worker_main.ping({})) == "pong"
