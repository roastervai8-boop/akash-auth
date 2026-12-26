"""Sliding-window rate limiting with per-client buckets.

Two lessons are baked in here:

1. The bucket key must be the REAL client address, not the proxy address.
   Behind Railway every request shares one proxy peer address, so keying on
   ``request.client.host`` put the whole internet into a single bucket: one
   attacker could exhaust it and lock every user out of login (denial of
   service), while a legitimate user never got their own allowance. The
   client address comes from the rightmost X-Forwarded-For entry, which is
   the one our own edge appends — client-supplied entries to the left are
   ignored, so the key cannot be rotated to dodge the limit.

2. Sensitive endpoints need a much tighter budget than read endpoints.
   Password spraying is cheap; the admin login path now gets its own small
   allowance, and every path also has a global ceiling so a botnet cannot
   flood the service even with thousands of source addresses.

State is process-local and intentionally ephemeral; the durable brute-force
protection lives in app.antitamper (per-account and per-client lockouts)
and in the database.
"""

import time
from collections import defaultdict, deque
from threading import Lock

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.audit import client_ip
from app.config import settings

# Hard ceiling on tracked buckets so a flood of unique source addresses
# cannot grow the process memory without bound.
_MAX_BUCKETS = 50_000

# Per-path, per-client allowances (requests per minute).
_PATH_LIMITS: dict[str, int] = {
    "/api/auth/login": 10,
    "/api/auth/challenge": 30,
    "/api/reseller/login": 10,
    "/api/auth/2fa/enable": 6,
    "/api/auth/2fa/disable": 6,
    "/api/auth/change-password": 6,
    "/api/auth/password/reset": 6,
    "/api/sdk/auth/login": 90,
    "/api/sdk/licenses/verify": 120,
    "/api/sdk/licenses/status": 120,
    "/api/sdk/apps/verify": 120,
    "/api/sdk/devices/validate": 120,
    "/api/sdk/auth/validate": 180,
    # Panel polling only; the payload behind it is cached server-side.
    "/api/status": 30,
    # Online auto-update: manifest/check-in polling by loaders and the download
    # of (up to 200 MB) update files. The download path is prefix-matched below.
    "/api/sdk/updates/manifest": 240,
    "/api/sdk/updates/check": 240,
}

_hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)
_lock = Lock()


def limit_for(path: str) -> int:
    """Requests per minute allowed for one client on this path."""
    if path in _PATH_LIMITS:
        return _PATH_LIMITS[path]
    if path.startswith("/api/auth/"):
        return 20
    if path.startswith("/api/sdk/updates/") and path.endswith("/download"):
        return 120
    if path.startswith("/api/sdk/"):
        return 120
    return max(1, settings.rate_limit_per_minute)


def _prune(now: float) -> None:
    """Drop expired timestamps and buckets that are now empty."""
    for key in list(_hits.keys()):
        window = _hits.get(key)
        if not window:
            _hits.pop(key, None)
            continue
        while window and now - window[0] > 60:
            window.popleft()
        if not window:
            _hits.pop(key, None)


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if not request.url.path.startswith("/api/"):
            return await call_next(request)

        limit = limit_for(request.url.path)
        client = client_ip(request) or "unknown"
        now = time.monotonic()

        with _lock:
            if len(_hits) > _MAX_BUCKETS:
                _prune(now)
                if len(_hits) > _MAX_BUCKETS:
                    # Still too many buckets: drop the oldest half.
                    ordered = sorted(_hits.items(), key=lambda item: item[1][-1] if item[1] else 0)
                    for key, _ in ordered[: len(ordered) // 2]:
                        _hits.pop(key, None)

            client_key = (client, request.url.path)
            window = _hits[client_key]
            while window and now - window[0] > 60:
                window.popleft()
            if len(window) >= limit:
                retry_after = max(1, int(60 - (now - window[0])) + 1)
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded. Try again shortly."},
                    headers={"Retry-After": str(retry_after)},
                )
            window.append(now)

            # Global ceiling for the path: many source addresses must not be
            # able to overwhelm the service.
            global_key = ("*global*", request.url.path)
            global_window = _hits[global_key]
            while global_window and now - global_window[0] > 60:
                global_window.popleft()
            if len(global_window) >= limit * 20:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Service busy. Try again shortly."},
                    headers={"Retry-After": "60"},
                )
            global_window.append(now)

        return await call_next(request)


def reset_rate_limits() -> None:
    with _lock:
        _hits.clear()
