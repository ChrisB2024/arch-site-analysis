"""App factory.

- `create_app()` is the real app: settings from the environment, real connections opened
  in the lifespan.
- `create_app(settings=..., mailer=...)` is the real app against a test database.
- `create_app(probes=...)` alone is a bare app for the health tests: no database at all.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.ext.asyncio import create_async_engine

from api import auth, coverage, edge, errors, health, lots, projects, runs, storage, usage
from api.probes import Probe, db_probe, s3_probe
from api.settings import Settings, get_settings
from sitekit.extent import data_area
from sitekit.lots import LotIndex
from sitekit.sources.snapshot import Snapshot

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
MAX_BODY_BYTES = 64 * 1024  # spec §5.3


class BodyCap:
    """Refuse request bodies over the cap before any route sees them (spec §5.3, §10.2).

    A declared Content-Length over the cap is refused at once. Otherwise the body is read
    here, at most one byte past the cap, and replayed to the app: so a body that lies
    about its length, or declares none, is cut off at the same point.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        too_large = JSONResponse(
            errors.body("body_too_large", "The request is too large."), status_code=413
        )
        declared = dict(scope["headers"]).get(b"content-length")
        if declared is not None and (not declared.isdigit() or int(declared) > MAX_BODY_BYTES):
            return await too_large(scope, receive, send)

        chunks, size, more = [], 0, True
        while more:
            message = await receive()
            if message["type"] != "http.request":
                return None  # the client went away
            chunks.append(message.get("body", b""))
            size += len(chunks[-1])
            more = message.get("more_body", False)
            if size > MAX_BODY_BYTES:
                return await too_large(scope, receive, send)

        replayed = False

        async def replay():
            nonlocal replayed
            if replayed:
                return await receive()  # only disconnects from here on
            replayed = True
            return {"type": "http.request", "body": b"".join(chunks), "more_body": False}

        await self.app(scope, replay, send)


def create_app(
    probes: dict[str, Probe] | None = None,
    settings: Settings | None = None,
    mailer: auth.Mailer | None = None,
    store: storage.Reader | None = None,
) -> FastAPI:
    bare = probes is not None and settings is None
    if not bare and settings is None:
        settings = get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if bare:
            app.state.probes = probes
            yield
            return
        engine = create_async_engine(settings.database_url.get_secret_value(), pool_pre_ping=True)
        app.state.engine = engine
        app.state.settings = settings
        app.state.mailer = mailer or auth.mailer_for(settings)
        app.state.store = store or storage.S3Reader(settings)
        # Opening verifies every file against the manifest: a tampered or half-copied
        # snapshot stops the API from starting (spec §9 failure modes).
        app.state.snapshot = Snapshot.open(settings.snapshot_dir)
        # Where projects may be drawn: only where a run will find data (spec §5.2).
        app.state.coverage = data_area(app.state.snapshot)
        # The tax lots a student can pick as their site, held in memory (spec §5.6, §16-35).
        app.state.lots = LotIndex.for_snapshot(app.state.snapshot, app.state.coverage)
        app.state.probes = (
            probes if probes is not None else {"db": db_probe(engine), "s3": s3_probe(settings)}
        )
        try:
            yield
        finally:
            await engine.dispose()

    # Docs and schema stay off: they would describe the API to anyone (spec S1).
    app = FastAPI(
        title="archiMap API", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )
    errors.install(app)
    app.include_router(health.router)
    if bare:
        return app

    web_origin = settings.web_origin

    @app.middleware("http")
    async def same_origin_writes(request: Request, call_next) -> Response:
        """CSRF (spec §10.1 B1): a write must come from our own web origin. Browsers set
        `Origin` on every such request and scripts on other sites can't forge it."""
        if request.method not in SAFE_METHODS and request.headers.get("origin") != web_origin:
            return JSONResponse(
                errors.body("bad_origin", "This request didn't come from the app."),
                status_code=403,
            )
        return await call_next(request)

    app.add_middleware(BodyCap)
    # Outermost: refuse direct traffic and count requests before any body is read.
    edge.install(app, settings)

    users, backend = auth.build(cookie_secure=settings.cookie_secure)
    app.state.current_user = users.current_user(active=True, verified=True)
    app.include_router(
        users.get_auth_router(backend, requires_verification=True), prefix="/auth", tags=["auth"]
    )
    app.include_router(
        users.get_register_router(auth.UserRead, auth.UserCreate), prefix="/auth", tags=["auth"]
    )
    app.include_router(users.get_verify_router(auth.UserRead), prefix="/auth", tags=["auth"])
    app.include_router(users.get_reset_password_router(), prefix="/auth", tags=["auth"])

    @app.get("/auth/me", response_model=auth.UserRead, tags=["auth"])
    async def me(user: Annotated[auth.User, Depends(app.state.current_user)]) -> auth.User:
        return user

    app.include_router(projects.router(app.state.current_user))
    app.include_router(runs.router(app.state.current_user))
    app.include_router(usage.router(app.state.current_user))
    app.include_router(coverage.router(app.state.current_user))
    app.include_router(lots.router(app.state.current_user))
    return app


def app() -> FastAPI:
    """uvicorn entry point: `uvicorn --factory api.main:app`."""
    return create_app()
