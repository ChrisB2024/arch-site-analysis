"""App factory. Real connections are opened in the lifespan. Tests inject fake probes instead,
so they need no running services."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import create_async_engine

from api import health
from api.probes import Probe, db_probe, redis_probe, s3_probe
from api.settings import get_settings


@asynccontextmanager
async def _real_dependencies(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    engine = create_async_engine(settings.database_url.get_secret_value(), pool_pre_ping=True)
    redis = Redis.from_url(settings.redis_url.get_secret_value())
    app.state.probes = {
        "db": db_probe(engine),
        "redis": redis_probe(redis),
        "s3": s3_probe(settings),
    }
    try:
        yield
    finally:
        await redis.aclose()
        await engine.dispose()


def create_app(probes: dict[str, Probe] | None = None) -> FastAPI:
    if probes is None:
        lifespan = _real_dependencies
    else:

        @asynccontextmanager
        async def lifespan(app: FastAPI) -> AsyncIterator[None]:
            app.state.probes = probes
            yield

    # Docs and schema stay off: only /health* may answer without auth (spec S1).
    app = FastAPI(
        title="archiMap API", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.include_router(health.router)
    return app


def app() -> FastAPI:
    """uvicorn entry point: `uvicorn --factory api.main:app`."""
    return create_app()
