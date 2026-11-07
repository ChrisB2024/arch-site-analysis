"""ARQ worker settings.

Start with `arq worker.main.WorkerSettings`. The container health check uses
`arq --check worker.main.WorkerSettings`, which passes while the worker keeps writing its
health key to Redis.
"""

import os
from typing import ClassVar

from arq.connections import RedisSettings

HARD_TIMEOUT_S = 300  # spec T5: hard limit; the p95 target is 60 s


async def ping(ctx: dict) -> str:
    """Smoke job: proves a job can travel API → Redis → worker. Removed once runs exist."""
    return "pong"


# Phase 2:
#   run_pipeline(ctx, run_id)  claim with attempt bump → pipeline → upload → atomic commit (M9)
#   cron: reaper every minute (lost runs, orphan queued), expiry daily (spec §4.1, M11)


class WorkerSettings:
    functions: ClassVar = [ping]
    redis_settings = RedisSettings.from_dsn(os.environ["REDIS_URL"])
    job_timeout = HARD_TIMEOUT_S
    # ARQ must not retry by itself: our reaper owns retries and the attempt counter
    # (spec §4.1). Two retry mechanisms would let two workers own one run.
    max_tries = 1
    health_check_interval = 10
