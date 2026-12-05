"""Small HTTP helper for the metadata sources: JSON GET with a proper
User-Agent, timeouts, polite pacing per source, and readable errors.

Only the standard library is used (urllib), so there is nothing extra to
install in the image.
"""

from __future__ import annotations

import base64
import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from dataclasses import dataclass, field

from glossbox import __version__

log = logging.getLogger("glossbox.metadata")

USER_AGENT = f"Glossbox/{__version__} (self-hosted comic and magazine library)"
TIMEOUT = 30


class SourceError(Exception):
    """A metadata source could not be used (not configured, refused, down...)."""


class RateLimited(SourceError):
    """The source said to slow down; `retry_after` is in seconds if it said."""

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


@dataclass
class Pace:
    """Keeps requests to one source within its limits.

    min_interval: seconds between requests.
    per_window: (count, seconds) limits, e.g. ((20, 60), (5000, 86400)).
    """

    min_interval: float = 1.0
    per_window: tuple[tuple[int, float], ...] = ()
    _last: float = 0.0
    _history: deque = field(default_factory=lambda: deque(maxlen=20000))
    _lock: threading.Lock = field(default_factory=threading.Lock)
    blocked_until: float = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            if now < self.blocked_until:
                raise RateLimited(
                    "this source asked Glossbox to wait; try again in "
                    f"{int(self.blocked_until - now) + 1} s",
                    self.blocked_until - now,
                )
            for count, seconds in self.per_window:
                recent = [t for t in self._history if now - t < seconds]
                if len(recent) >= count:
                    retry = seconds - (now - recent[0])
                    raise RateLimited(
                        f"Glossbox's own limit for this source is {count} requests per "
                        f"{int(seconds)} s; try again in {int(retry) + 1} s",
                        retry,
                    )
            delay = self.min_interval - (now - self._last)
            if delay > 0:
                time.sleep(delay)
            self._last = time.monotonic()
            self._history.append(self._last)

    def block_for(self, seconds: float) -> None:
        with self._lock:
            self.blocked_until = max(self.blocked_until, time.monotonic() + seconds)


def get_json(
    url: str,
    params: dict | None = None,
    *,
    pace: Pace | None = None,
    basic_auth: tuple[str, str] | None = None,
    source: str = "source",
    headers: dict | None = None,
) -> dict | list:
    """GET a URL and parse JSON. Raises SourceError with a readable reason."""
    if params:
        url = f"{url}{'&' if '?' in url else '?'}{urllib.parse.urlencode(params, doseq=True)}"
    if not url.startswith("https://"):
        raise SourceError(f"refusing a non-https address for {source}")
    if pace:
        pace.wait()
    request = urllib.request.Request(  # noqa: S310 - https only, checked above
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
    )
    for k, v in (headers or {}).items():
        request.add_header(k, v)
    if basic_auth:
        token = base64.b64encode(f"{basic_auth[0]}:{basic_auth[1]}".encode()).decode()
        request.add_header("Authorization", f"Basic {token}")
    safe_url = _redact(url)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310 - https URLs we build
            body = response.read()
    except urllib.error.HTTPError as exc:
        retry = exc.headers.get("Retry-After") if exc.headers else None
        if exc.code in (420, 429):
            seconds = float(retry) if retry and retry.isdigit() else 60.0
            if pace:
                pace.block_for(seconds)
            raise RateLimited(
                f"{source} says too many requests (HTTP {exc.code})", seconds
            ) from None
        if exc.code in (401, 403):
            raise SourceError(
                f"{source} refused the request (HTTP {exc.code}); "
                "check the login or API key in .env"
            ) from None
        if exc.code == 404:
            raise SourceError(f"{source} has no such record (HTTP 404)") from None
        raise SourceError(f"{source} returned HTTP {exc.code} for {safe_url}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise SourceError(f"could not reach {source}: {reason}") from None
    try:
        return json.loads(body)
    except ValueError:
        raise SourceError(f"{source} sent something that isn't JSON ({safe_url})") from None


def _redact(url: str) -> str:
    """Hide API keys in URLs before they reach logs or error messages."""
    parts = urllib.parse.urlsplit(url)
    query = [
        (k, "***" if k.lower() in ("api_key", "key", "apikey") else v)
        for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query)))
