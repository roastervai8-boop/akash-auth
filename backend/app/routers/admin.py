"""Authenticated admin management endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import log_audit
from app.config import settings
from app.db import get_db
from app.deps import require_admin
from app.models import Admin, Application, AuditLog, Device, KeyStatus, LicenseKey
from app.schemas import (
    ApplicationCreate,
    ApplicationOut,
    AuditLogOut,
    CredentialsOut,
    KeyCreate,
    KeyOut,
    KeyStatusUpdate,
    MessageResponse,
)
from app.security import (
    derive_app_secret,
    derive_product_id,
    derive_public_key,
    generate_app_id,
    generate_key_string,
)
from app.service import application_to_out, duration_to_expiry, find_application, find_key, key_to_out

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/applications", response_model=list[ApplicationOut])
async def list_applications(
    db: AsyncSession = Depends(get_db), admin: Admin = Depends(require_admin)
) -> list[ApplicationOut]:
    result = await db.execute(
        select(Application, func.count(LicenseKey.id).label("key_count"))
        .outerjoin(LicenseKey, LicenseKey.application_id == Application.id)
        .group_by(Application.id)
        .order_by(Application.created_at.desc())
    )
    output: list[ApplicationOut] = []
    for app, count in result.all():
        item = await application_to_out(db, app)
        item.key_count = int(count or 0)
        output.append(item)
    return output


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

    app = Application(app_id=app_id, name=payload.name.strip(), owner_admin_id=admin.id)
    db.add(app)
    await db.flush()
    await log_audit(
        db,
        action="application.create",
        target_type="application",
        target_id=app.app_id,
        details={"name": app.name},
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


@router.get("/keys", response_model=list[KeyOut])
async def list_keys(
    application_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> list[KeyOut]:
    query = (
        select(LicenseKey, Application.name, func.count(Device.id).label("device_count"))
        .join(Application, Application.id == LicenseKey.application_id)
        .outerjoin(Device, Device.license_key_id == LicenseKey.id)
        .group_by(LicenseKey.id, Application.name)
    )
    if application_id:
        app = await find_application(db, application_id)
        if app is None:
            return []
        query = query.where(LicenseKey.application_id == app.id)
    query = query.order_by(LicenseKey.created_at.desc())
    result = await db.execute(query)
    output: list[KeyOut] = []
    for key, app_name, device_count in result.all():
        item = await key_to_out(db, key)
        item.application_name = app_name
        item.device_count = int(device_count or 0)
        output.append(item)
    return output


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
    key = LicenseKey(
        key_string=generate_key_string(),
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
        },
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    return await key_to_out(db, key)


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
    previous = key.status.value
    key.status = KeyStatus(payload.status)
    await log_audit(
        db,
        action="key.status_update",
        target_type="license_key",
        target_id=key.key_string,
        details={"from": previous, "to": payload.status},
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
    result = await db.execute(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(100))
    return [AuditLogOut.model_validate(row) for row in result.scalars().all()]
