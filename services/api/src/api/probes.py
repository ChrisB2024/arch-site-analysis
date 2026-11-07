"""Readiness probes: one small async check per dependency.

Each probe raises on failure. The health route runs them with a timeout, so a slow dependency
can't hang the check (spec §9 failure modes: "Slow").
"""

from collections.abc import Awaitable, Callable

import anyio
import boto3
from botocore.config import Config
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from api.settings import Settings

Probe = Callable[[], Awaitable[None]]


def db_probe(engine: AsyncEngine) -> Probe:
    async def check() -> None:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    return check


def redis_probe(client: Redis) -> Probe:
    async def check() -> None:
        await client.ping()

    return check


def s3_probe(settings: Settings) -> Probe:
    client = boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        region_name=settings.s3_region,
        aws_access_key_id=settings.s3_access_key.get_secret_value(),
        aws_secret_access_key=settings.s3_secret_key.get_secret_value(),
        config=Config(connect_timeout=2, read_timeout=2, retries={"max_attempts": 1}),
    )

    async def check() -> None:
        # boto3 is synchronous: run it in a thread so it can't block the event loop.
        await anyio.to_thread.run_sync(lambda: client.head_bucket(Bucket=settings.s3_bucket))

    return check
