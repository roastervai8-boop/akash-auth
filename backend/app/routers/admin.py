"""Authenticated admin management endpoints."""

import time
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import log_audit
from app.config import settings
from app.db import get_db
from app.deps import require_admin
from app.page_builder import (
    body_digest,
    build_pack_message,
    build_prompt,
    build_snippets,
    get_target,
    new_nonce,
    pack_expiry,
    sign_pack,
    target_list,
)
from app.models import (
    Admin,
    Application,
    AppVariable,
    AuditLog,
    Device,
    KeyStatus,
    LicenseKey,
    Reseller,
    Session,
    SessionStatus,
)
from app.schemas import (
    ApplicationCreate,
    ApplicationOut,
    ApplicationUpdate,
    AppVariableOut,
    AppVariableUpsert,
    AuditLogOut,
    CredentialsOut,
    KeyBulkCreate,
    KeyBulkOut,
    KeyCreate,
    KeyOut,
    KeyStatusUpdate,
    LegacyKeyConvert,
    MessageResponse,
    PageBuilderRequest,
    PageBuilderResponse,
    PageBuilderSnippet,
    ResellerCreate,
    ResellerCreatedOut,
    ResellerOut,
    ResellerUpdate,
    SessionOut,
)
from app.security import (
    derive_app_secret,
    derive_product_id,
    derive_public_key,
    derive_signing_public_key_hex,
    generate_app_id,
    generate_key_string,
    generate_reseller_password,
    hash_password,
    verify_auth_signature,
)
from app.service import (
    application_to_out,
    as_aware,
    duration_to_expiry,
    find_application,
    find_key,
    key_to_out,
    utcnow,
)

router = APIRouter(prefix="/admin", tags=["admin"])

# How many times a generated key may collide before the request gives up.
_KEY_GENERATION_ATTEMPTS = 12


async def _generate_unique_key_string(db: AsyncSession) -> str:
    """Mint a key string that is free in the database.

    The compact format is 32 bits, so a collision is possible once the table
    grows. The unique index is the final authority; this pre-check keeps the
    common case from raising an IntegrityError.
    """
    for _ in range(_KEY_GENERATION_ATTEMPTS):
        candidate = generate_key_string()
        existing = await db.execute(
            select(LicenseKey.id).where(LicenseKey.key_string == candidate)
        )
        if existing.scalar_one_or_none() is None:
            return candidate
    raise HTTPException(status_code=500, detail="Could not generate a unique key")


async def _assert_key_available(db: AsyncSession, key_string: str) -> None:
    existing = await db.execute(
        select(LicenseKey.id).where(LicenseKey.key_string == key_string)
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="That key already exists")



@router.get("/applications", response_model=list[ApplicationOut])
async def list_applications(
    db: AsyncSession = Depends(get_db), admin: Admin = Depends(require_admin)
) -> list[ApplicationOut]:
    apps_result = await db.execute(select(Application).order_by(Application.created_at.desc()))
    apps = apps_result.scalars().all()
    if not apps:
        return []

    key_counts = dict(
        (
            await db.execute(
                select(LicenseKey.application_id, func.count(LicenseKey.id)).group_by(
                    LicenseKey.application_id
                )
            )
        ).all()
    )
    active_key_counts = dict(
        (
            await db.execute(
                select(LicenseKey.application_id, func.count(LicenseKey.id))
                .where(LicenseKey.status == KeyStatus.active)
                .group_by(LicenseKey.application_id)
            )
        ).all()
    )
    active_session_counts = dict(
        (
            await db.execute(
                select(Session.application_id, func.count(Session.id))
                .where(Session.status == SessionStatus.active, Session.expires_at > utcnow())
                .group_by(Session.application_id)
            )
        ).all()
    )
    device_counts = dict(
        (
            await db.execute(
                select(Device.application_id, func.count(Device.id)).group_by(Device.application_id)
            )
        ).all()
    )

    return [
        ApplicationOut(
            id=str(app.id),
            app_id=app.app_id,
            name=app.name,
            version=app.version,
            enforce_version=app.enforce_version,
            update_url=app.update_url,
            heartbeat_interval_sec=app.heartbeat_interval_sec,
            is_active=app.is_active,
            created_at=app.created_at,
            key_count=int(key_counts.get(app.id, 0) or 0),
            active_key_count=int(active_key_counts.get(app.id, 0) or 0),
            active_session_count=int(active_session_counts.get(app.id, 0) or 0),
            device_count=int(device_counts.get(app.id, 0) or 0),
        )
        for app in apps
    ]


@router.post("/applications", response_model=ApplicationOut, status_code=status.HTTP_201_CREATED)
async def create_application(
    payload: ApplicationCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> ApplicationOut:
    for _ in range(10):
        app_id = generate_app_id()
        existing = await find_application(db, app_id)
        if existing is None:
            break
    else:
        raise HTTPException(status_code=500, detail="Could not generate unique APP_ID")

    app = Application(
        app_id=app_id,
        name=payload.name.strip(),
        owner_admin_id=admin.id,
        version=payload.version.strip() or "1.0.0",
        enforce_version=payload.enforce_version,
        update_url=payload.update_url.strip() if payload.update_url else None,
        heartbeat_interval_sec=payload.heartbeat_interval_sec,
    )
    db.add(app)
    await db.flush()

    # Initial keys minted together with the application. The admin-chosen key
    # (typed in the chip input) comes first, then the auto-generated batch.
    minted_keys: list[LicenseKey] = []
    expires_at = duration_to_expiry(payload.initial_key_duration)
    if payload.initial_key:
        await _assert_key_available(db, payload.initial_key)
        minted_keys.append(
            LicenseKey(
                key_string=payload.initial_key,
                application_id=app.id,
                created_by=admin.id,
                label="initial",
                status=KeyStatus.active,
                expires_at=expires_at,
                device_limit=payload.initial_key_device_limit,
            )
        )
    for index in range(payload.initial_key_count):
        minted_keys.append(
            LicenseKey(
                key_string=await _generate_unique_key_string(db),
                application_id=app.id,
                created_by=admin.id,
                label=f"initial-{index + 1}",
                status=KeyStatus.active,
                expires_at=expires_at,
                device_limit=payload.initial_key_device_limit,
            )
        )
    for key in minted_keys:
        db.add(key)
    if minted_keys:
        await db.flush()

    await log_audit(
        db,
        action="application.create",
        target_type="application",
        target_id=app.app_id,
        details={
            "name": app.name,
            "version": app.version,
            "enforce_version": app.enforce_version,
            "initial_key_count": len(minted_keys),
        },
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    return await application_to_out(db, app)


@router.get("/applications/{app_id}", response_model=ApplicationOut)
async def get_application(
    app_id: str,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> ApplicationOut:
    app = await find_application(db, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return await application_to_out(db, app)


@router.patch("/applications/{app_id}", response_model=ApplicationOut)
async def update_application(
    app_id: str,
    payload: ApplicationUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> ApplicationOut:
    app = await find_application(db, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")

    changes: dict[str, object] = {}
    if payload.name is not None:
        cleaned_name = payload.name.strip()
        if not cleaned_name:
            raise HTTPException(status_code=422, detail="Application name cannot be empty")
        if cleaned_name != app.name:
            changes["name"] = {"from": app.name, "to": cleaned_name}
            app.name = cleaned_name
    if payload.version is not None:
        cleaned_ver = payload.version.strip()
        if not cleaned_ver:
            raise HTTPException(status_code=422, detail="Version cannot be empty")
        if cleaned_ver != app.version:
            changes["version"] = {"from": app.version, "to": cleaned_ver}
            app.version = cleaned_ver
    if payload.enforce_version is not None and payload.enforce_version != app.enforce_version:
        changes["enforce_version"] = {"from": app.enforce_version, "to": payload.enforce_version}
        app.enforce_version = payload.enforce_version
    if payload.is_active is not None and payload.is_active != app.is_active:
        changes["is_active"] = {"from": app.is_active, "to": payload.is_active}
        app.is_active = payload.is_active
    if payload.update_url is not None:
        cleaned_url = payload.update_url.strip() or None
        if cleaned_url != app.update_url:
            changes["update_url"] = {"from": app.update_url, "to": cleaned_url}
            app.update_url = cleaned_url
    if (
        payload.heartbeat_interval_sec is not None
        and payload.heartbeat_interval_sec != app.heartbeat_interval_sec
    ):
        changes["heartbeat_interval_sec"] = {
            "from": app.heartbeat_interval_sec,
            "to": payload.heartbeat_interval_sec,
        }
        app.heartbeat_interval_sec = payload.heartbeat_interval_sec

    await log_audit(
        db,
        action="application.update",
        target_type="application",
        target_id=app.app_id,
        details=changes,
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    return await application_to_out(db, app)


@router.get("/applications/{app_id}/credentials", response_model=CredentialsOut)
async def get_credentials(
    app_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> CredentialsOut:
    app = await find_application(db, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    await log_audit(
        db,
        action="application.credentials_view",
        target_type="application",
        target_id=app.app_id,
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    return CredentialsOut(
        app_id=app.app_id,
        app_secret=derive_app_secret(app.app_id),
        api_url=settings.public_api_url.rstrip("/"),
        public_key=derive_public_key(app.app_id),
        product_id=derive_product_id(app.app_id),
        signing_public_key=derive_signing_public_key_hex(app.app_id),
        version=app.version,
        enforce_version=app.enforce_version,
        heartbeat_interval_sec=app.heartbeat_interval_sec,
    )


@router.delete("/applications/{app_id}", response_model=MessageResponse)
async def delete_application(
    app_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> MessageResponse:
    app = await find_application(db, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    await log_audit(
        db,
        action="application.delete",
        target_type="application",
        target_id=app.app_id,
        details={"name": app.name},
        request=request,
        admin_id=admin.id,
    )
    await db.delete(app)
    await db.commit()
    return MessageResponse(message="Application deleted")


@router.get("/applications/{app_id}/variables", response_model=list[AppVariableOut])
async def list_app_variables(
    app_id: str,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> list[AppVariableOut]:
    app = await find_application(db, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    result = await db.execute(
        select(AppVariable)
        .where(AppVariable.application_id == app.id)
        .order_by(AppVariable.key.asc())
    )
    return [AppVariableOut.model_validate(row) for row in result.scalars().all()]


@router.put("/applications/{app_id}/variables/{var_key}", response_model=AppVariableOut)
async def upsert_app_variable(
    app_id: str,
    var_key: str,
    payload: AppVariableUpsert,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> AppVariableOut:
    app = await find_application(db, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    cleaned_key = var_key.strip()
    if not cleaned_key or len(cleaned_key) > 100:
        raise HTTPException(status_code=422, detail="Variable key must be 1..100 characters")

    result = await db.execute(
        select(AppVariable).where(
            AppVariable.application_id == app.id,
            AppVariable.key == cleaned_key,
        )
    )
    variable = result.scalar_one_or_none()
    if variable is None:
        variable = AppVariable(
            application_id=app.id,
            key=cleaned_key,
            value=payload.value,
            is_secret=payload.is_secret,
        )
        db.add(variable)
    else:
        variable.value = payload.value
        variable.is_secret = payload.is_secret
        variable.updated_at = utcnow()
    await db.flush()
    await log_audit(
        db,
        action="application.variable_upsert",
        target_type="app_variable",
        target_id=f"{app.app_id}:{cleaned_key}",
        details={"is_secret": payload.is_secret},
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    await db.refresh(variable)
    return AppVariableOut.model_validate(variable)


@router.delete("/applications/{app_id}/variables/{var_key}", response_model=MessageResponse)
async def delete_app_variable(
    app_id: str,
    var_key: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> MessageResponse:
    app = await find_application(db, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    result = await db.execute(
        select(AppVariable).where(
            AppVariable.application_id == app.id,
            AppVariable.key == var_key.strip(),
        )
    )
    variable = result.scalar_one_or_none()
    if variable is None:
        raise HTTPException(status_code=404, detail="Variable not found")
    await db.delete(variable)
    await log_audit(
        db,
        action="application.variable_delete",
        target_type="app_variable",
        target_id=f"{app.app_id}:{var_key.strip()}",
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    return MessageResponse(message="Variable deleted")


@router.get("/applications/{app_id}/sessions", response_model=list[SessionOut])
async def list_app_sessions(
    app_id: str,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> list[SessionOut]:
    app = await find_application(db, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    result = await db.execute(
        select(Session, LicenseKey.key_string)
        .join(LicenseKey, LicenseKey.id == Session.license_key_id)
        .where(Session.application_id == app.id)
        .order_by(Session.last_seen_at.desc())
        .limit(100)
    )
    return [
        SessionOut(
            id=str(session.id),
            application_id=str(session.application_id),
            license_key_id=str(session.license_key_id),
            key_string=key_string,
            device_id=session.device_id,
            app_version=session.app_version,
            status=session.status,
            created_at=session.created_at,
            expires_at=session.expires_at,
            last_seen_at=session.last_seen_at,
            last_heartbeat_at=as_aware(session.last_heartbeat_at),
        )
        for session, key_string in result.all()
    ]


@router.delete("/sessions/{session_id}", response_model=MessageResponse)
async def revoke_session(
    session_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> MessageResponse:
    try:
        uid = UUID(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Session not found") from exc
    session = await db.get(Session, uid)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    session.status = SessionStatus.revoked
    await log_audit(
        db,
        action="session.revoke",
        target_type="session",
        target_id=str(session.id),
        details={"device_id": session.device_id},
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    return MessageResponse(message="Session revoked")


@router.get("/keys", response_model=list[KeyOut])
async def list_keys(
    application_id: str | None = None,
    reseller_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> list[KeyOut]:
    query = (
        select(
            LicenseKey,
            Application.app_id,
            Application.name,
            func.count(Device.id).label("device_count"),
        )
        .join(Application, Application.id == LicenseKey.application_id)
        .outerjoin(Device, Device.license_key_id == LicenseKey.id)
        .group_by(LicenseKey.id, Application.app_id, Application.name)
    )
    if application_id:
        app = await find_application(db, application_id)
        if app is None:
            return []
        query = query.where(LicenseKey.application_id == app.id)
    if reseller_id:
        # Drill-down: only keys this reseller minted (admin overview panel).
        try:
            reseller_uuid = UUID(reseller_id)
        except ValueError:
            return []
        query = query.where(LicenseKey.reseller_id == reseller_uuid)
    query = query.order_by(LicenseKey.created_at.desc())
    result = await db.execute(query)
    return [
        KeyOut(
            id=str(key.id),
            key_string=key.key_string,
            application_id=str(key.application_id),
            application_app_id=app_public_id,
            application_name=app_name,
            label=key.label,
            status=key.status,
            expires_at=as_aware(key.expires_at),
            device_limit=key.device_limit,
            created_at=key.created_at,
            activated_at=as_aware(key.activated_at),
            last_used_at=as_aware(key.last_used_at),
            device_count=int(device_count or 0),
        )
        for key, app_public_id, app_name, device_count in result.all()
    ]


@router.post("/keys", response_model=KeyOut, status_code=status.HTTP_201_CREATED)
async def create_key(
    payload: KeyCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> KeyOut:
    app = await find_application(db, payload.application_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    if payload.key_string:
        await _assert_key_available(db, payload.key_string)
        key_string = payload.key_string
    else:
        key_string = await _generate_unique_key_string(db)
    key = LicenseKey(
        key_string=key_string,
        application_id=app.id,
        created_by=admin.id,
        label=payload.label.strip() if payload.label else None,
        status=KeyStatus.active,
        expires_at=duration_to_expiry(payload.duration),
        device_limit=payload.device_limit,
    )
    db.add(key)
    await db.flush()
    await log_audit(
        db,
        action="key.create",
        target_type="license_key",
        target_id=key.key_string,
        details={
            "application_id": app.app_id,
            "duration": payload.duration,
            "device_limit": payload.device_limit,
            "custom": bool(payload.key_string),
        },
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    return await key_to_out(db, key)


@router.post("/keys/bulk", response_model=KeyBulkOut, status_code=status.HTTP_201_CREATED)
async def create_keys_bulk(
    payload: KeyBulkCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> KeyBulkOut:
    """Mint several keys at once and report the exact count that was made."""
    app = await find_application(db, payload.application_id)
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
                created_by=admin.id,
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
            action="key.create",
            target_type="license_key",
            target_id=key.key_string,
            details={
                "application_id": app.app_id,
                "duration": payload.duration,
                "device_limit": payload.device_limit,
                "bulk": True,
            },
            request=request,
            admin_id=admin.id,
        )
    await db.commit()

    return KeyBulkOut(
        count=len(minted),
        keys=[await key_to_out(db, key) for key in minted],
    )


@router.post("/keys/convert-legacy", response_model=KeyBulkOut)
async def convert_legacy_keys(
    request: Request,
    payload: LegacyKeyConvert | None = None,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> KeyBulkOut:
    """Rewrite every legacy AKSH-XXXX-XXXX-XXXX-XXXX key to a compact key.

    The old string stops resolving the moment the row is rewritten, so the
    caller must hand the returned keys to whoever holds the old one. Each
    conversion is its own audit row with the new key as the target.
    """
    stmt = (
        select(LicenseKey)
        .where(LicenseKey.key_string.like("AKSH-%"))
        .order_by(LicenseKey.created_at.asc())
    )
    if payload and payload.application_id:
        app = await find_application(db, payload.application_id)
        if app is None:
            raise HTTPException(status_code=404, detail="Application not found")
        stmt = stmt.where(LicenseKey.application_id == app.id)

    legacy_keys = (await db.execute(stmt)).scalars().all()
    app_ids = dict((await db.execute(select(Application.id, Application.app_id))).all())

    converted: list[LicenseKey] = []
    for key in legacy_keys:
        # _generate_unique_key_string pre-checks against the table, so a
        # converted key can never collide with an existing compact one.
        key.key_string = await _generate_unique_key_string(db)
        converted.append(key)
    await db.flush()

    for key in converted:
        await log_audit(
            db,
            action="key.convert_legacy",
            target_type="license_key",
            target_id=key.key_string,
            details={
                "application_id": app_ids.get(key.application_id),
                "format": "compact",
            },
            request=request,
            admin_id=admin.id,
        )
    await db.commit()

    return KeyBulkOut(
        count=len(converted),
        keys=[await key_to_out(db, key) for key in converted],
    )


# ---------------------------------------------------------------------------
# Resellers — usernames that sell keys for one application.
# ---------------------------------------------------------------------------


async def _find_reseller(db: AsyncSession, reseller_id: str) -> Reseller | None:
    try:
        uuid_value = UUID(reseller_id)
    except ValueError:
        return None
    return await db.get(Reseller, uuid_value)


def _reseller_out(
    reseller: Reseller,
    app: Application | None,
    key_count: int,
    password: str | None = None,
) -> ResellerCreatedOut:
    return ResellerCreatedOut(
        id=str(reseller.id),
        username=reseller.username,
        application_app_id=app.app_id if app else None,
        application_name=app.name if app else None,
        is_active=reseller.is_active,
        created_at=reseller.created_at,
        last_login_at=reseller.last_login_at,
        key_count=key_count,
        password=password,
    )


async def _reseller_key_count(db: AsyncSession, reseller_id: UUID) -> int:
    result = await db.execute(
        select(func.count(LicenseKey.id)).where(LicenseKey.reseller_id == reseller_id)
    )
    return int(result.scalar_one() or 0)


@router.post("/resellers", response_model=ResellerCreatedOut, status_code=status.HTTP_201_CREATED)
async def create_reseller(
    payload: ResellerCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> ResellerCreatedOut:
    """Create a reseller username for one application.

    The password is generated server-side when not supplied and returned
    exactly once — only its Argon2 hash is ever stored.
    """
    app = await find_application(db, payload.application_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")

    existing = await db.execute(
        select(Reseller.id).where(Reseller.username == payload.username)
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="That username is already taken")

    password = payload.password or generate_reseller_password()
    reseller = Reseller(
        username=payload.username,
        password_hash=hash_password(password),
        application_id=app.id,
        created_by=admin.id,
    )
    db.add(reseller)
    await db.flush()

    await log_audit(
        db,
        action="reseller.create",
        target_type="reseller",
        target_id=reseller.username,
        details={
            "application_id": app.app_id,
            "generated_password": payload.password is None,
        },
        request=request,
        admin_id=admin.id,
    )
    await db.commit()

    return _reseller_out(reseller, app, 0, password=password)


@router.get("/resellers", response_model=list[ResellerOut])
async def list_resellers(
    application_id: str | None = Query(default=None, max_length=100),
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> list[ResellerOut]:
    stmt = select(Reseller).order_by(Reseller.created_at.desc())
    if application_id:
        app = await find_application(db, application_id)
        if app is None:
            raise HTTPException(status_code=404, detail="Application not found")
        stmt = stmt.where(Reseller.application_id == app.id)

    resellers = (await db.execute(stmt)).scalars().all()
    if not resellers:
        return []

    app_rows = {
        row.id: row
        for row in (
            await db.execute(
                select(Application).where(
                    Application.id.in_({reseller.application_id for reseller in resellers})
                )
            )
        ).scalars().all()
    }
    counts = dict(
        (
            await db.execute(
                select(LicenseKey.reseller_id, func.count(LicenseKey.id))
                .where(LicenseKey.reseller_id.in_({reseller.id for reseller in resellers}))
                .group_by(LicenseKey.reseller_id)
            )
        ).all()
    )

    return [
        ResellerOut(
            id=str(reseller.id),
            username=reseller.username,
            application_app_id=(app_rows[reseller.application_id].app_id
                                if reseller.application_id in app_rows else None),
            application_name=(app_rows[reseller.application_id].name
                              if reseller.application_id in app_rows else None),
            is_active=reseller.is_active,
            created_at=reseller.created_at,
            last_login_at=reseller.last_login_at,
            key_count=int(counts.get(reseller.id, 0)),
        )
        for reseller in resellers
    ]


@router.patch("/resellers/{reseller_id}", response_model=ResellerCreatedOut)
async def update_reseller(
    reseller_id: str,
    payload: ResellerUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> ResellerCreatedOut:
    """Toggle a reseller on/off, or reset their password.

    Deactivation takes effect on the next API call: ``require_reseller``
    re-reads ``is_active`` for every request, so a disabled reseller's
    live token dies immediately.
    """
    reseller = await _find_reseller(db, reseller_id)
    if reseller is None:
        raise HTTPException(status_code=404, detail="Reseller not found")
    app = await db.get(Application, reseller.application_id)

    if payload.is_active is not None:
        reseller.is_active = payload.is_active
    password = None
    if payload.password:
        password = payload.password
        reseller.password_hash = hash_password(password)
    elif payload.reset_password:
        password = generate_reseller_password()
        reseller.password_hash = hash_password(password)

    await log_audit(
        db,
        action="reseller.password_reset" if password else "reseller.update",
        target_type="reseller",
        target_id=reseller.username,
        details={
            "application_id": app.app_id if app else None,
            "is_active": reseller.is_active,
            "password_reset": bool(password),
        },
        request=request,
        admin_id=admin.id,
    )
    await db.commit()

    return _reseller_out(
        reseller, app, await _reseller_key_count(db, reseller.id), password=password
    )


@router.delete("/resellers/{reseller_id}", response_model=MessageResponse)
async def delete_reseller(
    reseller_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> MessageResponse:
    """Delete a reseller. Their minted keys stay (reseller_id SET NULL),
    so sold licenses keep working after the account is removed."""
    reseller = await _find_reseller(db, reseller_id)
    if reseller is None:
        raise HTTPException(status_code=404, detail="Reseller not found")
    app = await db.get(Application, reseller.application_id)
    username = reseller.username

    await db.delete(reseller)
    await log_audit(
        db,
        action="reseller.delete",
        target_type="reseller",
        target_id=username,
        details={"application_id": app.app_id if app else None},
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    return MessageResponse(message="Reseller deleted")


@router.patch("/keys/{key_id}", response_model=KeyOut)
async def update_key_status(
    key_id: str,
    payload: KeyStatusUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> KeyOut:
    key = await find_key(db, key_id)
    if key is None:
        raise HTTPException(status_code=404, detail="Key not found")
    changes: dict[str, object] = {}
    if payload.status is not None:
        previous = key.status.value
        key.status = KeyStatus(payload.status)
        changes["status"] = {"from": previous, "to": payload.status}
    if payload.device_limit is not None:
        previous_limit = key.device_limit
        key.device_limit = payload.device_limit
        changes["device_limit"] = {"from": previous_limit, "to": payload.device_limit}
    await log_audit(
        db,
        action="key.update",
        target_type="license_key",
        target_id=key.key_string,
        details=changes,
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    return await key_to_out(db, key)


@router.post("/keys/{key_id}/reset-hwid", response_model=KeyOut)
async def reset_key_hwid(
    key_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> KeyOut:
    key = await find_key(db, key_id)
    if key is None:
        raise HTTPException(status_code=404, detail="Key not found")
    await db.execute(delete(Device).where(Device.license_key_id == key.id))
    sessions_result = await db.execute(
        select(Session).where(
            Session.license_key_id == key.id,
            Session.status == SessionStatus.active,
        )
    )
    for session in sessions_result.scalars().all():
        session.status = SessionStatus.revoked
    await log_audit(
        db,
        action="key.reset_hwid",
        target_type="license_key",
        target_id=key.key_string,
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    return await key_to_out(db, key)


@router.delete("/keys/{key_id}", response_model=MessageResponse)
async def delete_key(
    key_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> MessageResponse:
    key = await find_key(db, key_id)
    if key is None:
        raise HTTPException(status_code=404, detail="Key not found")
    await log_audit(
        db,
        action="key.delete",
        target_type="license_key",
        target_id=key.key_string,
        request=request,
        admin_id=admin.id,
    )
    await db.delete(key)
    await db.commit()
    return MessageResponse(message="Key deleted")


@router.get("/audit-logs", response_model=list[AuditLogOut])
async def list_audit_logs(
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> list[AuditLogOut]:
    """Admin actions only; SDK run/login activity lives in /activity/*."""
    result = await db.execute(
        select(AuditLog)
        .where(AuditLog.action.notlike("sdk.%"))
        .order_by(AuditLog.created_at.desc())
        .limit(100)
    )
    return [AuditLogOut.model_validate(row) for row in result.scalars().all()]


@router.get("/activity/logins", response_model=list[AuditLogOut])
async def list_login_activity(
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> list[AuditLogOut]:
    """Every SDK key login attempt with IP, PC name, platform, and key info."""
    result = await db.execute(
        select(AuditLog)
        .where(AuditLog.action.in_(("sdk.login", "sdk.login_failed")))
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    )
    return [AuditLogOut.model_validate(row) for row in result.scalars().all()]


@router.get("/activity/runs", response_model=list[AuditLogOut])
async def list_run_activity(
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> list[AuditLogOut]:
    """EXE run check-ins: license startup checks and first heartbeat scans."""
    result = await db.execute(
        select(AuditLog)
        .where(AuditLog.action == "sdk.run")
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    )
    return [AuditLogOut.model_validate(row) for row in result.scalars().all()]


# ---------------------------------------------------------------------------
# Main Page Builder — protected content delivery
# ---------------------------------------------------------------------------


@router.get("/page-builder/targets")
async def list_builder_targets(
    admin: Admin = Depends(require_admin),
) -> list[dict[str, str]]:
    """Supported integration targets. Labels only — no protected content."""
    return target_list()


@router.post("/page-builder", response_model=PageBuilderResponse)
async def generate_page_builder(
    payload: PageBuilderRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> PageBuilderResponse:
    """Deliver the protected AI prompt / manual snippets for one app.

    The text lives only on the server. It is signed with the application's
    Ed25519 key, so the admin can verify that the pack was issued by
    AKASH AUTH and was not tampered with in transit.
    """
    app = await find_application(db, payload.app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")

    target = get_target(payload.target)
    if target is None:
        raise HTTPException(status_code=400, detail="Unsupported target")

    api_url = settings.public_api_url.rstrip("/")
    pub_key = derive_signing_public_key_hex(app.app_id)

    prompt: str | None = None
    snippets: list[PageBuilderSnippet] = []
    if payload.mode in ("prompt", "both"):
        prompt = build_prompt(
            target.id,
            api_url=api_url,
            app_id=app.app_id,
            app_name=app.name,
            version=app.version,
            pub_key=pub_key,
            feature=payload.feature or "",
        )
    if payload.mode in ("manual", "both"):
        snippets = [
            PageBuilderSnippet(**item)
            for item in build_snippets(
                target.id,
                api_url=api_url,
                app_id=app.app_id,
                version=app.version,
                pub_key=pub_key,
            )
        ]

    body_parts: list[str] = []
    if prompt:
        body_parts.append(prompt)
    body_parts.extend(item.content for item in snippets)
    body = "\n\n".join(body_parts)

    server_time = int(time.time())
    nonce = new_nonce()
    signature = sign_pack(
        app_id=app.app_id,
        target=target.id,
        mode=payload.mode,
        server_time=server_time,
        nonce=nonce,
        body=body,
    )

    await log_audit(
        db,
        action="admin.page_builder_generated",
        target_type="application",
        target_id=app.app_id,
        details={
            "target": target.id,
            "mode": payload.mode,
            "nonce": nonce,
            "snippet_count": len(snippets),
            "has_prompt": prompt is not None,
        },
        request=request,
        admin_id=admin.id,
    )
    await db.commit()

    return PageBuilderResponse(
        app_id=app.app_id,
        app_name=app.name,
        target=target.id,
        target_label=target.label,
        mode=payload.mode,
        prompt=prompt,
        snippets=snippets,
        server_time=server_time,
        nonce=nonce,
        signature=signature,
        signing_public_key=pub_key,
        expires_at=pack_expiry(),
    )


@router.post("/page-builder/verify")
async def verify_page_builder_pack(
    payload: dict[str, Any],
    admin: Admin = Depends(require_admin),
) -> dict[str, Any]:
    """Verify a delivered pack against the signature shown next to it."""
    app_id = str(payload.get("app_id", "")).strip()
    target = str(payload.get("target", "")).strip()
    mode = str(payload.get("mode", "")).strip()
    nonce = str(payload.get("nonce", "")).strip()
    signature = str(payload.get("signature", "")).strip()
    body = str(payload.get("body", ""))
    server_time = int(payload.get("server_time", 0) or 0)

    app = await find_application(db, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")

    message = build_pack_message(
        app_id=app.app_id,
        target=target,
        mode=mode,
        server_time=server_time,
        nonce=nonce,
        digest=body_digest(body),
    )
    valid = verify_auth_signature(
        derive_signing_public_key_hex(app.app_id), message, signature
    )
    return {"valid": valid, "message": message}
