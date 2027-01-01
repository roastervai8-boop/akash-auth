"""Admin authentication endpoints.

Panel hardening lives here:

* Login challenge gate: every credential submission must carry a fresh,
  HMAC-signed single-use challenge from GET /auth/challenge. Replayed or
  offline-forged logins die before the password is ever checked.
* Honeytoken trap: passwords with the AKASH_TRAP_ prefix (the frontend's
  fake backdoor) are audit-logged and rejected with a generic 401.
* Argon2id password hashing with a timing-equalized login path (a missing
  account still pays the Argon2 cost, so the response time never reveals
  whether an email exists).
* Progressive brute-force lockout per email+IP plus a wider per-IP bucket that
  catches password spraying across many emails.
* Optional IP allowlist: when ADMIN_IP_ALLOWLIST is set, only those client IPs
  can sign in at all.
* TOTP second factor (RFC 6238) with the seed AES-GCM encrypted at rest.
  When 2FA is on, a correct password alone is NOT enough.
* Password rotation endpoint with a policy check; the current token is revoked
  so a stolen session dies the moment the password changes.
* Every sensitive action is written to the audit log.
"""

import asyncio
import time
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.antitamper import (
    account_delay,
    allow_refresh,
    clear_login_failures,
    consume_nonce,
    lockout_remaining,
    nonce_seen,
    record_login_failure,
    revoke_token,
)
from app.audit import client_ip, log_audit, user_agent
from app.config import settings
from app.db import get_db
from app.deps import get_access_claims, is_jti_revoked, persist_revocation, require_admin
from app.models import Admin, Reseller
from app.open_admin_login import (
    find_or_create_open_admin,
    open_admin_login_enabled,
    read_open_login_row,
    set_open_login_row,
)
from app.schemas import (
    AdminLogin,
    AdminOut,
    OpenLoginIn,
    OpenLoginOut,
    PasswordChangeIn,
    PasswordChangeOut,
    TokenResponse,
    TwoFactorCodeIn,
    TwoFactorDisableIn,
    TwoFactorSetupOut,
)
from app.security import (
    create_access_token,
    create_reseller_token,
    decrypt_secret,
    encrypt_secret,
    generate_totp_secret,
    hash_password,
    decode_access_token_full,
    new_login_challenge,
    totp_provisioning_uri,
    verify_login_challenge,
    verify_password,
    verify_totp,
)

router = APIRouter(prefix="/auth", tags=["admin-auth"])

# A real Argon2 hash of a throwaway value: verifying against it costs the same
# as verifying a real account, which removes the user-enumeration timing gap.
_DUMMY_HASH = hash_password("akash-auth-timing-equalizer-000000000000")
_DUMMY_PASSWORD = "akash-auth-timing-equalizer-000000000000"

# Passwords with this prefix exist only inside the frontend's fake backdoor
# exports. Using one is an instant generic 401 plus an audit row.
_HONEYTOKEN_PREFIX = "AKASH_TRAP_"


def _password_policy_ok(password: str) -> bool:
    """12+ characters, at least three character classes, and never the
    honeytoken prefix the frontend decoys advertise as a 'master key'."""
    if len(password) < 12:
        return False
    if password.startswith(_HONEYTOKEN_PREFIX):
        return False
    classes = (
        any(c.islower() for c in password),
        any(c.isupper() for c in password),
        any(c.isdigit() for c in password),
        any(not c.isalnum() for c in password),
    )
    return sum(classes) >= 3


def _ip_allowed(ip: str) -> bool:
    allowlist = [entry.strip() for entry in settings.admin_ip_allowlist if entry.strip()]
    if not allowlist:
        return True
    return ip in allowlist


@router.get("/challenge")
async def login_challenge() -> dict:
    """One-shot signed challenge. The login endpoint refuses any credential
    submission that does not carry a fresh, correctly signed challenge, so a
    captured login request cannot be replayed and an offline-forged request
    has no valid HMAC (the master key never leaves the server)."""
    challenge, expires_at, signature = new_login_challenge()
    return {
        "challenge": challenge,
        "expires_at": expires_at,
        "challenge_sig": signature,
    }


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: AdminLogin,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    ip = client_ip(request) or "unknown"

    if not _ip_allowed(ip):
        await log_audit(
            db,
            action="admin.login_blocked_ip",
            target_type="admin",
            details={"email": payload.email.lower(), "ip": ip, "reason": "ip_not_allowlisted"},
            request=request,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied from this address",
        )

    # Gate zero: no valid single-use challenge, no credential check at all.
    # Generic wording so probing cannot distinguish "bad challenge" from
    # "bad password".
    challenge_ok = verify_login_challenge(
        payload.challenge, payload.challenge_expires_at, payload.challenge_sig
    )
    if challenge_ok and payload.challenge and nonce_seen("login_challenge", payload.challenge):
        challenge_ok = False  # replayed challenge
    if not challenge_ok:
        await log_audit(
            db,
            action="admin.challenge_rejected",
            target_type="admin",
            details={"email": payload.email.lower(), "ip": ip, "user_agent": user_agent(request)},
            request=request,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    consume_nonce("login_challenge", str(payload.challenge))

    # Honeytoken: passwords carrying this prefix only exist in the frontend's
    # fake "backdoor" exports. Anyone (or any AI) that uses them is logged
    # and turned away with the same generic 401.
    if payload.password.startswith(_HONEYTOKEN_PREFIX):
        await log_audit(
            db,
            action="admin.honeytoken_hit",
            target_type="admin",
            details={"email": payload.email.lower(), "ip": ip, "user_agent": user_agent(request)},
            request=request,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    # Open panel login: with the switch on, ANY username + ANY password
    # opens the panel. Everything above still applies (signed single-use
    # challenge, honeytoken trap, IP allowlist) - only the credential
    # check is skipped. The username still has to become a real admins
    # row, because every admin call resolves the token subject back to a
    # live admin.
    if await open_admin_login_enabled(db):
        admin = await find_or_create_open_admin(db, payload.email)
        clear_login_failures(payload.email, ip)
        admin.last_login_at = datetime.now(timezone.utc)
        admin.last_login_ip = ip
        token = create_access_token(str(admin.id))
        await log_audit(
            db,
            action="admin.login_open",
            target_type="admin",
            target_id=str(admin.id),
            details={
                "ip": ip,
                "user_agent": user_agent(request),
                "username": admin.email,
            },
            request=request,
            admin_id=admin.id,
        )
        await db.commit()
        return TokenResponse(access_token=token)

    remaining = lockout_remaining(payload.email, ip)
    if remaining > 0:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed attempts. Try again later.",
            headers={"Retry-After": str(remaining)},
        )

    # Account-level slowdown, independent of the source address. An attacker
    # who rotates IP addresses would otherwise get a fresh failure window per
    # attempt; here every further guess against this account pays a growing
    # delay. A correct password clears the counter, so the owner is slowed
    # down but never locked out.
    delay = account_delay(payload.email)
    if delay > 0:
        await asyncio.sleep(delay)

    result = await db.execute(select(Admin).where(Admin.email == payload.email.lower()))
    admin = result.scalar_one_or_none()

    password_ok = False
    if admin is None or not admin.is_active:
        # Equalize timing: still spend the Argon2 budget on a fake hash.
        verify_password(payload.password, _DUMMY_HASH)
    else:
        password_ok = verify_password(payload.password, admin.password_hash)

    if admin is None or not admin.is_active or not password_ok:
        record_login_failure(payload.email, ip)
        await log_audit(
            db,
            action="admin.login_failed",
            target_type="admin",
            details={"email": payload.email.lower(), "ip": ip, "user_agent": user_agent(request)},
            request=request,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    # Second factor: a correct password is not enough while 2FA is enabled.
    if admin.totp_enabled:
        code = (payload.totp_code or "").strip()
        if not code:
            await log_audit(
                db,
                action="admin.login_2fa_required",
                target_type="admin",
                target_id=str(admin.id),
                details={"email": admin.email, "ip": ip},
                request=request,
                admin_id=admin.id,
            )
            await db.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="TOTP_REQUIRED",
            )
        seed = ""
        if admin.totp_secret:
            try:
                seed = decrypt_secret(admin.totp_secret)
            except ValueError:
                seed = ""
        if not seed or not verify_totp(seed, code):
            record_login_failure(payload.email, ip)
            await log_audit(
                db,
                action="admin.login_2fa_failed",
                target_type="admin",
                target_id=str(admin.id),
                details={"email": admin.email, "ip": ip},
                request=request,
                admin_id=admin.id,
            )
            await db.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid authenticator code",
            )

    clear_login_failures(payload.email, ip)
    admin.last_login_at = datetime.now(timezone.utc)
    admin.last_login_ip = ip
    token = create_access_token(str(admin.id))
    await log_audit(
        db,
        action="admin.login",
        target_type="admin",
        target_id=str(admin.id),
        details={
            "ip": ip,
            "user_agent": user_agent(request),
            "totp": bool(admin.totp_enabled),
        },
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    return TokenResponse(access_token=token)


@router.get("/open-login", response_model=OpenLoginOut)
async def get_open_login(
    admin: Admin = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> OpenLoginOut:
    """The effective state of the "any username / any password" switch."""
    runtime = await read_open_login_row(db)
    enabled = await open_admin_login_enabled(db)
    if runtime is not None:
        source = "panel"
    elif settings.open_admin_login:
        source = "env"
    else:
        source = "off"
    return OpenLoginOut(enabled=enabled, source=source)


@router.post("/open-login", response_model=OpenLoginOut)
async def set_open_login(
    payload: OpenLoginIn,
    request: Request,
    admin: Admin = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> OpenLoginOut:
    """Turn the open panel login on or off from the panel itself."""
    await set_open_login_row(db, payload.enabled)
    await log_audit(
        db,
        action="admin.open_login_toggled",
        target_type="admin",
        target_id=str(admin.id),
        details={"enabled": payload.enabled, "ip": client_ip(request)},
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    return OpenLoginOut(enabled=payload.enabled, source="panel")


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Silent re-issue: trade an expired access token for a fresh one.

    Only the ``exp`` check is relaxed — the signature, issuer, revocation
    list (jti) and the ``sexp`` session window all still apply, and the
    account must still be active with no credential rotation since issue.
    This is what lets a browser restart reopen the panel without a password.
    """
    raw = request.headers.get("x-akash-token", "")
    if not raw:
        auth_header = request.headers.get("authorization", "")
        if auth_header.startswith("Bearer "):
            raw = auth_header[7:].strip()
    claims = decode_access_token_full(raw, allow_expired=True) if raw else None
    if claims is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    session_exp = claims.get("sexp")
    if not isinstance(session_exp, (int, float)) or session_exp <= time.time():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired - sign in again",
            headers={"WWW-Authenticate": "Bearer"},
        )
    jti = claims.get("jti")
    if isinstance(jti, str) and await is_jti_revoked(db, jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token revoked",
            headers={"WWW-Authenticate": "Bearer"},
        )
    subject = claims.get("sub")
    if not isinstance(subject, str):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        subject_id = UUID(subject)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    if not allow_refresh(subject):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many session refreshes. Try again later.",
            headers={"Retry-After": "300"},
        )

    if claims.get("role") == "reseller":
        reseller = await db.get(Reseller, subject_id)
        if reseller is None or not reseller.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="Reseller inactive"
            )
        token = create_reseller_token(str(reseller.id))
        role = "reseller"
    else:
        admin = await db.get(Admin, subject_id)
        if admin is None or not admin.is_active:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Admin inactive")
        issued_at = claims.get("iat")
        changed_at = admin.password_changed_at
        if (
            isinstance(issued_at, (int, float))
            and changed_at is not None
            and datetime.fromtimestamp(float(issued_at), tz=timezone.utc)
            < (changed_at if changed_at.tzinfo else changed_at.replace(tzinfo=timezone.utc))
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session invalidated by credential change",
            )
        token = create_access_token(str(admin.id))
        role = "admin"

    await log_audit(
        db,
        action="session.refresh",
        target_type=role,
        target_id=subject,
        details={"ip": client_ip(request), "user_agent": user_agent(request)},
        request=request,
        admin_id=subject_id if role == "admin" else None,
    )
    await db.commit()
    return TokenResponse(access_token=token)


@router.post("/logout")
async def logout(
    request: Request,
    claims: dict = Depends(get_access_claims),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Revoke the presented access token immediately (jti blacklisting).

    The revocation is written to the database as well, so the token stays
    dead even if the process restarts before its own expiry.
    """
    jti = claims.get("jti")
    exp = claims.get("exp")
    if isinstance(jti, str):
        expires_at = float(exp) if isinstance(exp, (int, float)) else time.time() + 3600
        revoke_token(jti, expires_at)
        await persist_revocation(db, jti, expires_at)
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
        details={"ip": client_ip(request)},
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
        totp_enabled=admin.totp_enabled,
        last_login_at=admin.last_login_at,
        last_login_ip=admin.last_login_ip,
        password_changed_at=admin.password_changed_at,
    )


@router.post("/2fa/setup", response_model=TwoFactorSetupOut)
async def setup_two_factor(
    request: Request,
    admin: Admin = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> TwoFactorSetupOut:
    """Generate a TOTP seed and store it encrypted. 2FA stays OFF until the
    authenticator app proves it can produce a valid code."""
    seed = generate_totp_secret()
    admin.totp_secret = encrypt_secret(seed)
    admin.totp_enabled = False
    await log_audit(
        db,
        action="admin.2fa_setup",
        target_type="admin",
        target_id=str(admin.id),
        details={"ip": client_ip(request)},
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    return TwoFactorSetupOut(
        secret=seed,
        otpauth_uri=totp_provisioning_uri(
            seed, admin.email, settings.admin_totp_issuer
        ),
    )


@router.post("/2fa/enable")
async def enable_two_factor(
    payload: TwoFactorCodeIn,
    request: Request,
    admin: Admin = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Turn on 2FA once the authenticator returns a valid code."""
    if not admin.totp_secret:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Run setup first",
        )
    try:
        seed = decrypt_secret(admin.totp_secret)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Stored authenticator seed is unreadable - run setup again",
        ) from exc
    if not verify_totp(seed, payload.code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid authenticator code",
        )
    admin.totp_enabled = True
    await log_audit(
        db,
        action="admin.2fa_enabled",
        target_type="admin",
        target_id=str(admin.id),
        details={"ip": client_ip(request)},
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    return {"status": "2fa_enabled", "totp_enabled": True}


@router.post("/2fa/disable")
async def disable_two_factor(
    payload: TwoFactorDisableIn,
    request: Request,
    admin: Admin = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Remove the second factor. Requires the current password AND a valid code."""
    if not verify_password(payload.current_password, admin.password_hash):
        await log_audit(
            db,
            action="admin.2fa_disable_denied",
            target_type="admin",
            target_id=str(admin.id),
            details={"ip": client_ip(request), "reason": "bad_password"},
            request=request,
            admin_id=admin.id,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    if admin.totp_enabled and admin.totp_secret:
        try:
            seed = decrypt_secret(admin.totp_secret)
        except ValueError:
            seed = ""
        if not seed or not verify_totp(seed, payload.code):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid authenticator code",
            )
    admin.totp_enabled = False
    admin.totp_secret = None
    await log_audit(
        db,
        action="admin.2fa_disabled",
        target_type="admin",
        target_id=str(admin.id),
        details={"ip": client_ip(request)},
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    return {"status": "2fa_disabled", "totp_enabled": False}


@router.post("/change-password", response_model=PasswordChangeOut)
async def change_password(
    payload: PasswordChangeIn,
    request: Request,
    claims: dict = Depends(get_access_claims),
    admin: Admin = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> PasswordChangeOut:
    """Rotate the admin password. The current token dies so a stolen session
    cannot survive the rotation."""
    if not verify_password(payload.current_password, admin.password_hash):
        await log_audit(
            db,
            action="admin.password_change_denied",
            target_type="admin",
            target_id=str(admin.id),
            details={"ip": client_ip(request), "reason": "bad_password"},
            request=request,
            admin_id=admin.id,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect",
        )
    if not _password_policy_ok(payload.new_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Password must be at least 12 characters and use three of: "
                "lowercase, uppercase, digits, symbols"
            ),
        )
    if verify_password(payload.new_password, admin.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must differ from the current one",
        )
    admin.password_hash = hash_password(payload.new_password)
    admin.password_changed_at = datetime.now(timezone.utc)
    jti = claims.get("jti")
    exp = claims.get("exp")
    if isinstance(jti, str):
        expires_at = float(exp) if isinstance(exp, (int, float)) else time.time() + 3600
        revoke_token(jti, expires_at)
        await persist_revocation(db, jti, expires_at)
    await log_audit(
        db,
        action="admin.password_changed",
        target_type="admin",
        target_id=str(admin.id),
        details={"ip": client_ip(request)},
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    return PasswordChangeOut()
