"""The only HTTP client snapshot builds use: allowlisted hosts, HTTPS, timeouts, size caps."""

import json
import time
import urllib.parse
import urllib.request

from sitekit import __version__
from sitekit.sources.registry import ALLOWED_HOSTS

USER_AGENT = f"sitekit/{__version__} (archiMap snapshot builder)"
MAX_BYTES = 64 * 1024 * 1024
TIMEOUT_S = 60
RETRIES = 3


class FetchError(RuntimeError):
    pass


def check_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS:
        raise FetchError(f"refusing to fetch {parts.scheme}://{parts.hostname}: not allowlisted")
    return url


def get_bytes(url: str, params: dict[str, str] | None = None) -> bytes:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    check_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310  https + allowlist checked above
    for attempt in range(1, RETRIES + 1):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310
                body = response.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise FetchError(f"response over {MAX_BYTES} bytes: {url}")
            return body
        except (OSError, TimeoutError) as error:
            if attempt == RETRIES:
                raise FetchError(f"{url}: {error}") from error
            time.sleep(2**attempt)
    raise AssertionError("unreachable")


def get_json(url: str, params: dict[str, str] | None = None) -> dict:
    return json.loads(get_bytes(url, params))
