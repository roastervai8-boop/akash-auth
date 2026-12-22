"""Shared FastAPI dependencies."""

from datetime import datetime, timezone
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.antitamper import is_token_revoked
from app.db import get_db
from app.models import Admin, Reseller, RevokedToken
from app.security import decode_access_token_full

_bearer = HTTPBearer(auto_error=False)


def as_utc(value: datetime | None) -> datetime | None:
    """Normalize a stored timestamp to an aware UTC datetime.

    PostgreSQL returns timezone-aware values for TIMESTAMPTZ columns, but
    SQLite (used by the test suite) hands back naive datetimes. Comparing a
    naive value with an aware one raises, so every read is normalized first.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


async def get_access_claims(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> dict:
    """Decode the bearer token into claims, rejecting missing/invalid tokens.

    Some reverse proxies (notably the WorkBuddy share-code gateway) overwrite
    the Authorization header with their own session token. Accept the AKASH
    JWT from X-Akash-Token first so auth survives those proxies.
    """
    raw = request.headers.get("x-akash-token", "")
    if not raw and credentials is not None:
        raw = credentials.credentials or ""
    # Fall back to a gateway-injected token only if it is actually one of ours.
    if not raw or decode_access_token_full(raw) is None:
        candidate = request.headers.get("authorization", "")
        if candidate.startswith("Bearer "):
            candidate = candidate[7:].strip()
            if decode_access_token_full(candidate) is not None:
                raw = candidate
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    claims = decode_access_token_full(raw)
    if claims is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return claims


async def is_jti_revoked(db: AsyncSession, jti: str) -> bool:
    """Durable revocation check.

    The in-memory blacklist is fast but dies with the process; the database
    table keeps a logged-out token dead across restarts and redeploys.
    """
    if is_token_revoked(jti):
        return True
    row = await db.execute(select(RevokedToken.jti).where(RevokedToken.jti == jti))
    return row.first() is not None


async def persist_revocation(
    db: AsyncSession, jti: str, expires_at_epoch: float
) -> None:
    """Write a revocation row and drop the ones that already expired."""
    expires_at = datetime.fromtimestamp(expires_at_epoch, tz=timezone.utc)
    existing = await db.execute(select(RevokedToken.jti).where(RevokedToken.jti == jti))
    if existing.first() is None:
        db.add(RevokedToken(jti=jti, expires_at=expires_at))
    await db.execute(delete(RevokedToken).where(RevokedToken.expires_at < datetime.now(timezone.utc)))


async def get_current_admin(
    claims: dict = Depends(get_access_claims),
    db: AsyncSession = Depends(get_db),
) -> Admin:
    jti = claims.get("jti")
    if isinstance(jti, str) and await is_jti_revoked(db, jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token revoked",
            headers={"WWW-Authenticate": "Bearer"},
        )
    admin_id = claims.get("sub")
    if not isinstance(admin_id, str):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        uuid_value = UUID(admin_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    admin = await db.get(Admin, uuid_value)
    if admin is None or not admin.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Admin inactive")

    # A token minted before the last credential rotation is dead even if the
    # process restarted and the in-memory blacklist was lost.
    issued_at = claims.get("iat")
    changed_at = as_utc(admin.password_changed_at)
    if (
        isinstance(issued_at, (int, float))
        and changed_at is not None
        and datetime.fromtimestamp(float(issued_at), tz=timezone.utc) < changed_at
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session invalidated by credential change",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return admin


require_admin = get_current_admin


async def get_current_reseller(
    claims: dict = Depends(get_access_claims),
    db: AsyncSession = Depends(get_db),
) -> Reseller:
    """Resolve a ``role=reseller`` token into its live Reseller row.

    An admin token has no role claim and dies here; a reseller token never
    resolves an Admin row, so it dies in ``require_admin``. The two surfaces
    are sealed from each other by the token itself.
    """
    if claims.get("role") != "reseller":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    jti = claims.get("jti")
    if isinstance(jti, str) and await is_jti_revoked(db, jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token revoked",
            headers={"WWW-Authenticate": "Bearer"},
        )
    reseller_id = claims.get("sub")
    if not isinstance(reseller_id, str):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        uuid_value = UUID(reseller_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    reseller = await db.get(Reseller, uuid_value)
    if reseller is None or not reseller.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Reseller inactive")
    return reseller


require_reseller = get_current_reseller
