"""AKASH AUTH FastAPI application."""

import logging
import re
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.db import create_all
from app.rate_limit import RateLimitMiddleware
from app.routers import (
    admin,
    auth,
    catalog,
    reseller,
    sdk,
    status as deploy_status,
    updates,
)

logger = logging.getLogger("akash-auth")

# Response headers that close the usual web-panel attack surface.
# The API only ever returns JSON, so the browser never needs to render it.
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-site",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), interest-cohort=()",
    "X-Permitted-Cross-Domain-Policies": "none",
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.is_development:
        await create_all()
    yield


app = FastAPI(
    title="AKASH AUTH API",
    description="Universal server-side license authentication for applications.",
    version="1.0.0",
    lifespan=lifespan,
    # Interactive docs expose the full API surface; production keeps them off.
    docs_url=None if not settings.is_development else "/docs",
    redoc_url=None if not settings.is_development else "/redoc",
    openapi_url=None if not settings.is_development else "/openapi.json",
)

def _cors_patterns(origins: list[str]) -> tuple[list[str], str | None]:
    """Split configured origins into exact matches and wildcard regexes.

    Starlette's CORSMiddleware compares exact strings for ``allow_origins``,
    so an entry like ``https://*.netlify.app`` (used to let any Netlify preview
    or renamed site reach the API) silently did nothing. Wildcards are turned
    into one combined regex passed as ``allow_origin_regex`` instead.
    """
    exact: list[str] = []
    regexes: list[str] = []
    for origin in origins:
        clean = origin.strip().rstrip("/")
        if not clean:
            continue
        if "*" in clean:
            regexes.append(re.escape(clean).replace(r"\*", "[^/]+"))
        else:
            exact.append(clean)
    return exact, "|".join(f"^(?:{r})$" for r in regexes) if regexes else None


_ALLOWED_ORIGINS, _ALLOWED_ORIGIN_REGEX = _cors_patterns(settings.allowed_origins)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_ALLOWED_ORIGINS,
    allow_origin_regex=_ALLOWED_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(RateLimitMiddleware)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    """Attach hardening headers and forbid caching of API payloads."""
    response = await call_next(request)
    for header, value in _SECURITY_HEADERS.items():
        response.headers.setdefault(header, value)
    if request.url.path.startswith("/api"):
        response.headers.setdefault("Cache-Control", "no-store, no-cache, must-revalidate")
        response.headers.setdefault("Pragma", "no-cache")
    if not settings.is_development:
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=63072000; includeSubDomains; preload"
        )
    return response

app.include_router(auth.router, prefix="/api")
app.include_router(admin.router, prefix="/api")
app.include_router(reseller.router, prefix="/api")
app.include_router(sdk.router, prefix="/api")
# Public catalog: the applications the login page lists.
app.include_router(catalog.router, prefix="/api")
# Online file auto-update: admin upload routes + public SDK manifest/download/check.
app.include_router(updates.admin_router, prefix="/api")
app.include_router(updates.sdk_router, prefix="/api")
# Live per-service version + deploy time for the panel's Deploy Status tab.
app.include_router(deploy_status.router, prefix="/api")


def _safe_validation_errors(exc: RequestValidationError) -> list[dict]:
    """Strip the parts of a pydantic error that are not JSON serializable.

    `exc.errors()` keeps the original exception object inside "ctx", and
    json.dumps() cannot encode a ValueError. A rejected request must answer
    with 422 - never crash the worker.
    """
    errors: list[dict] = []
    for error in exc.errors():
        cleaned: dict = {
            "type": str(error.get("type", "")),
            "loc": [str(part) for part in error.get("loc", [])],
            "msg": str(error.get("msg", "Invalid value")),
        }
        value = error.get("input")
        if isinstance(value, (str, int, float, bool, type(None), list, dict)):
            cleaned["input"] = value
        errors.append(cleaned)
    return errors


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = _safe_validation_errors(exc)
    detail = errors[0]["msg"] if errors else "Invalid request"
    return JSONResponse(
        status_code=422,
        content={"detail": detail, "errors": errors},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    detail = "Internal server error"
    if request.url.path.startswith("/api/admin/") and request.headers.get("authorization"):
        # TEMPORARY (diagnosis of the big release upload): an authenticated
        # admin may see what went wrong instead of a blank 500.
        detail = f"{type(exc).__name__}: {exc}"
    return JSONResponse(status_code=500, content={"detail": detail})
