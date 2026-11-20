"""Lot routes (spec §5.6): find the site by its address or by clicking it, and turn the
picked lots into a project's `site` and `boundary`.

- Read-only: nothing here is stored. `POST /projects` still decides what is saved, and
  validates it again.
- Of a tax record, only the address, municipality, block and lot leave the API (spec S10).
- The lots come from `app.state.lots`, built from the snapshot when the API starts.
"""

import math
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from shapely.geometry import Polygon, mapping
from sqlalchemy import text

from api import auth
from sitekit.geometry import Limits
from sitekit.lots import MAX_CONTEXT_M, MAX_IN_VIEW, MAX_LOTS, MIN_CONTEXT_M, Lot, LotError

MAX_QUERY = 200  # characters: longer than any address
DISPLAY_DECIMALS = 6  # about 10 cm: plenty to draw a lot, and a third smaller to send

# What a student reads when picked lots can't become a site.
MESSAGES = {
    "unknown_lot": "That lot isn't available here. Search again, or pick it on the map.",
    "too_many_lots": f"A site can have at most {MAX_LOTS} lots.",
    "bad_context": "Pick how much to include around the lot.",
    "lots_not_adjacent": "These lots don't touch. Pick lots that share an edge.",
    "too_large": "That's more than your plan allows. Include less around the lot.",
    "lot_unusable": "We can't make a site from this lot. Pick another, or draw the outline.",
}

LotId = Annotated[
    str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$")
]


class OutlineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lot_ids: list[LotId] = Field(min_length=1, max_length=MAX_LOTS)
    context_m: float = Field(ge=MIN_CONTEXT_M, le=MAX_CONTEXT_M, allow_inf_nan=False)


class OutlineOut(BaseModel):
    site: dict
    boundary: dict
    site_area_m2: float
    boundary_area_m2: float


def _shape(poly: Polygon) -> dict:
    ring = [
        [round(x, DISPLAY_DECIMALS), round(y, DISPLAY_DECIMALS)] for x, y in poly.exterior.coords
    ]
    return {"type": "Polygon", "coordinates": [ring]}


def lot_out(lot: Lot) -> dict[str, Any]:
    """A lot as a student may see it (spec §5.6, S10)."""
    return {
        "id": lot.id,
        "address": lot.address,
        "also": lot.also,
        "place": lot.place,
        "block": lot.block,
        "lot": lot.lot,
        "area_m2": lot.area_m2,
        "outline": _shape(lot.outline),
    }


def _bbox(raw: str) -> tuple[float, float, float, float]:
    """`west,south,east,north` in degrees, or 422."""
    try:
        values = tuple(float(part) for part in raw.split(","))
    except ValueError:
        values = ()
    ok = (
        len(values) == 4
        and all(math.isfinite(v) for v in values)
        and -180 <= values[0] < values[2] <= 180
        and -90 <= values[1] < values[3] <= 90
    )
    if not ok:
        raise HTTPException(
            status_code=422,
            detail={"code": "bad_bbox", "reason": "Send the map view as west,south,east,north."},
        )
    return values  # type: ignore[return-value]  # four floats, checked above


def router(current_user: Any) -> APIRouter:
    routes = APIRouter(prefix="/lots", tags=["lots"])
    Caller = Annotated[auth.User, Depends(current_user)]

    @routes.get("")
    async def in_view(
        user: Caller,
        request: Request,
        bbox: Annotated[str, Query(max_length=120)],
    ) -> dict[str, Any]:
        found = request.app.state.lots.in_view(_bbox(bbox), limit=MAX_IN_VIEW)
        if found is None:
            return {"lots": [], "truncated": True}
        return {"lots": [lot_out(lot) for lot in found], "truncated": False}

    @routes.get("/search")
    async def search(
        user: Caller,
        request: Request,
        q: Annotated[str, Query(max_length=MAX_QUERY)] = "",
    ) -> dict[str, Any]:
        return {"lots": [lot_out(lot) for lot in request.app.state.lots.search(q)]}

    @routes.post("/outline", response_model=OutlineOut)
    async def outline(body: OutlineIn, user: Caller, request: Request) -> OutlineOut:
        state = request.app.state
        async with state.engine.begin() as conn:
            max_area = (
                await conn.execute(
                    text("SELECT max_area_m2 FROM plans WHERE id = :id"), {"id": user.plan_id}
                )
            ).scalar_one()
        try:
            proposal = state.lots.outline(
                body.lot_ids, body.context_m, Limits(max_area_m2=float(max_area))
            )
        except LotError as error:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": error.code,
                    "reason": MESSAGES.get(error.code, MESSAGES["lot_unusable"]),
                },
            ) from None
        return OutlineOut(
            site=mapping(proposal.site),
            boundary=mapping(proposal.boundary),
            site_area_m2=proposal.site_area_m2,
            boundary_area_m2=proposal.boundary_area_m2,
        )

    return routes
