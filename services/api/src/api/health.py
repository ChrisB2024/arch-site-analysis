"""Health routes. The only routes without auth (spec S1).

/health        liveness: the process is up. Never touches a dependency.
/health/ready  readiness: every dependency answers within the timeout.

Responses name failed components but never include error text, which could leak
hostnames or credentials.
"""

import logging

import anyio
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from api.probes import Probe

PROBE_TIMEOUT_S = 2.0

log = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


@router.get("/health")
async def liveness() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready")
async def readiness(request: Request) -> JSONResponse:
    probes: dict[str, Probe] = request.app.state.probes
    failed: list[str] = []
    for name, probe in probes.items():
        try:
            with anyio.fail_after(PROBE_TIMEOUT_S):
                await probe()
        except Exception:
            log.warning("readiness probe failed", extra={"component": name}, exc_info=True)
            failed.append(name)
    if failed:
        return JSONResponse({"status": "unavailable", "failed": failed}, status_code=503)
    return JSONResponse({"status": "ok"})
