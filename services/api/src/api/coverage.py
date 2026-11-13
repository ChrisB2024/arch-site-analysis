"""Where a student can draw (spec §5.2): the data area, for the map to show before anyone
draws. Projects outside it are refused with `out_of_coverage`, so the map and the API
always agree on the same shape.
"""

from typing import Annotated, Any

import shapely
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from shapely.geometry import mapping

from api import auth

# Display only: about 5 m. The API checks projects against the exact shape.
SIMPLIFY_DEG = 0.00005


class CoverageOut(BaseModel):
    data_area: dict
    snapshot: str


def router(current_user: Any) -> APIRouter:
    routes = APIRouter(tags=["coverage"])
    Caller = Annotated[auth.User, Depends(current_user)]

    @routes.get("/coverage", response_model=CoverageOut)
    async def coverage(user: Caller, request: Request) -> CoverageOut:
        state = request.app.state
        shape = state.coverage.simplify(SIMPLIFY_DEG, preserve_topology=True)
        shape = shapely.set_precision(shape, 1e-6)  # ~10 cm: plenty for a map outline
        return CoverageOut(data_area=mapping(shape), snapshot=state.snapshot.label)

    return routes
