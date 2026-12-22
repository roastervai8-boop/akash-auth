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
from app.models import Application, KeyStatus, LicenseKey, Reseller, ResellerApplication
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
    decode_access_token_full,
    hash_password,
    hash_reseller_login_key,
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
    raw_key = (payload.key or "").strip()
    username = (payload.username or "").strip().lower()
    rate_key = f"key:{hash_reseller_login_key(raw_key)[:16]}" if raw_key else username

    # Gate zero: fresh signed single-use challenge, same as admin login.
    # Generic 401 so probing cannot tell a bad challenge from a bad key/password.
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
            details={"username": rate_key, "ip": ip, "user_agent": user_agent(request)},
            request=request,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid reseller key or credentials",
        )
    consume_nonce("login_challenge", str(payload.challenge))

    remaining = lockout_remaining(rate_key, ip)
    if remaining > 0:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed attempts. Try again later.",
            headers={"Retry-After": str(remaining)},
        )

    # Account-level slowdown: rotating IP addresses does not reset the wall.
    delay = account_delay(rate_key)
    if delay > 0:
        await asyncio.sleep(delay)

    reseller: Reseller | None = None
    auth_ok = False
    if raw_key:
        lookup_hash = hash_reseller_login_key(raw_key)
        result = await db.execute(
            select(Reseller).where(Reseller.key_lookup_hash == lookup_hash)
        )
        reseller = result.scalar_one_or_none()
        auth_ok = reseller is not None and reseller.is_active
    elif username and payload.password:
        result = await db.execute(select(Reseller).where(Reseller.username == username))
        reseller = result.scalar_one_or_none()
        if reseller is None or not reseller.is_active:
            verify_password(payload.password, _DUMMY_HASH)
        else:
            auth_ok = verify_password(payload.password, reseller.password_hash)
    else:
        verify_password("missing-credentials", _DUMMY_HASH)

    if reseller is None or not reseller.is_active or not auth_ok:
        record_login_failure(rate_key, ip)
        await log_audit(
            db,
            action="reseller.login_failed",
            target_type="reseller",
            details={"username": rate_key, "ip": ip, "user_agent": user_agent(request)},
            request=request,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid reseller key or credentials",
        )

    # Single-PC / IP lock: bind on first login, reject other devices until admin resets.
    device_id = (payload.device_id or "").strip() or f"ip:{ip}"
    if reseller.bound_device_id is None:
        reseller.bound_device_id = device_id
        reseller.bound_ip = ip
    elif reseller.bound_device_id != device_id:
        await log_audit(
            db,
            action="reseller.device_rejected",
            target_type="reseller",
            target_id=str(reseller.id),
            details={"username": reseller.username, "ip": ip, "bound_ip": reseller.bound_ip},
            request=request,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This reseller key is locked to another PC. Ask the admin to reset the device lock.",
        )

    clear_login_failures(rate_key, ip)
    reseller.last_login_at = datetime.now(timezone.utc)
    token = create_reseller_token(str(reseller.id))
    claims = decode_access_token_full(token) or {}
    if isinstance(claims.get("jti"), str):
        reseller.active_session_jti = claims["jti"]
    await log_audit(
        db,
        action="reseller.login",
        target_type="reseller",
        target_id=str(reseller.id),
        details={"username": reseller.username, "ip": ip, "user_agent": user_agent(request)},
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


def _app_info(app: Application) -> ResellerAppInfo:
    return ResellerAppInfo(
        app_id=app.app_id,
        name=app.name,
        version=app.version,
        enforce_version=app.enforce_version,
        heartbeat_interval_sec=app.heartbeat_interval_sec,
    )


async def _granted_apps(db: AsyncSession, reseller: Reseller) -> list[Application]:
    result = await db.execute(
        select(Application)
        .join(ResellerApplication, ResellerApplication.application_id == Application.id)
        .where(ResellerApplication.reseller_id == reseller.id)
        .order_by(Application.name)
    )
    apps = list(result.scalars().all())
    if not apps:
        primary = await db.get(Application, reseller.application_id)
        return [primary] if primary else []
    ordered = [app for app in apps if app.id == reseller.application_id]
    ordered.extend(app for app in apps if app.id != reseller.application_id)
    return ordered


@router.get("/me", response_model=ResellerMeOut)
async def reseller_me(
    reseller: Reseller = Depends(require_reseller),
    db: AsyncSession = Depends(get_db),
) -> ResellerMeOut:
    apps = await _granted_apps(db, reseller)
    if not apps:
        # The application row is gone (resellers cascade with it), so this
        # session has nothing to sell for.
        raise HTTPException(status_code=404, detail="Application not found")
    app = apps[0]

    totals = (
        await db.execute(
            select(
                func.count(LicenseKey.id),
                func.count(LicenseKey.id).filter(LicenseKey.status == KeyStatus.active),
                func.count(LicenseKey.id).filter(LicenseKey.device_limit == 0),
            ).where(LicenseKey.reseller_id == reseller.id)
        )
    ).one()

    total_keys = int(totals[0] or 0)
    remaining_keys = (
        max(0, reseller.max_keys - total_keys) if reseller.max_keys is not None else None
    )

    return ResellerMeOut(
        id=str(reseller.id),
        username=reseller.username,
        application=_app_info(app),
        applications=[_app_info(candidate) for candidate in apps],
        total_keys=total_keys,
        active_keys=int(totals[1] or 0),
        unlimited_keys=int(totals[2] or 0),
        max_keys=reseller.max_keys,
        remaining_keys=remaining_keys,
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
    """Mint keys for one of the reseller's granted applications.

    Any application id supplied in the body is checked against the live
    grant table — a reseller can never mint for an app it was not given.
    Every minted row carries ``reseller_id`` so the owner can attribute stock.
    """
    apps = await _granted_apps(db, reseller)
    if not apps:
        raise HTTPException(status_code=404, detail="Application not found")

    app = apps[0]
    if payload.application_id:
        match = [candidate for candidate in apps if candidate.app_id == payload.application_id]
        if not match:
            raise HTTPException(
                status_code=403,
                detail="This application is not granted to your reseller account",
            )
        app = match[0]

    if reseller.max_keys is not None:
        existing_count = int(
            (
                await db.execute(
                    select(func.count(LicenseKey.id)).where(
                        LicenseKey.reseller_id == reseller.id
                    )
                )
            ).scalar_one()
            or 0
        )
        if existing_count + payload.count > reseller.max_keys:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Key limit reached ({existing_count}/{reseller.max_keys}).",
            )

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
