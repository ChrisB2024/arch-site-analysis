"""One error shape for every route: `{code, message}` (spec §5.3).

Nothing here echoes the request back or includes exception text: a response must never
carry input, hostnames or stack traces (spec S3, §9 failure modes).
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

log = logging.getLogger(__name__)

MESSAGES = {
    400: "The request was refused.",
    401: "Log in to continue.",
    403: "You can't do that.",
    404: "Not found.",
    405: "Method not allowed.",
    422: "The request is not valid.",
    429: "Too many requests. Try again shortly.",
}


def body(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}


def install(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        # fastapi-users puts its code in `detail`: "LOGIN_BAD_CREDENTIALS", or
        # {"code": "REGISTER_INVALID_PASSWORD", "reason": "..."} where the reason is ours.
        default = MESSAGES.get(error.status_code, "The request failed.")
        detail = error.detail
        if isinstance(detail, dict) and "code" in detail:
            raw = detail["code"]  # may be the library's enum
            code = str(getattr(raw, "value", raw)).lower()
            message = str(detail.get("reason", default))
        elif isinstance(detail, str) and detail.isupper():
            code, message = detail.lower(), default
        else:
            code = {401: "unauthenticated", 404: "not_found"}.get(error.status_code, "error")
            message = default
        return JSONResponse(body(code, message), status_code=error.status_code)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, error: RequestValidationError) -> JSONResponse:
        fields = sorted({str(e["loc"][-1]) for e in error.errors() if e.get("loc")})
        return JSONResponse(
            body("invalid_request", "Check: " + ", ".join(fields) if fields else MESSAGES[422]),
            status_code=422,
        )

    @app.exception_handler(Exception)
    async def crashed(request: Request, error: Exception) -> JSONResponse:
        log.exception("unhandled error")
        return JSONResponse(body("internal_error", "Something went wrong."), status_code=500)
