"""Public SDK endpoints and the machine-readable integration manifest."""

import os
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.antitamper import consume_nonce, nonce_seen, should_log_run
from app.audit import log_audit, mask_key, user_agent
from app.config import settings
from app.db import database_reachable, get_db
from app.keyguard import cooldown_seconds, record_failure, record_success
from app.loader_link import loader_link_payload
from app.models import Session, SessionStatus
from app.schemas import (
    AppVerifyRequest,
    AppVerifyResponse,
    DeviceValidateRequest,
    DeviceValidateResponse,
    HeartbeatRequest,
    HeartbeatResponse,
    KeyStatusRequest,
    KeyStatusResponse,
    SessionValidateRequest,
    SessionValidateResponse,
    UserAuthRequest,
    UserAuthResponse,
)
from app.security import (
    build_auth_signature_message,
    build_decision_message,
    derive_signing_public_key_hex,
    generate_session_token,
    hash_token,
    sign_auth_payload,
    verify_app_secret,
)
from app.service import (
    as_aware,
    check_app_version,
    find_application,
    get_app_variables_dict,
    session_expiry_for,
    utcnow,
    validate_license,
    validate_session,
)
from app.version import API_VERSION

router = APIRouter(tags=["sdk"])

# When this process started - the uptime shows from the outside whether the
# host replaced the instance (a restart costs the clients downtime).
_PROCESS_START = time.time()

# Reason codes that mean "this key string was rejected". They feed the
# brute-force budget in app/keyguard.py.
_KEY_REJECTION_REASONS = frozenset({"INVALID_KEY", "KEY_APP_MISMATCH"})


def _guard_key_probe(app_id: str) -> None:
    """Block a license probe while the brute-force budget is exhausted."""
    wait = cooldown_seconds(app_id)
    if wait > 0:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="RATE_LIMITED",
            headers={"Retry-After": str(int(wait) + 1)},
        )


def _score_key_probe(app_id: str, reason: str) -> None:
    """Count a rejected key against the budget, or clear it on success."""
    if reason in _KEY_REJECTION_REASONS:
        record_failure(app_id)
    else:
        record_success(app_id)


REASON_DESCRIPTIONS = {
    "OK": "Operation succeeded.",
    "INVALID_APP": "APP_ID does not exist.",
    "APP_NOT_FOUND": "The application was deleted.",
    "APP_DISABLED": "The application was disabled by the administrator.",
    "APP_SECRET_INVALID": "APP_SECRET does not match APP_ID. Send it only from trusted server code.",
    "VERSION_REQUIRED": "app_version is required because version enforcement is enabled.",
    "OUTDATED_VERSION": "This client build is outdated. Update to the required version.",
    "INVALID_KEY": "Key does not exist.",
    "KEY_APP_MISMATCH": "The key belongs to a different application.",
    "KEY_INACTIVE": "The key is inactive.",
    "KEY_PAUSED": "The key is paused by the administrator. The app must show paused and stop.",
    "KEY_DELETED": "The key no longer exists.",
    "KEY_BANNED": "The key was banned.",
    "KEY_EXPIRED": "The key has expired.",
    "DEVICE_LIMIT_REACHED": "The key already has the maximum number of bound devices.",
    "DEVICE_BANNED": "The device was banned.",
    "DEVICE_BOUND_TO_OTHER_KEY": "The device is bound to another key in this application.",
    "AUTH_OK": "Authentication succeeded.",
    "SESSION_INVALID": "Session token was not found.",
    "SESSION_REVOKED": "Session token was revoked.",
    "SESSION_EXPIRED": "Session token has expired.",
    "KEY_NOW_INVALID": "The key behind this session is no longer valid.",
    "DEVICE_MISMATCH": "The device does not match the session.",
    "APPLICATION_NOT_FOUND": "Application not found.",
    "NONCE_REQUIRED": (
        "client_nonce is required on login and heartbeat. Send at least6 random characters, "
        "fresh for every request."
    ),
    "NONCE_REUSED": (
        "client_nonce was already used by a successful request. Nonces are single-use; "
        "generate a fresh random nonce per call. Captured requests cannot be replayed."
    ),
}


def _sign_decision(
    response: AppVerifyResponse | KeyStatusResponse | DeviceValidateResponse,
    *,
    app_id: str,
    app_version: str | None,
    subject: str | None,
    device_id: str | None,
    nonce: str | None,
) -> None:
    """Stamp server_time, echoed nonce, and an Ed25519 signature on a decision.

    Clients must reject valid=true without a verified signature over
    app_id|app_version|subject|device_id|nonce|server_time|{valid}:{reason},
    which makes fake servers and captured-response replays useless.
    """
    server_time = int(utcnow().timestamp())
    message = build_decision_message(
        app_id=app_id,
        app_version=app_version,
        subject=subject,
        device_id=device_id,
        nonce=nonce,
        server_time=server_time,
        status=f"{int(response.valid)}:{response.reason}",
    )
    response.server_time = server_time
    response.nonce = nonce or None
    response.signature = sign_auth_payload(app_id, message)


def _app_verify_response(payload: AppVerifyRequest, **kwargs) -> AppVerifyResponse:
    response = AppVerifyResponse(**kwargs)
    _sign_decision(
        response,
        app_id=payload.app_id,
        app_version=payload.app_version,
        subject="",
        device_id="",
        nonce=(payload.client_nonce or "").strip() or None,
    )
    return response


def _key_status_response(payload: KeyStatusRequest, **kwargs) -> KeyStatusResponse:
    response = KeyStatusResponse(**kwargs)
    _sign_decision(
        response,
        app_id=payload.app_id,
        app_version=payload.app_version,
        subject=payload.key_string,
        device_id=payload.device_id,
        nonce=(payload.client_nonce or "").strip() or None,
    )
    return response


def _device_validate_response(
    payload: DeviceValidateRequest, app_id: str, **kwargs
) -> DeviceValidateResponse:
    """Sign a device decision; subject is the session token the client sent."""
    response = DeviceValidateResponse(**kwargs)
    _sign_decision(
        response,
        app_id=app_id,
        app_version=payload.app_version,
        subject=payload.session_token,
        device_id=payload.device_id,
        nonce=(payload.client_nonce or "").strip() or None,
    )
    return response


async def _log_login_attempt(
    db: AsyncSession,
    payload: UserAuthRequest,
    request: Request,
    *,
    action: str,
    reason: str,
    target_id: str | None = None,
    app_name: str | None = None,
    key_label: str | None = None,
    key_masked: str | None = None,
) -> None:
    """Persist one SDK login attempt (success or failure) as a Login Details row.

    Commits immediately so the row survives the HTTPException raised next and
    so a successful session and its activity row land in the same transaction.
    """
    await log_audit(
        db,
        action=action,
        target_type="session",
        target_id=target_id,
        details={
            "app_id": payload.app_id,
            "app_name": app_name,
            "username": payload.username,
            "device_id": payload.device_id,
            "platform": payload.platform,
            "app_version": payload.app_version,
            "key_label": key_label,
            "key_masked": key_masked if key_masked is not None else mask_key(payload.key_string),
            "user_agent": user_agent(request),
            "reason": reason,
        },
        request=request,
    )
    await db.commit()


@router.get("/health/runtime")
async def health_runtime() -> dict[str, str]:
    """Uptime and memory of this instance.

    The free tier has 512 MB of memory and replaces an instance that uses too
    much of it. The numbers here show from the outside whether the instance
    was restarted and how much memory it uses.
    """
    started = _PROCESS_START
    memory = "?"
    try:
        with open("/proc/self/statm", "r", encoding="ascii") as fh:
            pages = int(fh.read().split()[1])
        memory = f"{pages * os.sysconf('SC_PAGE_SIZE') // (1024 * 1024)} MB"
    except Exception:  # noqa: BLE001 - only a number for humans
        pass
    return {
        "pid": str(os.getpid()),
        "started_at": datetime.fromtimestamp(started, tz=timezone.utc).isoformat(),
        "uptime_s": str(int(time.time() - started)),
        "memory": memory,
    }


@router.get("/health")
async def health() -> dict[str, str]:
    # `version` is the live build marker: compare it with the release you
    # pushed to know whether the host actually rolled the new image out.
    # Deliberately database-free: the deploy scripts poll this the moment the
    # process binds, and a cold managed Postgres would make a good build look
    # failed. Use /api/health/db for the deep probe.
    return {
        "status": "ok",
        "service": "akash-auth",
        "protocol": "akash-auth/v1",
        "version": API_VERSION,
    }


# Consecutive deep-probe failures before the endpoint starts answering 503.
# One blip must never restart a healthy instance (a restart costs the clients
# more downtime than the blip did), but a pool that stays dead has to.
_DB_DOWN_AFTER = 3
_db_fails = 0


@router.get("/health/db")
async def health_db() -> JSONResponse:
    """Liveness plus a real database round trip — the host's health target.

    ``/api/health`` cannot see a dead connection pool, so an instance whose
    database socket died kept reporting itself healthy and the host never
    replaced it: licence calls hung until the edge gave up and the client sat
    on "connecting". This endpoint answers ``select 1`` under a hard timeout so
    that state is detectable, and after ``_DB_DOWN_AFTER`` consecutive failures
    it returns 503, which gets the instance restarted.
    """
    global _db_fails
    up = await database_reachable()
    _db_fails = 0 if up else _db_fails + 1
    healthy = up or _db_fails < _DB_DOWN_AFTER
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={
            "status": "ok" if healthy else "degraded",
            "service": "akash-auth",
            "version": API_VERSION,
            "database": "up" if up else "down",
            "db_failures": _db_fails,
        },
    )


@router.post("/sdk/apps/verify", response_model=AppVerifyResponse)
async def verify_app(
    payload: AppVerifyRequest, db: AsyncSession = Depends(get_db)
) -> AppVerifyResponse:
    app = await find_application(db, payload.app_id)
    if app is None:
        # The admin deleted the application: the EXE must show "application
        # deleted" and never reach its login page.
        return _app_verify_response(payload, valid=False, reason="APP_NOT_FOUND")
    if not app.is_active:
        return _app_verify_response(
            payload,
            valid=False,
            application_id=str(app.id),
            name=app.name,
            version=app.version,
            enforce_version=app.enforce_version,
            required_version=app.version,
            update_url=app.update_url,
            heartbeat_interval_sec=app.heartbeat_interval_sec,
            reason="APP_DISABLED",
        )
    if payload.app_secret is not None and not verify_app_secret(app.app_id, payload.app_secret):
        return _app_verify_response(
            payload,
            valid=False,
            application_id=str(app.id),
            name=app.name,
            version=app.version,
            enforce_version=app.enforce_version,
            required_version=app.version,
            update_url=app.update_url,
            heartbeat_interval_sec=app.heartbeat_interval_sec,
            reason="APP_SECRET_INVALID",
        )
    version_error = check_app_version(app, payload.app_version, require_if_enforced=False)
    if version_error is not None:
        return _app_verify_response(
            payload,
            valid=False,
            application_id=str(app.id),
            name=app.name,
            version=app.version,
            enforce_version=app.enforce_version,
            required_version=app.version,
            update_url=app.update_url,
            heartbeat_interval_sec=app.heartbeat_interval_sec,
            reason=version_error,
        )
    # The global loader link: one EXE every application starts through.
    # ``None`` when the admin has not set one yet.
    loader = await loader_link_payload(db)
    return _app_verify_response(
        payload,
        valid=True,
        application_id=str(app.id),
        name=app.name,
        version=app.version,
        enforce_version=app.enforce_version,
        required_version=app.version,
        update_url=app.update_url,
        update_manifest_url=f"{settings.public_api_url.rstrip('/')}/api/sdk/updates/manifest?app_id={app.app_id}",
        loader_link=loader["link"],
        heartbeat_interval_sec=app.heartbeat_interval_sec,
        signing_public_key=derive_signing_public_key_hex(app.app_id),
        reason="OK",
    )


@router.post("/sdk/licenses/verify", response_model=KeyStatusResponse)
async def verify_license(
    payload: KeyStatusRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> KeyStatusResponse:
    _guard_key_probe(payload.app_id)
    result = await validate_license(
        db,
        app_id=payload.app_id,
        app_secret=payload.app_secret,
        key_string=payload.key_string.strip(),
        device_id=payload.device_id,
        platform=payload.platform,
        app_version=payload.app_version,
        bind_device=bool(payload.device_id),
        require_version=False,
        commit=True,
    )
    _score_key_probe(payload.app_id, result.reason)
    # Startup check-in from a running EXE: one Run Details row per app+device
    # per minute, so check-ins and retries never flood the feed.
    if payload.device_id and should_log_run(f"run|lic|{payload.app_id}|{payload.device_id}"):
        await log_audit(
            db,
            action="sdk.run",
            target_type="application",
            target_id=payload.app_id,
            details={
                "source": "license_check",
                "app_id": payload.app_id,
                "app_name": result.application.name if result.application else None,
                "device_id": payload.device_id,
                "platform": payload.platform,
                "app_version": payload.app_version,
                "key_label": result.key.label if result.key else None,
                "key_masked": mask_key(result.key.key_string)
                if result.key
                else mask_key(payload.key_string),
                "user_agent": user_agent(request),
                "valid": result.valid,
                "reason": result.reason,
            },
            request=request,
        )
        await db.commit()
    app_id = str(result.application.id) if result.application else None
    return _key_status_response(
        payload,
        valid=result.valid,
        application_id=app_id,
        status=result.key.status.value if result.key else None,
        expires_at=as_aware(result.key.expires_at) if result.key else None,
        device_limit=result.key.device_limit if result.key else None,
        unlimited_devices=(result.key.device_limit == 0) if result.key else False,
        device_count=result.device_count,
        required_version=result.application.version if result.application else None,
        update_url=result.application.update_url if result.application else None,
        reason=result.reason,
    )


@router.post("/sdk/licenses/status", response_model=KeyStatusResponse)
async def license_status(
    payload: KeyStatusRequest, db: AsyncSession = Depends(get_db)
) -> KeyStatusResponse:
    _guard_key_probe(payload.app_id)
    result = await validate_license(
        db,
        app_id=payload.app_id,
        app_secret=payload.app_secret,
        key_string=payload.key_string.strip(),
        device_id=None,
        app_version=payload.app_version,
        bind_device=False,
        require_version=False,
        commit=False,
    )
    _score_key_probe(payload.app_id, result.reason)
    return _key_status_response(
        payload,
        valid=result.valid,
        application_id=str(result.application.id) if result.application else None,
        status=result.key.status.value if result.key else None,
        expires_at=as_aware(result.key.expires_at) if result.key else None,
        device_limit=result.key.device_limit if result.key else None,
        unlimited_devices=(result.key.device_limit == 0) if result.key else False,
        device_count=result.device_count,
        required_version=result.application.version if result.application else None,
        update_url=result.application.update_url if result.application else None,
        reason=result.reason,
    )


@router.post("/sdk/auth/login", response_model=UserAuthResponse)
async def user_login(
    payload: UserAuthRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> UserAuthResponse:
    # Anti-replay gate: nonce is mandatory and single-use per app. Checked
    # before any database work so captured login requests die here.
    nonce = (payload.client_nonce or "").strip()
    if len(nonce) < 6:
        await _log_login_attempt(
            db, payload, request, action="sdk.login_failed", reason="NONCE_REQUIRED"
        )
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="NONCE_REQUIRED")
    login_scope = f"login|{payload.app_id}"
    if nonce_seen(login_scope, nonce):
        await _log_login_attempt(
            db, payload, request, action="sdk.login_failed", reason="NONCE_REUSED"
        )
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="NONCE_REUSED")
    _guard_key_probe(payload.app_id)
    result = await validate_license(
        db,
        app_id=payload.app_id,
        app_secret=payload.app_secret,
        key_string=payload.key_string.strip(),
        device_id=payload.device_id,
        platform=payload.platform,
        app_version=payload.app_version,
        bind_device=True,
        require_version=True,
        commit=False,
    )
    _score_key_probe(payload.app_id, result.reason)
    if not result.valid or result.key is None or result.application is None:
        # Capture before rollback — rollback expires ORM attributes and a
        # lazy reload here would raise MissingGreenlet.
        fail_app_name = result.application.name if result.application else None
        fail_key_label = result.key.label if result.key else None
        fail_key_masked = mask_key(result.key.key_string) if result.key else mask_key(payload.key_string)
        await db.rollback()
        await _log_login_attempt(
            db,
            payload,
            request,
            action="sdk.login_failed",
            reason=result.reason,
            app_name=fail_app_name,
            key_label=fail_key_label,
            key_masked=fail_key_masked,
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=result.reason)

    now = utcnow()
    token = generate_session_token()
    expires_at = await session_expiry_for(result.key)
    cleaned_version = payload.app_version.strip() if payload.app_version else result.application.version
    session = Session(
        application_id=result.application.id,
        license_key_id=result.key.id,
        device_id=payload.device_id[:255],
        app_version=cleaned_version[:64] if cleaned_version else None,
        token_hash=hash_token(token),
        status=SessionStatus.active,
        expires_at=expires_at,
        last_seen_at=now,
        last_heartbeat_at=now,
    )
    db.add(session)
    await db.flush()
    variables = await get_app_variables_dict(db, result.application.id)
    # Session + Login Details row commit together; nonce is now spent.
    await _log_login_attempt(
        db,
        payload,
        request,
        action="sdk.login",
        reason="AUTH_OK",
        target_id=str(session.id),
        app_name=result.application.name,
        key_label=result.key.label,
        key_masked=mask_key(result.key.key_string),
    )
    consume_nonce(login_scope, nonce)

    server_time = int(now.timestamp())
    message = build_auth_signature_message(
        app_id=result.application.app_id,
        app_version=result.application.version,
        session_token=token,
        device_id=payload.device_id,
        nonce=nonce,
        server_time=server_time,
        status="AUTH_OK",
    )
    signature = sign_auth_payload(result.application.app_id, message)
    loader = await loader_link_payload(db)

    return UserAuthResponse(
        session_token=token,
        expires_at=as_aware(expires_at) or expires_at,
        application_id=str(result.application.id),
        app_id=result.application.app_id,
        license_key_id=str(result.key.id),
        device_id=payload.device_id,
        app_version=result.application.version,
        heartbeat_interval_sec=result.application.heartbeat_interval_sec,
        server_time=server_time,
        nonce=nonce or None,
        signature=signature,
        variables=variables,
        loader_link=loader["link"],
    )


@router.post("/sdk/auth/validate", response_model=SessionValidateResponse)
async def validate_auth_session(
    payload: SessionValidateRequest, db: AsyncSession = Depends(get_db)
) -> SessionValidateResponse:
    # Optional anti-replay: when a nonce is supplied it must be fresh.
    nonce = (payload.client_nonce or "").strip()
    val_scope = f"val|{hash_token(payload.session_token)[:24]}"
    if len(nonce) >= 6 and nonce_seen(val_scope, nonce):
        return SessionValidateResponse(
            valid=False,
            application_id=None,
            app_id=None,
            license_key_id=None,
            device_id=None,
            expires_at=None,
            app_version=None,
            required_version=None,
            update_url=None,
            reason="NONCE_REUSED",
        )
    result = await validate_session(
        db,
        payload.session_token,
        device_id=payload.device_id,
        app_version=payload.app_version,
        require_version=False,
        touch=True,
        commit=True,
    )
    session = result.session
    app = result.application
    if result.reason != "OK" or session is None or app is None:
        return SessionValidateResponse(
            valid=False,
            application_id=str(session.application_id) if session else None,
            app_id=app.app_id if app else None,
            license_key_id=str(session.license_key_id) if session else None,
            device_id=session.device_id if session else None,
            expires_at=as_aware(session.expires_at) if session else None,
            app_version=session.app_version if session else None,
            required_version=app.version if app else None,
            update_url=app.update_url if app else None,
            reason=result.reason,
        )

    server_time = int(utcnow().timestamp())
    if len(nonce) >= 6:
        consume_nonce(val_scope, nonce)
    message = build_auth_signature_message(
        app_id=app.app_id,
        app_version=app.version,
        session_token=payload.session_token,
        device_id=session.device_id,
        nonce=nonce,
        server_time=server_time,
        status="OK",
    )
    return SessionValidateResponse(
        valid=True,
        application_id=str(session.application_id),
        app_id=app.app_id,
        license_key_id=str(session.license_key_id),
        device_id=session.device_id,
        expires_at=as_aware(session.expires_at),
        app_version=app.version,
        required_version=app.version,
        update_url=app.update_url,
        server_time=server_time,
        nonce=nonce or None,
        signature=sign_auth_payload(app.app_id, message),
        reason="OK",
    )


@router.post("/sdk/auth/heartbeat", response_model=HeartbeatResponse)
async def heartbeat_scan(
    payload: HeartbeatRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> HeartbeatResponse:
    """Continuous main-page verification scan with Ed25519 signed challenge-response."""
    now = utcnow()
    server_time = int(now.timestamp())
    # Anti-replay gate: mandatory single-use nonce scoped to this session, so a
    # captured heartbeat frame cannot be replayed to keep a dead build alive.
    nonce = (payload.client_nonce or "").strip()
    if len(nonce) < 6:
        return HeartbeatResponse(valid=False, reason="NONCE_REQUIRED", server_time=server_time)
    hb_scope = f"hb|{hash_token(payload.session_token)[:24]}"
    if nonce_seen(hb_scope, nonce):
        return HeartbeatResponse(valid=False, reason="NONCE_REUSED", server_time=server_time)
    app = await find_application(db, payload.app_id)
    if app is None:
        return HeartbeatResponse(valid=False, reason="INVALID_APP", server_time=server_time)
    if payload.app_secret is not None and not verify_app_secret(app.app_id, payload.app_secret):
        return HeartbeatResponse(
            valid=False,
            reason="APP_SECRET_INVALID",
            app_id=app.app_id,
            application_id=str(app.id),
            required_version=app.version,
            update_url=app.update_url,
            heartbeat_interval_sec=app.heartbeat_interval_sec,
            server_time=server_time,
        )

    result = await validate_session(
        db,
        payload.session_token,
        app_id=app.app_id,
        device_id=payload.device_id,
        app_version=payload.app_version,
        require_version=True,
        touch=True,
        is_heartbeat=True,
        commit=True,
    )
    if result.reason != "OK" or result.session is None:
        return HeartbeatResponse(
            valid=False,
            reason=result.reason,
            app_id=app.app_id,
            application_id=str(app.id),
            required_version=app.version,
            update_url=app.update_url,
            heartbeat_interval_sec=app.heartbeat_interval_sec,
            server_time=server_time,
        )

    variables = await get_app_variables_dict(db, app.id)
    # First scan of this session marks the EXE as live in Run Details (once
    # per session, so the every-30s heartbeat loop never floods the feed).
    if should_log_run(f"run|{hb_scope}", interval_sec=7_776_000.0):  # 90 days ~ session life
        await log_audit(
            db,
            action="sdk.run",
            target_type="session",
            target_id=str(result.session.id),
            details={
                "source": "heartbeat",
                "app_id": app.app_id,
                "app_name": app.name,
                "device_id": result.session.device_id,
                "app_version": app.version,
                "user_agent": user_agent(request),
                "valid": True,
                "reason": "OK",
            },
            request=request,
        )
        await db.commit()
    # All checks passed -> spend the nonce so the same frame cannot be replayed.
    consume_nonce(hb_scope, nonce)
    message = build_auth_signature_message(
        app_id=app.app_id,
        app_version=app.version,
        session_token=payload.session_token,
        device_id=result.session.device_id,
        nonce=nonce,
        server_time=server_time,
        status="OK",
    )
    return HeartbeatResponse(
        valid=True,
        reason="OK",
        app_id=app.app_id,
        application_id=str(app.id),
        device_id=result.session.device_id,
        app_version=app.version,
        required_version=app.version,
        update_url=app.update_url,
        heartbeat_interval_sec=app.heartbeat_interval_sec,
        server_time=server_time,
        nonce=nonce or None,
        signature=sign_auth_payload(app.app_id, message),
        variables=variables,
        expires_at=as_aware(result.session.expires_at),
    )


@router.post("/sdk/devices/validate", response_model=DeviceValidateResponse)
async def validate_device(
    payload: DeviceValidateRequest, db: AsyncSession = Depends(get_db)
) -> DeviceValidateResponse:
    # Optional anti-replay: when a nonce is supplied it must be fresh.
    nonce = (payload.client_nonce or "").strip()
    dev_scope = f"dev|{hash_token(payload.session_token)[:24]}"
    if len(nonce) >= 6 and nonce_seen(dev_scope, nonce):
        return _device_validate_response(
            payload,
            payload.app_id or "",
            valid=False,
            application_id=None,
            device_id=None,
            required_version=None,
            update_url=None,
            reason="NONCE_REUSED",
        )
    session_result = await validate_session(
        db,
        payload.session_token,
        device_id=payload.device_id,
        app_version=payload.app_version,
        require_version=False,
        touch=True,
        commit=True,
    )
    session = session_result.session
    app = session_result.application
    sign_app_id = app.app_id if app is not None else (payload.app_id or "")
    if session_result.reason != "OK" or session is None or app is None:
        return _device_validate_response(
            payload,
            sign_app_id,
            valid=False,
            application_id=str(session.application_id) if session else None,
            device_id=session.device_id if session else None,
            required_version=app.version if app else None,
            update_url=app.update_url if app else None,
            reason=session_result.reason,
        )
    if len(nonce) >= 6:
        consume_nonce(dev_scope, nonce)
    return _device_validate_response(
        payload,
        sign_app_id,
        valid=True,
        application_id=str(session.application_id),
        device_id=session.device_id,
        required_version=app.version,
        update_url=app.update_url,
        reason="OK",
    )


INTEGRATION_MANIFEST = {
    "protocol": "akash-auth/v1",
    "name": "AKASH AUTH Universal License Authentication Protocol",
    "version": "1.5.0",
    "description": (
        "Machine-readable integration contract for AI coding agents and SDK authors. "
        "AKASH AUTH enforces license, device binding, application version, Ed25519 signed "
        "challenge-response proofs on EVERY decision endpoint, server-gated variables, "
        "continuous main-page heartbeat scans, single-use client nonces against request "
        "replay, admin login lockout, and immediate access-token revocation on logout."
    ),
    "critical_instructions_for_ai_agents": [
        "Credentials identify the application. They do not magically modify source code.",
        "Never embed APP_SECRET in client-side, mobile, or desktop binaries. Embed APP_ID and SIGNING_PUBLIC_KEY in clients.",
        "All license and version decisions must be made by the AKASH AUTH server, never by the client.",
        "Always send app_version and a fresh random client_nonce on login and heartbeat calls. "
        "client_nonce is MANDATORY (min6 chars) and SINGLE-USE: reusing a nonce that already "
        "succeeded returns HTTP409 NONCE_REUSED on login or valid=false reason=NONCE_REUSED on "
        "heartbeat. Generate a new random nonce for every request; never hardcode or cache one.",
        "Verify the Ed25519 signature returned by /api/sdk/auth/login and /api/sdk/auth/heartbeat using SIGNING_PUBLIC_KEY over: app_id|app_version|session_token|device_id|nonce|server_time|status.",
        "REJECT any valid=true response from /api/sdk/apps/verify, /api/sdk/licenses/verify, "
        "/api/sdk/licenses/status, or /api/sdk/devices/validate that has no signature, a "
        "signature that fails verification, a stale server_time, or an echoed nonce that does "
        "not match the client_nonce you sent. Unsigned valid=true is an attack (fake server).",
        "Never open the main page without a verified session_token and valid Ed25519 signature; load main-page runtime config from server variables returned by login/heartbeat.",
        "Run a continuous background scan on the main page calling /api/sdk/auth/heartbeat every heartbeat_interval_sec seconds. Terminate/lock the app immediately if valid is false (including OUTDATED_VERSION, NONCE_REQUIRED, NONCE_REUSED), network fails, or signature fails.",
        "Do not build your own token storage or session minting: sessions exist only as server responses to nonce-fresh logins, and replaying traffic produces no session.",
    ],
    "anti_tamper": {
        "license_key_format": (
            "New license keys are compact: 8 lowercase hex characters (example ea8dab6a). "
            "Legacy AKSH-XXXX-XXXX-XXXX-XXXX keys issued before v2.6.0 stay valid, so clients "
            "need no change. Send the key exactly as issued; lookup is case-insensitive. "
            "Admins migrate old keys to the compact format with POST /api/admin/keys/convert-legacy. "
            "Repeated rejected keys are throttled server-side: 5 failures against one APP_ID "
            "return HTTP429 with Retry-After, and a global budget stops APP_ID rotation from "
            "resetting the wall. Do not retry a rejected key in a tight loop - back off using "
            "the Retry-After header."
        ),
        "nonce_policy": (
            "client_nonce is required (>=6 chars) and single-use on /api/sdk/auth/login and "
            "/api/sdk/auth/heartbeat. Replay window is15 minutes, scoped per app (login) or per "
            "session (heartbeat). Replays: HTTP409 NONCE_REUSED on login, "
            "valid=false reason=NONCE_REUSED on heartbeat. Missing/short nonce: HTTP400 "
            "NONCE_REQUIRED on login, valid=false reason=NONCE_REQUIRED on heartbeat. "
            "/api/sdk/auth/validate and /api/sdk/devices/validate accept an optional nonce and "
            "reject reuse with valid=false reason=NONCE_REUSED. Nonces are only spent on "
            "successful responses, so retrying a failed request with the same nonce is safe."
        ),
        "admin_lockout": (
            "Failed admin logins are counted per email+IP over a15-minute window:5 failures -> "
            "60s lock,8 ->5min,12 ->30min. Locked attempts get HTTP429 with a Retry-After header "
            "before any password check runs. A successful login clears the counter."
        ),
        "token_revocation": (
            "Access tokens carry a jti claim. POST /api/auth/logout revokes it immediately and "
            "every admin endpoint then returns HTTP401 detail=Token revoked until the token's "
            "natural exp. Logout also writes an admin.logout audit row."
        ),
        "response_signing": (
            "Ed25519 challenge-response on login, session validate, and heartbeat. Each signed "
            "message binds app_id|app_version|session_token|device_id|nonce|server_time|status, "
            "so a fake server cannot forge proofs and captured proofs cannot be replayed against "
            "a client that checks freshness of server_time and its own nonce."
        ),
        "signed_decisions": (
            "Manifest v1.3.0: /api/sdk/apps/verify, /api/sdk/licenses/verify, "
            "/api/sdk/licenses/status, and /api/sdk/devices/validate now return server_time, "
            "the echoed client_nonce, and an Ed25519 signature over "
            "app_id|app_version|subject|device_id|nonce|server_time|{int(valid)}:{reason}. "
            "subject is '' for app verify, the key_string for license endpoints, and the "
            "session_token for device validate. Clients MUST verify this signature with "
            "SIGNING_PUBLIC_KEY and reject unsigned or invalidly signed valid=true decisions; "
            "this kills fake-server responses and captured-response replay at the client."
        ),
        "client_side_hardening": (
            "Ship the EXE with (1) compile-time XOR string encryption so URLs, key names, and "
            "reason strings never appear as plaintext in .rdata, (2) an anti-debug battery "
            "(IsDebuggerPresent, PEB.NTGlobalFlag, remote debugger port, timing checks) that "
            "exits on detection, (3) a binary self-seal: hash the image at startup and "
            "re-verify on every heartbeat so a patched .exe fails its own integrity check, and "
            "(4) mandatory verification of signed decisions per signed_decisions above. "
            "Server-side decisions stay authoritative: the client only enforces them faster."
        ),
    },
    "credentials": {
        "APP_ID": "Public application identifier (app_ + 24 hex chars). Safe to ship in clients.",
        "APP_SECRET": "Server-side secret derived from a server master key. Optional in SDK requests; send it only from trusted server code. Never ship in client binaries.",
        "API_URL": "Base URL for all REST calls below.",
        "PUBLIC_KEY": "Stable application identifier for logs and correlation. Safe to ship.",
        "PRODUCT_ID": "Short product identifier derived from PUBLIC_KEY. Safe to ship.",
        "SIGNING_PUBLIC_KEY": "32-byte Ed25519 public key (64 hex chars). Embed in clients to verify signed server proofs against tampering or fake servers.",
    },
    "standard_flow": [
        "1. Configure API_URL, APP_ID, SIGNING_PUBLIC_KEY, and LOCAL_APP_VERSION in the target project.",
        "2. On launch, call POST /api/sdk/apps/verify with app_id, app_version, and a random client_nonce; verify the returned Ed25519 signature before trusting valid.",
        "3. On login, call POST /api/sdk/auth/login with app_id, key_string, device_id, app_version, and random client_nonce. username is optional: license-only clients omit it and log in with the key alone.",
        "4. Verify the returned Ed25519 signature against SIGNING_PUBLIC_KEY and check app_version == LOCAL_APP_VERSION.",
        "5. Gate main-page access on the verified session_token and server-delivered variables.",
        "6. Inside the main page, run a continuous heartbeat scanner calling POST /api/sdk/auth/heartbeat every heartbeat_interval_sec seconds.",
        "7. If heartbeat returns valid=false (e.g., OUTDATED_VERSION, KEY_BANNED, SESSION_REVOKED, APP_DISABLED) or invalid signature, immediately close/lock the main page.",
        "8. Verify signatures on every license/device decision too; reject valid=true with a missing or invalid signature (fake-server defense).",
    ],
    "endpoints": [
        {
            "name": "verify_application",
            "method": "POST",
            "path": "/api/sdk/apps/verify",
            "auth": "none",
            "request": {"app_id": "app_...", "app_version": "1.0.0", "client_nonce": "random-32-hex-nonce"},
            "response": {
                "valid": True,
                "version": "1.0.0",
                "enforce_version": True,
                "heartbeat_interval_sec": 30,
                "signing_public_key": "64-hex-chars",
                "server_time": 1700000000,
                "nonce": "random-32-hex-nonce",
                "signature": "ed25519-hex-signature",
                "reason": "OK",
            },
        },
        {
            "name": "verify_license",
            "method": "POST",
            "path": "/api/sdk/licenses/verify",
            "auth": "none",
            "request": {
                "app_id": "app_...",
                "key_string": "ea8dab6a",
                "device_id": "stable-device-uuid",
                "platform": "windows",
                "app_version": "1.0.0",
                "client_nonce": "random-32-hex-nonce",
            },
            "response": {
                "valid": True,
                "status": "active",
                "required_version": "1.0.0",
                "server_time": 1700000000,
                "nonce": "random-32-hex-nonce",
                "signature": "ed25519-hex-signature",
                "reason": "OK",
            },
        },
        {
            "name": "license_status",
            "method": "POST",
            "path": "/api/sdk/licenses/status",
            "auth": "none",
            "request": {
                "app_id": "app_...",
                "key_string": "ea8dab6a",
                "client_nonce": "random-32-hex-nonce",
            },
            "response": {
                "valid": True,
                "status": "active",
                "server_time": 1700000000,
                "nonce": "random-32-hex-nonce",
                "signature": "ed25519-hex-signature",
                "reason": "OK",
            },
        },
        {
            "name": "user_authentication",
            "method": "POST",
            "path": "/api/sdk/auth/login",
            "auth": "none",
            "request": {
                "app_id": "app_...",
                "key_string": "ea8dab6a",
                "username": "user@example.com",
                "device_id": "stable-device-uuid",
                "platform": "windows",
                "app_version": "1.0.0",
                "client_nonce": "random-32-hex-nonce",
            },
            "response": {
                "session_token": "opaque-token",
                "expires_at": "RFC3339",
                "app_id": "app_...",
                "app_version": "1.0.0",
                "heartbeat_interval_sec": 30,
                "server_time": 1700000000,
                "nonce": "random-32-hex-nonce",
                "signature": "ed25519-hex-signature",
                "variables": {},
                "reason": "AUTH_OK",
            },
        },
        {
            "name": "heartbeat_scan",
            "method": "POST",
            "path": "/api/sdk/auth/heartbeat",
            "auth": "none",
            "request": {
                "app_id": "app_...",
                "session_token": "opaque-token",
                "device_id": "stable-device-uuid",
                "app_version": "1.0.0",
                "client_nonce": "random-32-hex-nonce",
            },
            "response": {
                "valid": True,
                "reason": "OK",
                "app_version": "1.0.0",
                "required_version": "1.0.0",
                "heartbeat_interval_sec": 30,
                "server_time": 1700000030,
                "nonce": "random-32-hex-nonce",
                "signature": "ed25519-hex-signature",
                "variables": {},
            },
        },
        {
            "name": "session_validation",
            "method": "POST",
            "path": "/api/sdk/auth/validate",
            "auth": "none",
            "request": {"session_token": "opaque-token", "app_version": "1.0.0"},
            "response": {"valid": True, "reason": "OK"},
        },
        {
            "name": "device_validation",
            "method": "POST",
            "path": "/api/sdk/devices/validate",
            "auth": "none",
            "request": {
                "session_token": "opaque-token",
                "device_id": "stable-device-uuid",
                "app_version": "1.0.0",
                "client_nonce": "random-32-hex-nonce",
            },
            "response": {
                "valid": True,
                "server_time": 1700000000,
                "nonce": "random-32-hex-nonce",
                "signature": "ed25519-hex-signature",
                "reason": "OK",
            },
        },
    ],
    "version_policy": (
        "Version bump (admin PATCH version) is the kill-switch: new logins and license "
        "checks must send the current version, otherwise OUTDATED_VERSION. With "
        "old_version_allowed=false (default) the next heartbeat/validate of an EXE "
        "already running returns valid=false reason=OUTDATED_VERSION (no variables, no "
        "signature) and the EXE is kicked, so it cannot reach its login page. Only if "
        "an admin sets old_version_allowed=true does an already-running EXE keep its "
        "session (valid=true, required_version = new version) until it closes."
    ),
    "auto_update": {
        "description": (
            "Online file auto-update. Admin uploads an EXE/DLL/... under Workspace -> Updates; "
            "the file is stored server-side with SHA-256. A loader reads "
            "GET /api/sdk/updates/manifest?app_id=... for the newest published file per name and "
            "streams it from the returned download_url (no token needed; the URL carries a random UUID)."
        ),
        "manifest": "GET /api/sdk/updates/manifest?app_id={APP_ID}",
        "check": "POST /api/sdk/updates/check {app_id, client_version, local_files:[{file_name, sha256}]}",
        "download": "GET /api/sdk/updates/{release_id}/download",
        "rules": [
            "Download the file to a temporary path, verify its SHA-256 equals the manifest sha256, and only then replace the local file.",
            "Keep a backup of the previous file; never overwrite a running EXE in place - rename it to .old, move the new one in, restart, delete .old on next boot.",
            "Pinned files (pinned=true) must be installed by every loader that does not already have that exact sha256.",
            "The C# client sdk-examples/csharp/AkashUpdater.cs implements this contract.",
        ],
        "sdk_file": "sdk-examples/csharp/AkashUpdater.cs",
    },
    "reason_codes": REASON_DESCRIPTIONS,
}


@router.get("/integration/manifest")
@router.get("/docs/integration.json")
async def integration_manifest() -> dict:
    return INTEGRATION_MANIFEST
