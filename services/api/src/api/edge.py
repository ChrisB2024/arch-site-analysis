"""What every request passes before a route sees it (spec S6, S11, S12).

- S12 One way in: hosted, only requests carrying the web app proxy's secret are served.
  The host's health checks are the exception.
- S6 Rate limits: fixed windows counted in this process (§16-24), per IP on the auth
  routes and per session on run submission and the lot routes (numbers: §16-39).
- S11 No shared caching: a response without its own Cache-Control says `no-store`.

Installed outermost, so a refused request costs almost nothing: the body isn't read.
"""

import hashlib
import hmac
import math
import time
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from api import errors
from api.auth import COOKIE_NAME
from api.settings import Settings

PROXY_HEADER = "x-archimap-proxy"
OPEN_PATHS = frozenset({"/health", "/health/ready"})  # the host's checks come direct
MAX_KEYS = 50_000  # counters kept before expired ones are swept


@dataclass(frozen=True)
class Rule:
    """At most `limit` requests per `window_s` seconds, counted per IP or per session."""

    name: str
    method: str
    path: str
    limit: int
    window_s: int
    per: str  # "ip", or "session" (falls back to the IP when there is no session)
    prefix: bool = False  # match every path that starts with `path`

    def matches(self, method: str, path: str) -> bool:
        if method != self.method:
            return False
        return path.startswith(self.path) if self.prefix else path == self.path


# Spec §16-39. First match wins, so the specific auth routes come before the catch-all.
# Per-IP numbers are high enough for a studio logging in together from one campus address.
RULES: tuple[Rule, ...] = (
    Rule("login", "POST", "/auth/login", 30, 300, "ip"),
    Rule("register", "POST", "/auth/register", 30, 3600, "ip"),
    Rule("mail", "POST", "/auth/forgot-password", 10, 3600, "ip"),
    Rule("mail", "POST", "/auth/request-verify-token", 10, 3600, "ip"),
    Rule("auth", "POST", "/auth/", 60, 3600, "ip", prefix=True),
    Rule("lot-search", "GET", "/lots", 120, 60, "session", prefix=True),
    Rule("lot-outline", "POST", "/lots/outline", 60, 60, "session"),
)
RUN_RULE = Rule("runs", "POST", "", 30, 3600, "session")  # submit and retry, matched below


def _rule_for(method: str, path: str) -> Rule | None:
    if method == "POST" and (
        (path.startswith("/projects/") and path.endswith("/runs"))
        or (path.startswith("/runs/") and path.endswith("/retry"))
    ):
        return RUN_RULE
    return next((rule for rule in RULES if rule.matches(method, path)), None)


class Limiter:
    """Fixed-window counters, in memory. One API process: enough for v1 (§16-24)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._windows: dict[tuple, tuple[float, int, float]] = {}  # key → start, count, window

    def hit(self, key: tuple, limit: int, window_s: float) -> float:
        """Count one request. 0 when it is allowed, else seconds until it would be."""
        now = self.clock()
        start, count, _ = self._windows.get(key, (now, 0, window_s))
        if now - start >= window_s:
            start, count = now, 0
        if count >= limit:
            return max(window_s - (now - start), 0.001)
        self._windows[key] = (start, count + 1, window_s)
        if len(self._windows) > MAX_KEYS:
            self._sweep(now)
        return 0.0

    def _sweep(self, now: float) -> None:
        self._windows = {
            key: entry for key, entry in self._windows.items() if now - entry[0] < entry[2]
        }


def _proxied(request: Request, secret: str | None) -> bool:
    if secret is None:
        return False
    sent = request.headers.get(PROXY_HEADER, "")
    return hmac.compare_digest(sent.encode(), secret.encode())


def client_ip(request: Request, trusted: bool) -> str:
    """The student's address. Only a request that came through our own proxy (S12) may
    name it in X-Forwarded-For: Vercel overwrites that header with the real client
    address, so the first entry is theirs. Anything else is the connecting peer."""
    if trusted:
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        if forwarded:
            return forwarded
    return request.client.host if request.client else "unknown"


def _session_key(request: Request) -> str | None:
    token = request.cookies.get(COOKIE_NAME)
    return hashlib.sha256(token.encode()).hexdigest()[:32] if token else None


def install(app: FastAPI, settings: Settings) -> None:
    secret = settings.proxy_secret.get_secret_value() if settings.proxy_secret else None
    limiter = Limiter()
    app.state.limiter = limiter

    @app.middleware("http")
    async def rate_limits(request: Request, call_next) -> Response:
        rule = _rule_for(request.method, request.url.path) if settings.rate_limits else None
        if rule is not None:
            trusted = _proxied(request, secret)
            who = _session_key(request) if rule.per == "session" else None
            key = (
                (rule.name, "session", who)
                if who
                else (rule.name, "ip", client_ip(request, trusted))
            )
            wait = limiter.hit(key, rule.limit, rule.window_s)
            if wait:
                minutes = math.ceil(wait / 60)
                return JSONResponse(
                    errors.body(
                        "rate_limited",
                        "Too many tries. Wait a minute and try again."
                        if minutes <= 1
                        else f"Too many tries. Try again in {minutes} minutes.",
                    ),
                    status_code=429,
                    headers={"Retry-After": str(math.ceil(wait)), "Cache-Control": "no-store"},
                )
        return await call_next(request)

    @app.middleware("http")
    async def one_way_in(request: Request, call_next) -> Response:
        if (
            secret is not None
            and request.url.path not in OPEN_PATHS
            and not _proxied(request, secret)
        ):
            return JSONResponse(
                errors.body("direct_access", "Use archiMap through its web app."),
                status_code=403,
                headers={"Cache-Control": "no-store"},
            )
        response = await call_next(request)
        if "cache-control" not in response.headers:
            response.headers["Cache-Control"] = "no-store"
        return response
