"""Run routes (spec §5.3): submit a run, read one or a project's list, download its files,
retry a failed one.

- Submitting is `quota.hold_run`: the run row, the quota check and the "enqueue" are one
  transaction (spec §6.2). This file only turns HTTP into its arguments and its refusals
  into status codes.
- Every query is scoped to the caller's id (spec S2). Someone else's run, a run whose
  project was deleted, and a malformed id are all the same 404.
- Files are streamed through the API, to the logged-in owner only (spec S5). The store is
  never exposed to the browser.
- Options are checked by the pipeline's own rules (`sitekit.pipeline.Options`, spec §8)
  before anything is held, so a run the worker would refuse is never queued or charged.
"""

import hashlib
import json
import uuid
from collections import defaultdict
from datetime import datetime
from typing import Annotated, Any, Literal

import anyio
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from api import auth, quota
from sitekit import pipeline
from sitekit.runstate import Status
from sitekit.sources.snapshot import public_license

# What is built so far (spec §5.3). A test keeps these equal to the pipeline's.
Layer = Literal["site_base", "solid_void"]
Format = Literal["dxf", "3dm", "svg", "png", "pdf"]
Style = Literal["plain"]
# What a client may send as a key: 1 to 128 visible ASCII characters (a UUID fits).
KEY_PATTERN = r"^[\x21-\x7e]{1,128}$"

# Only a finished run has files. An expired run's files are already deleted (spec §4.1).
DOWNLOADABLE = (Status.SUCCEEDED.value, Status.PARTIAL.value)
MEDIA_TYPES = {
    "dxf": "image/vnd.dxf",
    "3dm": "model/vnd.3dm",
    "svg": "image/svg+xml",
    "png": "image/png",
    "pdf": "application/pdf",
}
MAX_LISTED = 20  # a project's runs, newest first
_RUN = (
    "SELECT r.id, r.status::text AS status, r.progress, r.missing, r.error_code, "
    "r.created_at, r.options FROM runs r JOIN projects p ON p.id = r.project_id"
)

REFUSALS = {
    quota.QuotaExceeded: (403, "quota_exceeded", "You've used all of this month's runs."),
    quota.AreaExceedsPlan: (403, "area_exceeds_plan", "The area is larger than your plan allows."),
    quota.IdempotencyConflict: (
        409,
        "idempotency_conflict",
        "This request was already sent with different options.",
    ),
}


class RunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    layers: list[Layer] = Field(default_factory=list, max_length=8)
    formats: list[Format] = Field(min_length=1, max_length=8)
    unit: Literal["m", "ft"] = "ft"  # spec §16-2
    style: Style | None = None  # `plain` when the run has a diagram


class Submitted(BaseModel):
    run_id: uuid.UUID


class RunOut(BaseModel):
    id: uuid.UUID
    status: str
    progress: int
    created_at: datetime
    layers: list[str]
    formats: list[str]
    unit: str
    style: str | None
    missing: list[dict[str, str]]
    error_code: str | None
    artifacts: list[dict[str, Any]]
    sources: list[dict[str, str]]


def canonical(body: RunIn) -> dict:
    """One spelling per request, so the same choices always hash the same: `site_base` is
    always there, and order and repeats in the lists don't matter. `style` is kept only
    when there is a diagram to style; without one it changes nothing (spec §5.3).

    Raises ValueError, naming what to fix, for options the pipeline refuses (spec §8)."""
    layers = sorted({pipeline.SITE_BASE, *body.layers})
    formats = sorted(set(body.formats))
    checked = pipeline.Options(
        formats=tuple(formats), unit=body.unit, layers=tuple(layers), style=body.style or "plain"
    )
    options: dict[str, Any] = {"layers": layers, "formats": formats, "unit": body.unit}
    if checked.diagrams:
        options["style"] = checked.style
    return options


def options_hash(options: dict, retry_of: uuid.UUID | None = None) -> str:
    """sha256 of the canonical request. A retry hashes the run it retries too, so a key
    used for the first submit can't be replayed as its retry."""
    payload: dict[str, Any] = {"options": options}
    if retry_of is not None:
        payload["retry_of"] = str(retry_of)
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


# What the student reads when the pipeline refuses the options (spec §8), by the word its
# message starts with. Only these two rules can be reached: the types above refuse the rest.
REASONS = {
    "format": "SVG, PNG and PDF are diagram sheets: pick a diagram too.",
    "diagram": "A diagram comes as a sheet: pick SVG, PNG or PDF too.",
}


def _reason(refused: ValueError) -> str:
    rule = str(refused).partition(":")[0]
    return REASONS.get(rule, "These options can't be combined.")


def _not_found() -> HTTPException:
    return HTTPException(status_code=404)


def _id(raw: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except ValueError:
        raise _not_found() from None


def _missing(stored: Any) -> list[dict[str, str]]:
    """`missing` as the payload shape `[{layer, reason}]`. A bare layer name (what the
    pipeline reports today) gets the one reason a snapshot can have for it."""
    items = json.loads(stored) if isinstance(stored, str) else stored
    return [
        item if isinstance(item, dict) else {"layer": str(item), "reason": "no_coverage"}
        for item in items
    ]


def _file_url(run_id: uuid.UUID, layer: str, kind: str) -> str:
    """The site base keeps its Phase 2 path; a sheet's path names its diagram too."""
    if layer == pipeline.SITE_BASE:
        return f"/runs/{run_id}/files/{kind}"
    return f"/runs/{run_id}/files/{layer}/{kind}"


def _json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


async def _with_files_and_sources(conn: Any, rows: list) -> list[RunOut]:
    """Runs in the payload shape, their files and credits read in two queries for all."""
    ids = [row["id"] for row in rows]
    files: dict[uuid.UUID, list] = defaultdict(list)
    credits: dict[uuid.UUID, list] = defaultdict(list)
    if ids:
        found = await conn.execute(
            text(
                "SELECT run_id, layer, kind::text AS kind, bytes, sha256 FROM artifacts "
                "WHERE run_id = ANY(:ids) "
                "ORDER BY layer <> 'site_base', layer, kind::text"
            ),
            {"ids": ids},
        )
        for file in found.mappings():
            files[file["run_id"]].append(file)
        found = await conn.execute(
            text(
                "SELECT rs.run_id, s.id, s.version, s.license, s.attribution "
                "FROM run_sources rs "
                "JOIN sources s ON s.id = rs.source_id AND s.version = rs.source_version "
                "WHERE rs.run_id = ANY(:ids) ORDER BY s.id"
            ),
            {"ids": ids},
        )
        for source in found.mappings():
            credit = {k: source[k] for k in ("id", "version", "license", "attribution")}
            credit["license"] = public_license(credit["license"])  # as students see it (§5.5)
            credits[source["run_id"]].append(credit)
    out = []
    for row in rows:
        options = _json(row["options"]) or {}
        out.append(
            RunOut(
                id=row["id"],
                status=row["status"],
                progress=row["progress"],
                created_at=row["created_at"],
                layers=list(options.get("layers", [pipeline.SITE_BASE])),
                formats=list(options.get("formats", [])),
                unit=options.get("unit", "ft"),
                style=options.get("style"),
                missing=_missing(row["missing"]),
                error_code=row["error_code"],
                artifacts=[
                    {
                        "layer": file["layer"],
                        "kind": file["kind"],
                        "url": _file_url(row["id"], file["layer"], file["kind"]),
                        "bytes": file["bytes"],
                        "sha256": file["sha256"],
                    }
                    for file in (files[row["id"]] if row["status"] in DOWNLOADABLE else [])
                ],
                sources=credits[row["id"]],
            )
        )
    return out


def router(current_user: Any) -> APIRouter:
    routes = APIRouter(tags=["runs"])
    Caller = Annotated[auth.User, Depends(current_user)]
    Key = Annotated[str, Header(alias="Idempotency-Key", pattern=KEY_PATTERN)]

    async def hold(request: Request, user: auth.User, **arguments: Any) -> Submitted:
        state = request.app.state
        try:
            held = await quota.hold_run(
                state.engine, user_id=user.id, snapshot=state.snapshot.label, **arguments
            )
        except quota.ProjectNotFound:
            raise _not_found() from None
        except tuple(REFUSALS) as refusal:
            status, code, reason = REFUSALS[type(refusal)]
            raise HTTPException(
                status_code=status, detail={"code": code, "reason": reason}
            ) from None
        return Submitted(run_id=held.run_id)

    @routes.post("/projects/{project_id}/runs", status_code=202, response_model=Submitted)
    async def submit(
        project_id: str, body: RunIn, key: Key, user: Caller, request: Request
    ) -> Submitted:
        try:
            options = canonical(body)
        except ValueError as refused:
            # The message names an option, never echoes input: every value reaching the
            # pipeline's rules already passed the Literal types above (spec S3).
            raise HTTPException(
                status_code=422, detail={"code": "invalid_options", "reason": _reason(refused)}
            ) from None
        return await hold(
            request,
            user,
            project_id=_id(project_id),
            options=options,
            options_hash=options_hash(options),
            idempotency_key=key,
        )

    @routes.get("/projects/{project_id}/runs", response_model=list[RunOut])
    async def list_for_project(project_id: str, user: Caller, request: Request) -> list[RunOut]:
        async with request.app.state.engine.begin() as conn:
            owned = (
                await conn.execute(
                    text(
                        "SELECT 1 FROM projects WHERE id = :id AND user_id = :user_id "
                        "AND deleted_at IS NULL"
                    ),
                    {"id": _id(project_id), "user_id": user.id},
                )
            ).first()
            if owned is None:
                raise _not_found()
            rows = (
                (
                    await conn.execute(
                        text(
                            f"{_RUN} WHERE r.project_id = :id AND r.user_id = :user_id "
                            "ORDER BY r.created_at DESC, r.id LIMIT :limit"
                        ),
                        {"id": _id(project_id), "user_id": user.id, "limit": MAX_LISTED},
                    )
                )
                .mappings()
                .all()
            )
            return await _with_files_and_sources(conn, rows)

    @routes.get("/runs/{run_id}", response_model=RunOut)
    async def get(run_id: str, user: Caller, request: Request) -> RunOut:
        async with request.app.state.engine.begin() as conn:
            rows = (
                (
                    await conn.execute(
                        text(
                            f"{_RUN} WHERE r.id = :id AND r.user_id = :user_id "
                            "AND p.deleted_at IS NULL"
                        ),
                        {"id": _id(run_id), "user_id": user.id},
                    )
                )
                .mappings()
                .all()
            )
            if not rows:
                raise _not_found()
            (run,) = await _with_files_and_sources(conn, rows)
            return run

    async def send(
        run_id: str, layer: str, kind: str, user: auth.User, request: Request
    ) -> Response:
        """One finished file, to its owner. The storage key comes from the database row.
        The header carries no file name: the web app names the file from the project name
        in the student's own browser, so no user input reaches a header we write (S4)."""
        state = request.app.state
        async with state.engine.begin() as conn:
            file = (
                (
                    await conn.execute(
                        text(
                            "SELECT a.storage_key, a.layer, a.kind::text AS kind FROM artifacts a "
                            "JOIN runs r ON r.id = a.run_id "
                            "JOIN projects p ON p.id = r.project_id "
                            "WHERE r.id = :id AND r.user_id = :user_id "
                            "AND p.deleted_at IS NULL AND a.layer = :layer "
                            "AND a.kind::text = :kind "
                            "AND r.status::text = ANY(:downloadable)"
                        ),
                        {
                            "id": _id(run_id),
                            "user_id": user.id,
                            "layer": layer,
                            "kind": kind,
                            "downloadable": list(DOWNLOADABLE),
                        },
                    )
                )
                .mappings()
                .first()
            )
            if file is None:
                raise _not_found()
            await conn.execute(
                text(
                    "INSERT INTO usage_events (user_id, run_id, kind, detail) "
                    "VALUES (:user_id, :run_id, 'artifact_downloaded', CAST(:detail AS jsonb))"
                ),
                {
                    "user_id": user.id,
                    "run_id": _id(run_id),
                    "detail": json.dumps({"layer": file["layer"], "kind": file["kind"]}),
                },
            )
        # boto3 is synchronous: keep it off the event loop.
        data = await anyio.to_thread.run_sync(state.store.get, file["storage_key"])
        return Response(
            data,
            media_type=MEDIA_TYPES.get(file["kind"], "application/octet-stream"),
            headers={
                "Content-Disposition": "attachment",
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
                # An SVG opened from here can't run anything, whatever is in it (B6).
                "Content-Security-Policy": "sandbox; default-src 'none'",
            },
        )

    @routes.get("/runs/{run_id}/files/{kind}")
    async def download(run_id: str, kind: str, user: Caller, request: Request) -> Response:
        """A site base file."""
        return await send(run_id, pipeline.SITE_BASE, kind, user, request)

    @routes.get("/runs/{run_id}/files/{layer}/{kind}")
    async def download_sheet(
        run_id: str, layer: str, kind: str, user: Caller, request: Request
    ) -> Response:
        """A diagram's sheet. The site base has only the short path, so each file has one."""
        if layer == pipeline.SITE_BASE:
            raise _not_found()
        return await send(run_id, layer, kind, user, request)

    @routes.post("/runs/{run_id}/retry", status_code=202, response_model=Submitted)
    async def retry(run_id: str, key: Key, user: Caller, request: Request) -> Submitted:
        """A retry is a new run with the failed one's project and options (spec §4.1). It
        goes through the same hold as any submit, so it needs a free credit like any other."""
        async with request.app.state.engine.begin() as conn:
            failed = (
                (
                    await conn.execute(
                        text(
                            "SELECT id, project_id, status, options FROM runs "
                            "WHERE id = :id AND user_id = :user_id"
                        ),
                        {"id": _id(run_id), "user_id": user.id},
                    )
                )
                .mappings()
                .first()
            )
        if failed is None:
            raise _not_found()
        if failed["status"] != Status.FAILED.value:
            raise HTTPException(
                status_code=409,
                detail={"code": "not_failed", "reason": "Only a failed run can be retried."},
            )
        options = _json(failed["options"])
        return await hold(
            request,
            user,
            project_id=failed["project_id"],
            options=options,
            options_hash=options_hash(options, retry_of=failed["id"]),
            idempotency_key=key,
            retry_of=failed["id"],
        )

    return routes
