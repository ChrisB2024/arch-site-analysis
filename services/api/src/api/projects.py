"""Project routes (spec §5.3): a named analysis area, owned by one student.

- Every query is scoped to the caller's id, taken from the session (spec S2). A project
  that isn't the caller's is indistinguishable from one that doesn't exist: 404.
- The polygons go through `sitekit.geometry.validate`, the same code the CLI and the
  worker use (spec §5.2). What is stored is the validated, rounded polygon, never the
  bytes that were sent.
"""

import json
import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import text

from api import auth
from sitekit.geometry import ErrorCode, Limits, ValidationError, validate

MAX_LISTED = 200
_SELECT = (
    "SELECT id, name, area_m2, ST_AsGeoJSON(boundary, 7) AS boundary, "
    "ST_AsGeoJSON(site, 7) AS site, created_at FROM projects"
)

# What the student reads when a polygon is refused. `{field}` is "outline" or "site lot".
MESSAGES = {
    ErrorCode.NOT_POLYGON: "The {field} isn't a closed shape. Redraw it.",
    ErrorCode.HAS_HOLES: "The {field} can't have holes.",
    ErrorCode.TOO_MANY_VERTICES: "The {field} has too many points. Simplify it.",
    ErrorCode.REPEATED_VERTEX: "The {field} has two points in the same place. Redraw it.",
    ErrorCode.SELF_INTERSECTION: "The {field} crosses itself. Redraw it.",
    ErrorCode.TOO_SMALL: "The {field} is too small.",
    ErrorCode.TOO_LARGE: "The {field} is larger than your plan allows.",
    ErrorCode.OUT_OF_COVERAGE: "The {field} is outside the area we have data for.",
    ErrorCode.SITE_OUTSIDE_BOUNDARY: "The {field} must be inside the outline.",
}
FIELD_NAMES = {"boundary": "outline", "site": "site lot"}


class ProjectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    # Untrusted GeoJSON, exactly as received: sitekit decides what is acceptable.
    boundary: Any
    site: Any = None


class ProjectOut(BaseModel):
    id: uuid.UUID
    name: str
    area_km2: float
    boundary: dict
    site: dict | None
    created_at: datetime


def _out(row: Any) -> ProjectOut:
    return ProjectOut(
        id=row["id"],
        name=row["name"],
        area_km2=round(float(row["area_m2"]) / 1e6, 4),
        boundary=json.loads(row["boundary"]),
        site=json.loads(row["site"]) if row["site"] else None,
        created_at=row["created_at"],
    )


def _not_found() -> HTTPException:
    return HTTPException(status_code=404)


def _id(raw: str) -> uuid.UUID:
    """A malformed id is just an id that doesn't exist (spec §5.3: these routes only 404)."""
    try:
        return uuid.UUID(raw)
    except ValueError:
        raise _not_found() from None


def router(current_user: Any) -> APIRouter:
    routes = APIRouter(prefix="/projects", tags=["projects"])
    Caller = Annotated[auth.User, Depends(current_user)]

    @routes.post("", status_code=201, response_model=ProjectOut)
    async def create(body: ProjectIn, user: Caller, request: Request) -> ProjectOut:
        state = request.app.state
        async with state.engine.begin() as conn:
            max_area = (
                await conn.execute(
                    text("SELECT max_area_m2 FROM plans WHERE id = :id"), {"id": user.plan_id}
                )
            ).scalar_one()
            try:
                site = validate(
                    body.boundary,
                    site=body.site,
                    limits=Limits(max_area_m2=float(max_area)),
                    coverage=state.coverage,
                )
            except ValidationError as error:
                message = MESSAGES[error.code].format(field=FIELD_NAMES[error.field])
                raise HTTPException(
                    status_code=422, detail={"code": error.code.value, "reason": message}
                ) from None
            row = (
                (
                    await conn.execute(
                        text(
                            "INSERT INTO projects (user_id, name, area_m2, boundary, site) "
                            "VALUES (:user_id, :name, :area_m2, ST_GeomFromWKB(:boundary, 4326), "
                            "ST_GeomFromWKB(:site, 4326)) RETURNING id"
                        ),
                        {
                            "user_id": user.id,
                            "name": body.name,
                            "area_m2": site.area_m2,
                            "boundary": site.boundary.wkb,
                            "site": site.site.wkb if site.site is not None else None,
                        },
                    )
                )
                .mappings()
                .one()
            )
            created = (
                (await conn.execute(text(f"{_SELECT} WHERE id = :id"), {"id": row["id"]}))
                .mappings()
                .one()
            )
        return _out(created)

    @routes.get("", response_model=list[ProjectOut])
    async def list_mine(user: Caller, request: Request) -> list[ProjectOut]:
        async with request.app.state.engine.begin() as conn:
            rows = (
                await conn.execute(
                    text(
                        f"{_SELECT} WHERE user_id = :user_id AND deleted_at IS NULL "
                        "ORDER BY created_at DESC, id LIMIT :limit"
                    ),
                    {"user_id": user.id, "limit": MAX_LISTED},
                )
            ).mappings()
            return [_out(row) for row in rows]

    @routes.get("/{project_id}", response_model=ProjectOut)
    async def get(project_id: str, user: Caller, request: Request) -> ProjectOut:
        async with request.app.state.engine.begin() as conn:
            row = (
                (
                    await conn.execute(
                        text(
                            f"{_SELECT} WHERE id = :id AND user_id = :user_id "
                            "AND deleted_at IS NULL"
                        ),
                        {"id": _id(project_id), "user_id": user.id},
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            raise _not_found()
        return _out(row)

    @routes.delete("/{project_id}", status_code=204)
    async def delete(project_id: str, user: Caller, request: Request) -> Response:
        # Soft delete (spec §4.3). Phase 2 storage step: also delete its runs' files.
        async with request.app.state.engine.begin() as conn:
            result = await conn.execute(
                text(
                    "UPDATE projects SET deleted_at = now() "
                    "WHERE id = :id AND user_id = :user_id AND deleted_at IS NULL"
                ),
                {"id": _id(project_id), "user_id": user.id},
            )
        if result.rowcount == 0:
            raise _not_found()
        return Response(status_code=204)

    return routes
