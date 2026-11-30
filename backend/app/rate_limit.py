"""Simple in-memory sliding-window rate limiter middleware."""

import time
from collections import defaultdict, deque
from threading import Lock

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.config import settings

_hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)
_lock = Lock()


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if not request.url.path.startswith("/api/"):
            return await call_next(request)
        limit = max(1, settings.rate_limit_per_minute)
        client = request.client.host if request.client else "unknown"
        key = (client, request.url.path)
        now = time.monotonic()
        with _lock:
            window = _hits[key]
            while window and now - window[0] > 60:
                window.popleft()
            if len(window) >= limit:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded. Try again shortly."},
                    headers={"Retry-After": "60"},
                )
            window.append(now)
        return await call_next(request)


def reset_rate_limits() -> None:
    with _lock:
        _hits.clear()
