"""This month's runs (spec §5.3 `GET /usage`), counted exactly as the quota hold counts
them (spec §6.2): runs created this month in New York whose status is charged. A failed
run is free, so it never appears here.
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import bindparam, text

from api import auth
from api.quota import period_start
from sitekit.runstate import CHARGED


class UsageOut(BaseModel):
    runs_left: int
    runs_limit: int
    period_end: datetime
    max_area_km2: float


def next_period(start: datetime) -> datetime:
    """The first instant of the month after `start` (an aware New York datetime)."""
    return (start.replace(day=28) + timedelta(days=4)).replace(day=1)


def router(current_user: Any) -> APIRouter:
    routes = APIRouter(tags=["usage"])
    Caller = Annotated[auth.User, Depends(current_user)]

    @routes.get("/usage", response_model=UsageOut)
    async def usage(user: Caller, request: Request) -> UsageOut:
        start = period_start(datetime.now(UTC))
        async with request.app.state.engine.begin() as conn:
            plan = (
                (
                    await conn.execute(
                        text("SELECT runs_per_month, max_area_m2 FROM plans WHERE id = :id"),
                        {"id": user.plan_id},
                    )
                )
                .mappings()
                .one()
            )
            used = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM runs WHERE user_id = :user_id "
                        "AND created_at >= :start AND status::text IN :charged"
                    ).bindparams(bindparam("charged", expanding=True)),
                    {
                        "user_id": user.id,
                        "start": start,
                        "charged": sorted(s.value for s in CHARGED),
                    },
                )
            ).scalar_one()
        return UsageOut(
            runs_left=max(0, plan["runs_per_month"] - used),
            runs_limit=plan["runs_per_month"],
            period_end=next_period(start),
            max_area_km2=plan["max_area_m2"] / 1e6,
        )

    return routes
