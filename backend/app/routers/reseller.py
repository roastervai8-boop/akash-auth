"""Reseller authentication and key minting.

A reseller is a username/password account bound to exactly one application.
The surface is deliberately small:

* login  - same signed single-use challenge and progressive lockout as the
           admin login, keyed by username instead of email.
* me     - who I am, which app I sell for, how many keys I made.
* keys   - list and mint keys for that one application only. The
           application id is never taken from the request body; it comes
           from the reseller row, so a tampered body cannot aim the mint
           at someone else's app.

Everything an admin can do stays behind ``require_admin``: a reseller token
carries ``role=reseller`` and never resolves an Admin row, so both
directions of the boundary fail closed.
"""

import asyncio
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.antitamper import (
    account_delay,
    clear_login_failures,
    consume_nonce,
    lockout_remaining,
    nonce_seen,
    record_login_failure,
    revoke_token,
)
from app.audit import client_ip, log_audit, user_agent
from app.db import get_db
from app.deps import get_access_claims, persist_revocation, require_reseller
from app.models import Application, KeyStatus, LicenseKey, Reseller
from app.routers.admin import _assert_key_available, _generate_unique_key_string
from app.schemas import (
    KeyBulkOut,
    KeyOut,
    ResellerAppInfo,
    ResellerKeyCreate,
    ResellerLogin,
    ResellerMeOut,
    TokenResponse,
)
from app.security import (
    create_reseller_token,
    hash_password,
    verify_login_challenge,
    verify_password,
)
from app.service import duration_to_expiry, key_to_out

router = APIRouter(prefix="/reseller", tags=["reseller"])

# Timing equalizer: a login for a username that does not exist still pays
# the Argon2 cost, so response time never reveals whether the account is
# real (same trick as the admin login).
_DUMMY_HASH = hash_password("reseller-timing-equalizer-000000000000")


@router.post("/login", response_model=TokenResponse)
async def reseller_login(
    payload: ResellerLogin,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    ip = client_ip(request) or "unknown"
    username = payload.username.strip().lower()

    # Gate zero: fresh signed single-use challenge, same as admin login.
    # Generic 401 so probing cannot tell a bad challenge from a bad password.
    challenge_ok = verify_login_challenge(
        payload.challenge, payload.challenge_expires_at, payload.challenge_sig
    )
    if challenge_ok and payload.challenge and nonce_seen("login_challenge", payload.challenge):
        challenge_ok = False  # replayed challenge
    if not challenge_ok:
        await log_audit(
            db,
            action="reseller.challenge_rejected",
            target_type="reseller",
            details={"username": username, "ip": ip, "user_agent": user_agent(request)},
            request=request,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )
    consume_nonce("login_challenge", str(payload.challenge))

    remaining = lockout_remaining(username, ip)
    if remaining > 0:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed attempts. Try again later.",
            headers={"Retry-After": str(remaining)},
        )

    # Account-level slowdown: rotating IP addresses does not reset the wall.
    delay = account_delay(username)
    if delay > 0:
        await asyncio.sleep(delay)

    result = await db.execute(select(Reseller).where(Reseller.username == username))
    reseller = result.scalar_one_or_none()

    password_ok = False
    if reseller is None or not reseller.is_active:
        verify_password(payload.password, _DUMMY_HASH)
    else:
        password_ok = verify_password(payload.password, reseller.password_hash)

    if reseller is None or not reseller.is_active or not password_ok:
        record_login_failure(username, ip)
        await log_audit(
            db,
            action="reseller.login_failed",
            target_type="reseller",
            details={"username": username, "ip": ip, "user_agent": user_agent(request)},
            request=request,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    clear_login_failures(username, ip)
    reseller.last_login_at = datetime.now(timezone.utc)
    token = create_reseller_token(str(reseller.id))
    await log_audit(
        db,
        action="reseller.login",
        target_type="reseller",
        target_id=str(reseller.id),
        details={"username": username, "ip": ip, "user_agent": user_agent(request)},
        request=request,
    )
    await db.commit()
    return TokenResponse(access_token=token)


@router.post("/logout")
async def reseller_logout(
    request: Request,
    claims: dict = Depends(get_access_claims),
    reseller: Reseller = Depends(require_reseller),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Revoke this reseller token immediately (jti blacklisting)."""
    jti = claims.get("jti")
    exp = claims.get("exp")
    if isinstance(jti, str):
        expires_at = float(exp) if isinstance(exp, (int, float)) else time.time() + 3600
        revoke_token(jti, expires_at)
        await persist_revocation(db, jti, expires_at)
    await log_audit(
        db,
        action="reseller.logout",
        target_type="reseller",
        target_id=str(reseller.id),
        details={"username": reseller.username, "ip": client_ip(request)},
        request=request,
    )
    await db.commit()
    return {"status": "logged_out"}


@router.get("/me", response_model=ResellerMeOut)
async def reseller_me(
    reseller: Reseller = Depends(require_reseller),
    db: AsyncSession = Depends(get_db),
) -> ResellerMeOut:
    app = await db.get(Application, reseller.application_id)
    if app is None:
        # The application row is gone (resellers cascade with it), so this
        # session has nothing to sell for.
        raise HTTPException(status_code=404, detail="Application not found")

    totals = (
        await db.execute(
            select(
                func.count(LicenseKey.id),
                func.count(LicenseKey.id).filter(LicenseKey.status == KeyStatus.active),
                func.count(LicenseKey.id).filter(LicenseKey.device_limit == 0),
            ).where(LicenseKey.reseller_id == reseller.id)
        )
    ).one()

    return ResellerMeOut(
        id=str(reseller.id),
        username=reseller.username,
        application=ResellerAppInfo(
            app_id=app.app_id,
            name=app.name,
            version=app.version,
            enforce_version=app.enforce_version,
            heartbeat_interval_sec=app.heartbeat_interval_sec,
        ),
        total_keys=int(totals[0] or 0),
        active_keys=int(totals[1] or 0),
        unlimited_keys=int(totals[2] or 0),
    )


@router.get("/keys", response_model=list[KeyOut])
async def list_reseller_keys(
    reseller: Reseller = Depends(require_reseller),
    db: AsyncSession = Depends(get_db),
) -> list[KeyOut]:
    """Only the keys this reseller minted — never the owner's own stock."""
    result = await db.execute(
        select(LicenseKey)
        .where(LicenseKey.reseller_id == reseller.id)
        .order_by(LicenseKey.created_at.desc())
    )
    keys = result.scalars().all()
    return [await key_to_out(db, key) for key in keys]


@router.post("/keys", response_model=KeyBulkOut, status_code=status.HTTP_201_CREATED)
async def create_reseller_keys(
    payload: ResellerKeyCreate,
    request: Request,
    reseller: Reseller = Depends(require_reseller),
    db: AsyncSession = Depends(get_db),
) -> KeyBulkOut:
    """Mint keys for the reseller's own application only.

    The application id comes from the reseller row, not the body, and every
    minted row carries ``reseller_id`` so the owner can attribute stock.
    """
    app = await db.get(Application, reseller.application_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")

    minted: list[LicenseKey] = []
    expires_at = duration_to_expiry(payload.duration)
    prefix = (payload.label_prefix or "").strip()
    for index in range(payload.count):
        label = f"{prefix}-{index + 1}" if prefix else None
        if index == 0 and payload.key_string:
            await _assert_key_available(db, payload.key_string)
            key_string = payload.key_string
        else:
            key_string = await _generate_unique_key_string(db)
        minted.append(
            LicenseKey(
                key_string=key_string,
                application_id=app.id,
                created_by=None,
                reseller_id=reseller.id,
                label=label,
                status=KeyStatus.active,
                expires_at=expires_at,
                device_limit=payload.device_limit,
            )
        )
    for key in minted:
        db.add(key)
    await db.flush()

    for key in minted:
        await log_audit(
            db,
            action="reseller.key.create",
            target_type="license_key",
            target_id=key.key_string,
            details={
                "application_id": app.app_id,
                "reseller": reseller.username,
                "duration": payload.duration,
                "device_limit": payload.device_limit,
            },
            request=request,
        )
    await db.commit()

    return KeyBulkOut(
        count=len(minted),
        keys=[await key_to_out(db, key) for key in minted],
    )
