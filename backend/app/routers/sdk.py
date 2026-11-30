"""Public SDK endpoints and the machine-readable integration manifest."""

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_db
from app.models import KeyStatus, LicenseKey, Session, SessionStatus
from app.schemas import (
    AppVerifyRequest,
    AppVerifyResponse,
    DeviceValidateRequest,
    DeviceValidateResponse,
    KeyStatusRequest,
    KeyStatusResponse,
    SessionValidateRequest,
    SessionValidateResponse,
    UserAuthRequest,
    UserAuthResponse,
)
from app.security import generate_session_token, hash_token, verify_app_secret
from app.service import (
    as_aware,
    find_application,
    session_expiry_for,
    utcnow,
    validate_license,
    validate_session,
)

router = APIRouter(tags=["sdk"])

REASON_DESCRIPTIONS = {
    "OK": "Operation succeeded.",
    "INVALID_APP": "APP_ID does not exist.",
    "APP_DISABLED": "The application was disabled by the administrator.",
    "APP_SECRET_INVALID": "APP_SECRET does not match APP_ID. Send it only from trusted server code.",
    "INVALID_KEY": "Key does not exist.",
    "KEY_APP_MISMATCH": "The key belongs to a different application.",
    "KEY_INACTIVE": "The key is inactive.",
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
}


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "akash-auth", "protocol": "akash-auth/v1"}


@router.post("/sdk/apps/verify", response_model=AppVerifyResponse)
async def verify_app(
    payload: AppVerifyRequest, db: AsyncSession = Depends(get_db)
) -> AppVerifyResponse:
    app = await find_application(db, payload.app_id)
    if app is None:
        return AppVerifyResponse(valid=False, reason="INVALID_APP")
    if not app.is_active:
        return AppVerifyResponse(valid=False, application_id=str(app.id), name=app.name, reason="APP_DISABLED")
    if payload.app_secret is not None and not verify_app_secret(app.app_id, payload.app_secret):
        return AppVerifyResponse(
            valid=False, application_id=str(app.id), name=app.name, reason="APP_SECRET_INVALID"
        )
    return AppVerifyResponse(valid=True, application_id=str(app.id), name=app.name, reason="OK")


@router.post("/sdk/licenses/verify", response_model=KeyStatusResponse)
async def verify_license(
    payload: KeyStatusRequest, db: AsyncSession = Depends(get_db)
) -> KeyStatusResponse:
    result = await validate_license(
        db,
        app_id=payload.app_id,
        app_secret=payload.app_secret,
        key_string=payload.key_string.strip(),
        device_id=payload.device_id,
        platform=payload.platform,
        app_version=payload.app_version,
        bind_device=bool(payload.device_id),
        commit=True,
    )
    app_id = str(result.application.id) if result.application else None
    return KeyStatusResponse(
        valid=result.valid,
        application_id=app_id,
        status=result.key.status.value if result.key else None,
        expires_at=as_aware(result.key.expires_at) if result.key else None,
        device_limit=result.key.device_limit if result.key else None,
        device_count=result.device_count,
        reason=result.reason,
    )


@router.post("/sdk/licenses/status", response_model=KeyStatusResponse)
async def license_status(
    payload: KeyStatusRequest, db: AsyncSession = Depends(get_db)
) -> KeyStatusResponse:
    result = await validate_license(
        db,
        app_id=payload.app_id,
        app_secret=payload.app_secret,
        key_string=payload.key_string.strip(),
        device_id=None,
        bind_device=False,
        commit=False,
    )
    return KeyStatusResponse(
        valid=result.valid,
        application_id=str(result.application.id) if result.application else None,
        status=result.key.status.value if result.key else None,
        expires_at=as_aware(result.key.expires_at) if result.key else None,
        device_limit=result.key.device_limit if result.key else None,
        device_count=result.device_count,
        reason=result.reason,
    )


@router.post("/sdk/auth/login", response_model=UserAuthResponse)
async def user_login(
    payload: UserAuthRequest, db: AsyncSession = Depends(get_db)
) -> UserAuthResponse:
    result = await validate_license(
        db,
        app_id=payload.app_id,
        app_secret=payload.app_secret,
        key_string=payload.key_string.strip(),
        device_id=payload.device_id,
        platform=payload.platform,
        app_version=payload.app_version,
        bind_device=True,
        commit=False,
    )
    if not result.valid or result.key is None or result.application is None:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=result.reason)

    token = generate_session_token()
    expires_at = await session_expiry_for(result.key)
    session = Session(
        application_id=result.application.id,
        license_key_id=result.key.id,
        device_id=payload.device_id[:255],
        token_hash=hash_token(token),
        status=SessionStatus.active,
        expires_at=expires_at,
        last_seen_at=utcnow(),
    )
    db.add(session)
    await db.commit()
    return UserAuthResponse(
        session_token=token,
        expires_at=as_aware(expires_at) or expires_at,
        application_id=str(result.application.id),
        license_key_id=str(result.key.id),
        device_id=payload.device_id,
    )


@router.post("/sdk/auth/validate", response_model=SessionValidateResponse)
async def validate_auth_session(
    payload: SessionValidateRequest, db: AsyncSession = Depends(get_db)
) -> SessionValidateResponse:
    result = await validate_session(db, payload.session_token, touch=True, commit=True)
    session = result.session
    return SessionValidateResponse(
        valid=result.reason == "OK",
        application_id=str(session.application_id) if session else None,
        license_key_id=str(session.license_key_id) if session else None,
        device_id=session.device_id if session else None,
        expires_at=as_aware(session.expires_at) if session else None,
        reason=result.reason,
    )


@router.post("/sdk/devices/validate", response_model=DeviceValidateResponse)
async def validate_device(
    payload: DeviceValidateRequest, db: AsyncSession = Depends(get_db)
) -> DeviceValidateResponse:
    session_result = await validate_session(db, payload.session_token)
    session = session_result.session
    if session_result.reason != "OK" or session is None:
        return DeviceValidateResponse(valid=False, reason=session_result.reason)
    if session.device_id != payload.device_id:
        return DeviceValidateResponse(
            valid=False,
            application_id=str(session.application_id),
            device_id=session.device_id,
            reason="DEVICE_MISMATCH",
        )
    key = await db.get(LicenseKey, session.license_key_id)
    if key is None or key.status != KeyStatus.active:
        return DeviceValidateResponse(
            valid=False, application_id=str(session.application_id), reason="KEY_NOW_INVALID"
        )
    result = await db.execute(
        select(Session).where(Session.token_hash == hash_token(payload.session_token))
    )
    session_row = result.scalar_one_or_none()
    if session_row is not None:
        session_row.last_seen_at = utcnow()
        await db.commit()
    return DeviceValidateResponse(
        valid=True,
        application_id=str(session.application_id),
        device_id=session.device_id,
        reason="OK",
    )


INTEGRATION_MANIFEST = {
    "protocol": "akash-auth/v1",
    "name": "AKASH AUTH Universal License Authentication Protocol",
    "version": "1.0.0",
    "description": (
        "Machine-readable integration contract for AI coding agents and SDK authors. "
        "AKASH AUTH validates licenses on the server; credentials identify the application "
        "and must never be treated as source-code modifiers. An agent must implement the "
        "HTTP calls below inside the target project."
    ),
    "critical_instructions_for_ai_agents": [
        "Credentials identify the application. They do not magically modify source code.",
        "Read this manifest, then implement the REST calls in the target application's language.",
        "Never embed APP_SECRET in client-side, mobile, or desktop binaries. Use it only in trusted server-side configuration.",
        "All license decisions must be made by the AKASH AUTH server, never by the client.",
        "Treat any non-OK reason code as failed authentication and deny access.",
        "Store the session token in a secure platform storage (Keychain, Credential Manager, encrypted local store).",
        "Call /api/sdk/auth/validate on startup and before protected actions; call /api/sdk/licenses/status for a non-mutating check.",
        "If the API is unreachable, fail closed unless the product explicitly allows offline grace and you implement it yourself.",
    ],
    "credentials": {
        "APP_ID": "Public application identifier (app_ + 24 hex chars). Safe to ship in clients.",
        "APP_SECRET": "Server-side secret derived from a server master key. Optional in SDK requests; send it only from trusted server code to prove app identity. Never ship in client code.",
        "API_URL": "Base URL for all REST calls below.",
        "PUBLIC_KEY": "Stable application identifier for logs and cryptographic correlation. Safe to ship.",
        "PRODUCT_ID": "Short product identifier derived from PUBLIC_KEY. Safe to ship.",
        "derivation": "APP_SECRET, PUBLIC_KEY and PRODUCT_ID are HMAC-SHA256 derivations of APP_ID using APP_SECRET_MASTER_KEY. The master key is never exposed via API.",
    },
    "standard_flow": [
        "1. Configure API_URL, APP_ID, APP_SECRET (server-side only), PRODUCT_ID in the target project.",
        "2. On first launch, call POST /api/sdk/apps/verify to confirm the application exists.",
        "3. Call POST /api/sdk/licenses/verify with APP_ID, license key and device_id to bind/verify a device.",
        "4. Call POST /api/sdk/auth/login with the same fields and a username to obtain a session_token.",
        "5. Store session_token securely. Call POST /api/sdk/auth/validate before protected actions.",
        "6. Call POST /api/sdk/devices/validate when a protected action must be tied to the bound device.",
        "7. On SESSION_EXPIRED or KEY_NOW_INVALID, prompt the user for a valid key and repeat step 3.",
    ],
    "endpoints": [
        {
            "name": "verify_application",
            "method": "POST",
            "path": "/api/sdk/apps/verify",
            "auth": "none",
            "request": {"app_id": "app_...", "app_secret": "optional-server-side-only"},
            "response": {"valid": True, "application_id": "uuid", "name": "string", "reason": "OK"},
        },
        {
            "name": "verify_license",
            "method": "POST",
            "path": "/api/sdk/licenses/verify",
            "auth": "none",
            "side_effects": "Binds device_id to the key when provided and updates last-used timestamps.",
            "request": {
                "app_id": "app_...",
                "app_secret": "optional-server-side-only",
                "key_string": "AKSH-XXXX-XXXX-XXXX-XXXX",
                "device_id": "stable-device-uuid",
                "platform": "windows|linux|macos|android|ios",
                "app_version": "1.0.0",
            },
            "response": {
                "valid": True,
                "application_id": "uuid",
                "status": "active",
                "expires_at": "RFC3339 or null",
                "device_limit": 1,
                "device_count": 1,
                "reason": "OK",
            },
        },
        {
            "name": "license_status",
            "method": "POST",
            "path": "/api/sdk/licenses/status",
            "auth": "none",
            "side_effects": "none; does not bind a device",
            "request": {
                "app_id": "app_...",
                "app_secret": "optional-server-side-only",
                "key_string": "AKSH-XXXX-XXXX-XXXX-XXXX",
            },
            "response": {"valid": True, "status": "active", "expires_at": None, "reason": "OK"},
        },
        {
            "name": "user_authentication",
            "method": "POST",
            "path": "/api/sdk/auth/login",
            "auth": "none",
            "request": {
                "app_id": "app_...",
                "app_secret": "optional-server-side-only",
                "key_string": "AKSH-XXXX-XXXX-XXXX-XXXX",
                "username": "user@example.com",
                "device_id": "stable-device-uuid",
                "platform": "windows",
                "app_version": "1.0.0",
            },
            "response": {
                "session_token": "opaque-token",
                "expires_at": "RFC3339",
                "application_id": "uuid",
                "license_key_id": "uuid",
                "device_id": "stable-device-uuid",
                "reason": "AUTH_OK",
            },
        },
        {
            "name": "session_validation",
            "method": "POST",
            "path": "/api/sdk/auth/validate",
            "auth": "none",
            "request": {"session_token": "opaque-token"},
            "response": {"valid": True, "application_id": "uuid", "device_id": "string", "expires_at": "RFC3339", "reason": "OK"},
        },
        {
            "name": "device_validation",
            "method": "POST",
            "path": "/api/sdk/devices/validate",
            "auth": "none",
            "request": {"session_token": "opaque-token", "device_id": "stable-device-uuid", "platform": "windows", "app_version": "1.0.0"},
            "response": {"valid": True, "application_id": "uuid", "device_id": "string", "reason": "OK"},
        },
    ],
    "reason_codes": REASON_DESCRIPTIONS,
    "failure_policy": {
        "http_status_for_login_failure": 403,
        "client_behavior": "Deny access on any response where valid is false or reason is not OK/AUTH_OK.",
        "expired_keys": "KEY_EXPIRED - administrator must issue a new key.",
        "banned_keys": "KEY_BANNED - do not allow re-authentication.",
        "inactive_keys": "KEY_INACTIVE - key exists but is disabled.",
    },
    "sdk_guidance": {
        "cpp": "Use a HTTPS client (libcurl, WinHTTP, or Qt QNetworkAccessManager). Build JSON request bodies, parse reason/valid, and cache session_token in an OS-secure store. Do not hardcode APP_SECRET in the binary.",
        "csharp": "Use HttpClient with StringContent(JsonContent.Create(request)), deserialize into matching records, and store the token with DPAPI or the platform credential store.",
        "android": "Use OkHttp/Retrofit from a background thread, obtain a stable device_id via Settings.Secure.ANDROID_ID or an app-generated UUID stored in encrypted SharedPreferences, and never ship APP_SECRET in the APK.",
        "python": "Use httpx.Client or requests with a timeout, check response.raise_for_status(), and read reason/valid from the JSON body.",
        "other": "Any runtime with HTTPS and JSON can integrate. Send Content-Type: application/json and follow the standard_flow exactly.",
    },
    "integration_example_python": (
        "import httpx\n"
        "API='http://localhost:8000'\n"
        "APP_ID='app_...'\n"
        "APP_SECRET=None  # load from server-side config, never from client code\n"
        "KEY='AKSH-XXXX-XXXX-XXXX-XXXX'\n"
        "DEVICE='stable-device-uuid'\n"
        "r=httpx.post(f'{API}/api/sdk/auth/login',json={'app_id':APP_ID,'app_secret':APP_SECRET,'key_string':KEY,'username':'user','device_id':DEVICE,'platform':'python','app_version':'1.0.0'},timeout=10)\n"
        "r.raise_for_status()\n"
        "data=r.json()\n"
        "assert data['reason']=='AUTH_OK', data['reason']\n"
        "token=data['session_token']\n"
        "check=httpx.post(f'{API}/api/sdk/auth/validate',json={'session_token':token},timeout=10).json()\n"
        "assert check['valid'] is True, check['reason']\n"
    ),
    "security_notes": [
        "HTTPS is required outside localhost.",
        "Rate limiting is enabled by default.",
        "Admin endpoints require a bearer JWT obtained from POST /api/auth/login.",
        "Audit logs record application and key changes. APP_SECRET is never logged.",
        "Set ENVIRONMENT=production, strong JWT_SECRET and APP_SECRET_MASTER_KEY, and SECURE_COOKIE=true in production.",
    ],
}


@router.get("/integration/manifest")
@router.get("/docs/integration.json")
async def integration_manifest() -> dict:
    return INTEGRATION_MANIFEST
