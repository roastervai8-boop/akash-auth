"""Admin authentication endpoints with brute-force lockout and token revocation."""

import time
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.antitamper import (
    clear_login_failures,
    lockout_remaining,
    record_login_failure,
    revoke_token,
)
from app.audit import log_audit
from app.db import get_db
from app.deps import get_access_claims, require_admin
from app.models import Admin
from app.schemas import AdminLogin, AdminOut, TokenResponse
from app.security import create_access_token, verify_password

router = APIRouter(prefix="/auth", tags=["admin-auth"])


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: AdminLogin,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    ip = _client_ip(request)
    remaining = lockout_remaining(payload.email, ip)
    if remaining > 0:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed attempts. Try again later.",
            headers={"Retry-After": str(remaining)},
        )
    result = await db.execute(select(Admin).where(Admin.email == payload.email.lower()))
    admin = result.scalar_one_or_none()
    if admin is None or not admin.is_active or not verify_password(payload.password, admin.password_hash):
        record_login_failure(payload.email, ip)
        await log_audit(
            db,
            action="admin.login_failed",
            target_type="admin",
            details={"email": payload.email.lower(), "ip": ip},
            request=request,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    clear_login_failures(payload.email, ip)
    token = create_access_token(str(admin.id))
    await log_audit(
        db,
        action="admin.login",
        target_type="admin",
        target_id=str(admin.id),
        details={"ip": ip},
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    return TokenResponse(access_token=token)


@router.post("/logout")
async def logout(
    request: Request,
    claims: dict = Depends(get_access_claims),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Revoke the presented access token immediately (jti blacklisting)."""
    jti = claims.get("jti")
    exp = claims.get("exp")
    if isinstance(jti, str):
        expires_at = float(exp) if isinstance(exp, (int, float)) else time.time() + 3600
        revoke_token(jti, expires_at)
    admin_id: UUID | None = None
    sub = claims.get("sub")
    if isinstance(sub, str):
        try:
            admin_id = UUID(sub)
        except ValueError:
            admin_id = None
    await log_audit(
        db,
        action="admin.logout",
        target_type="admin",
        target_id=admin_id,
        details={"ip": _client_ip(request)},
        request=request,
        admin_id=admin_id,
    )
    await db.commit()
    return {"status": "logged_out"}


@router.get("/me", response_model=AdminOut)
async def me(admin: Admin = Depends(require_admin)) -> AdminOut:
    return AdminOut(
        id=str(admin.id),
        email=admin.email,
        is_active=admin.is_active,
        created_at=admin.created_at,
    )
