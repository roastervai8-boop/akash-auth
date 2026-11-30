"""Shared business logic for admin and SDK routers."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Application, Device, KeyStatus, LicenseKey, Session, SessionStatus
from app.schemas import ApplicationOut, KeyOut


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def is_expired(expires_at: datetime | None) -> bool:
    aware = as_aware(expires_at)
    return aware is not None and aware <= utcnow()


def duration_to_expiry(duration: str) -> datetime | None:
    days = {
        "1d": 1,
        "7d": 7,
        "30d": 30,
        "90d": 90,
        "365d": 365,
    }
    if duration == "lifetime":
        return None
    return utcnow() + timedelta(days=days[duration])


async def find_application(db: AsyncSession, identifier: str) -> Application | None:
    result = await db.execute(select(Application).where(Application.app_id == identifier))
    app = result.scalar_one_or_none()
    if app is not None:
        return app
    try:
        uuid_value = UUID(identifier)
    except ValueError:
        return None
    return await db.get(Application, uuid_value)


async def find_key(db: AsyncSession, identifier: str) -> LicenseKey | None:
    try:
        uuid_value = UUID(identifier)
    except ValueError:
        uuid_value = None
    if uuid_value is not None:
        key = await db.get(LicenseKey, uuid_value)
        if key is not None:
            return key
    result = await db.execute(select(LicenseKey).where(LicenseKey.key_string == identifier))
    return result.scalar_one_or_none()


async def application_to_out(db: AsyncSession, app: Application) -> ApplicationOut:
    count_result = await db.execute(
        select(func.count(LicenseKey.id)).where(LicenseKey.application_id == app.id)
    )
    count = int(count_result.scalar_one() or 0)
    return ApplicationOut(
        id=str(app.id),
        app_id=app.app_id,
        name=app.name,
        is_active=app.is_active,
        created_at=app.created_at,
        key_count=count,
    )


async def key_to_out(db: AsyncSession, key: LicenseKey) -> KeyOut:
    app = await db.get(Application, key.application_id)
    count_result = await db.execute(
        select(func.count(Device.id)).where(Device.license_key_id == key.id)
    )
    return KeyOut(
        id=str(key.id),
        key_string=key.key_string,
        application_id=str(key.application_id),
        application_name=app.name if app else None,
        label=key.label,
        status=key.status,
        expires_at=as_aware(key.expires_at),
        device_limit=key.device_limit,
        created_at=key.created_at,
        activated_at=as_aware(key.activated_at),
        last_used_at=as_aware(key.last_used_at),
        device_count=int(count_result.scalar_one() or 0),
    )


@dataclass
class LicenseValidation:
    key: LicenseKey | None
    application: Application | None
    reason: str
    device_count: int = 0

    @property
    def valid(self) -> bool:
        return self.reason == "OK" and self.key is not None


async def validate_license(
    db: AsyncSession,
    app_id: str,
    key_string: str,
    app_secret: str | None = None,
    device_id: str | None = None,
    platform: str | None = None,
    app_version: str | None = None,
    bind_device: bool = False,
    commit: bool = False,
) -> LicenseValidation:
    app = await find_application(db, app_id)
    if app is None:
        return LicenseValidation(None, None, "INVALID_APP")
    if not app.is_active:
        return LicenseValidation(None, app, "APP_DISABLED")
    if app_secret is not None:
        from app.security import verify_app_secret

        if not verify_app_secret(app.app_id, app_secret):
            return LicenseValidation(None, app, "APP_SECRET_INVALID")

    result = await db.execute(select(LicenseKey).where(LicenseKey.key_string == key_string))
    key = result.scalar_one_or_none()
    if key is None:
        return LicenseValidation(None, app, "INVALID_KEY")
    if key.application_id != app.id:
        return LicenseValidation(None, app, "KEY_APP_MISMATCH")
    if key.status == KeyStatus.banned:
        return LicenseValidation(key, app, "KEY_BANNED")
    if key.status == KeyStatus.inactive:
        return LicenseValidation(key, app, "KEY_INACTIVE")
    if is_expired(key.expires_at):
        return LicenseValidation(key, app, "KEY_EXPIRED")

    count_result = await db.execute(
        select(func.count(Device.id)).where(Device.license_key_id == key.id)
    )
    device_count = int(count_result.scalar_one() or 0)

    if device_id:
        device_result = await db.execute(
            select(Device).where(
                Device.application_id == app.id, Device.device_id == device_id
            )
        )
        device = device_result.scalar_one_or_none()
        if device is not None:
            if not device.is_active:
                return LicenseValidation(key, app, "DEVICE_BANNED", device_count)
            if device.license_key_id != key.id:
                return LicenseValidation(key, app, "DEVICE_BOUND_TO_OTHER_KEY", device_count)
            device.last_seen_at = utcnow()
            if platform:
                device.platform = platform[:64]
            if app_version:
                device.app_version = app_version[:64]
        else:
            if device_count >= key.device_limit:
                return LicenseValidation(key, app, "DEVICE_LIMIT_REACHED", device_count)
            if bind_device:
                db.add(
                    Device(
                        application_id=app.id,
                        license_key_id=key.id,
                        device_id=device_id[:255],
                        platform=platform[:64] if platform else None,
                        app_version=app_version[:64] if app_version else None,
                        last_seen_at=utcnow(),
                    )
                )
                device_count += 1

    now = utcnow()
    key.last_used_at = now
    if key.activated_at is None:
        key.activated_at = now
    if commit:
        await db.commit()
    else:
        await db.flush()
    return LicenseValidation(key, app, "OK", device_count)


@dataclass
class SessionValidation:
    session: Session | None
    reason: str


async def validate_session(
    db: AsyncSession, token: str, touch: bool = False, commit: bool = False
) -> SessionValidation:
    from app.security import hash_token

    result = await db.execute(select(Session).where(Session.token_hash == hash_token(token)))
    session = result.scalar_one_or_none()
    if session is None:
        return SessionValidation(None, "SESSION_INVALID")
    if session.status == SessionStatus.revoked:
        return SessionValidation(session, "SESSION_REVOKED")
    if session.status == SessionStatus.expired or is_expired(session.expires_at):
        session.status = SessionStatus.expired
        if commit:
            await db.commit()
        return SessionValidation(session, "SESSION_EXPIRED")
    key = await db.get(LicenseKey, session.license_key_id)
    if key is None or key.status != KeyStatus.active or is_expired(key.expires_at):
        return SessionValidation(session, "KEY_NOW_INVALID")
    if touch:
        session.last_seen_at = utcnow()
        if commit:
            await db.commit()
    return SessionValidation(session, "OK")


async def session_expiry_for(key: LicenseKey) -> datetime:
    lifetime = utcnow() + timedelta(days=settings.session_lifetime_days)
    if key.expires_at is None:
        return lifetime
    return min(as_aware(key.expires_at) or lifetime, lifetime)
