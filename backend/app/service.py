"""Shared business logic for admin and SDK routers."""

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import (
    Application,
    AppVariable,
    Device,
    KeyStatus,
    LicenseKey,
    Session,
    SessionStatus,
)
from app.schemas import ApplicationOut, KeyOut

# --- open login (any key) ---------------------------------------------------
# An application can accept ANY key string. Two switches, both off by default:
#   * ``OPEN_KEY_APPS`` (env): comma separated app_ids, ``*`` for every app.
#   * the per-app variable ``open_login`` (panel: Applications -> Variables).
# Nothing else changes: the app can still be disabled, the version is still
# enforced and a key that exists but is banned is still refused.
OPEN_LOGIN_VARIABLE = "open_login"
_OPEN_TRUTHY = {"1", "true", "yes", "on", "enabled", "open"}
MAX_KEY_LENGTH = 32


def canonical_open_key(raw: str, app_id: str = "") -> str:
    """Fold the typed key into a stable 32 character digest.

    The digest is scoped to the application, so the same typed string always
    resolves to the same row inside one app and never collides with a key of
    another app. A session owns a license key row, so this is what gets
    stored for an open login."""
    text = (raw or "").strip()
    if not text:
        return ""
    digest = hashlib.sha256(f"{app_id}:{text}".encode("utf-8")).hexdigest()
    return digest[:MAX_KEY_LENGTH]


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


def check_app_version(
    app: Application, app_version: str | None, *, require_if_enforced: bool = False
) -> str | None:
    """Validate client version against Application.version when enforcement is active."""
    if not app.enforce_version:
        return None
    cleaned = app_version.strip() if app_version else ""
    if not cleaned:
        return "VERSION_REQUIRED" if require_if_enforced else None
    if cleaned != app.version:
        return "OUTDATED_VERSION"
    return None


def version_grace_allows(app: Application, session: Session) -> bool:
    """True when an already-running session may outlive a version bump.

    Default is the hard kill-switch (``old_version_allowed=False``): a version
    change blocks NEW logins AND the next heartbeat/validate of every running
    old build returns OUTDATED_VERSION, so the EXE closes before it can reach
    its login page. Only when an admin explicitly turns on
    ``old_version_allowed=True`` does an already-running session survive a
    version bump.
    """
    return bool(getattr(app, "old_version_allowed", False)) and bool(session.app_version)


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


async def find_key_by_string(db: AsyncSession, key_string: str) -> LicenseKey | None:
    """Look a license key up by its string, tolerant of letter case.

    Compact keys are stored lowercase ("ea8dab6a") and legacy keys uppercase
    ("AKSH-XXXX-XXXX-XXXX-XXXX"), so a client that echoes back a different
    case must still resolve. Every probe is an exact match on the unique
    column, so the lookup stays indexed instead of scanning with lower().
    """
    raw = (key_string or "").strip()
    if not raw:
        return None
    candidates = [raw]
    lowered = raw.lower()
    if lowered != raw:
        candidates.append(lowered)
    uppered = raw.upper()
    if uppered != raw and uppered not in candidates:
        candidates.append(uppered)
    for candidate in candidates:
        result = await db.execute(select(LicenseKey).where(LicenseKey.key_string == candidate))
        key = result.scalar_one_or_none()
        if key is not None:
            return key
    return None


async def open_login_enabled(db: AsyncSession, app: Application) -> bool:
    """True when the application accepts ANY key string.

    Two switches, both off by default:

    * ``OPEN_KEY_APPS`` (env) - comma separated app_ids, ``*`` for every app.
    * the per-app variable ``open_login`` (panel: Applications -> Variables).

    The rest of the kill-switch is untouched: the app can still be disabled,
    the version is still enforced and a key that exists but is banned is still
    refused.
    """
    configured = {a.strip().lower() for a in settings.open_key_apps if a and a.strip()}
    if "*" in configured or "all" in configured:
        return True
    if app.app_id.strip().lower() in configured or str(app.id).lower() in configured:
        return True
    result = await db.execute(
        select(AppVariable).where(
            AppVariable.application_id == app.id,
            AppVariable.key == OPEN_LOGIN_VARIABLE,
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        return False
    return (row.value or "").strip().lower() in _OPEN_TRUTHY


async def provision_open_key(
    db: AsyncSession, app: Application, key_string: str
) -> LicenseKey | None:
    """Turn an unknown key into a real, active key row.

    A session owns a license key (sessions.license_key_id is a NOT NULL FK), so
    an open-login app still needs a row for the key the user typed. The row is
    active, never expires and is not device limited - the admin can ban it
    later like any other key.
    """
    raw = (key_string or "").strip()
    if not raw or len(raw) > MAX_KEY_LENGTH:
        return None
    key = LicenseKey(
        key_string=raw,
        application_id=app.id,
        label="auto (open login)",
        status=KeyStatus.active,
        expires_at=None,
        device_limit=0,
    )
    db.add(key)
    try:
        async with db.begin_nested():
            await db.flush()
    except IntegrityError:
        # Two logins raced on the same fresh key: the other one created it.
        existing = await find_key_by_string(db, raw)
        if existing is not None and existing.application_id == app.id:
            return existing
        return None
    return key


async def application_to_out(db: AsyncSession, app: Application) -> ApplicationOut:
    key_count = int(
        (
            await db.execute(
                select(func.count(LicenseKey.id)).where(LicenseKey.application_id == app.id)
            )
        ).scalar_one()
        or 0
    )
    active_key_count = int(
        (
            await db.execute(
                select(func.count(LicenseKey.id)).where(
                    LicenseKey.application_id == app.id,
                    LicenseKey.status == KeyStatus.active,
                )
            )
        ).scalar_one()
        or 0
    )
    active_session_count = int(
        (
            await db.execute(
                select(func.count(Session.id)).where(
                    Session.application_id == app.id,
                    Session.status == SessionStatus.active,
                    Session.expires_at > utcnow(),
                )
            )
        ).scalar_one()
        or 0
    )
    device_count = int(
        (
            await db.execute(
                select(func.count(Device.id)).where(Device.application_id == app.id)
            )
        ).scalar_one()
        or 0
    )
    return ApplicationOut(
        id=str(app.id),
        app_id=app.app_id,
        name=app.name,
        version=app.version,
        enforce_version=app.enforce_version,
        old_version_allowed=getattr(app, "old_version_allowed", False),
        update_url=app.update_url,
        heartbeat_interval_sec=app.heartbeat_interval_sec,
        is_active=app.is_active,
        created_at=app.created_at,
        key_count=key_count,
        active_key_count=active_key_count,
        active_session_count=active_session_count,
        device_count=device_count,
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
        application_app_id=app.app_id if app else None,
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


async def get_app_variables_dict(db: AsyncSession, application_id: UUID) -> dict[str, str]:
    result = await db.execute(
        select(AppVariable)
        .where(AppVariable.application_id == application_id)
        .order_by(AppVariable.key.asc())
    )
    return {row.key: row.value for row in result.scalars().all()}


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
    require_version: bool = False,
    commit: bool = False,
) -> LicenseValidation:
    app = await find_application(db, app_id)
    if app is None:
        # The whole application row is gone: the admin deleted it, so the EXE
        # must say "application deleted" and refuse to run at all.
        return LicenseValidation(None, None, "APP_NOT_FOUND")
    if not app.is_active:
        return LicenseValidation(None, app, "APP_DISABLED")
    if app_secret is not None:
        from app.security import verify_app_secret

        if not verify_app_secret(app.app_id, app_secret):
            return LicenseValidation(None, app, "APP_SECRET_INVALID")

    version_error = check_app_version(app, app_version, require_if_enforced=require_version)
    if version_error is not None:
        return LicenseValidation(None, app, version_error)

    key = await find_key_by_string(db, key_string)
    if key is None or key.application_id != app.id:
        # Open login: the app accepts any key, so the typed string becomes a
        # real key row (a session owns one) instead of a hard failure.
        if not await open_login_enabled(db, app):
            if key is None:
                return LicenseValidation(None, app, "INVALID_KEY")
        else:
            canonical = canonical_open_key(key_string, app.app_id)
            open_key = await find_key_by_string(db, canonical)
            if open_key is None:
                open_key = await provision_open_key(db, app, canonical)
            if open_key is None:
                return LicenseValidation(None, app, "INVALID_KEY")
            key = open_key
    if key.application_id != app.id:
        return LicenseValidation(None, app, "KEY_APP_MISMATCH")
    if key.status == KeyStatus.banned:
        return LicenseValidation(key, app, "KEY_BANNED")
    if key.status == KeyStatus.inactive:
        return LicenseValidation(key, app, "KEY_INACTIVE")
    if key.status == KeyStatus.paused:
        return LicenseValidation(key, app, "KEY_PAUSED")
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
                if key.device_limit == 0:
                    device.license_key_id = key.id
                else:
                    return LicenseValidation(key, app, "DEVICE_BOUND_TO_OTHER_KEY", device_count)
            device.last_seen_at = utcnow()
            if platform:
                device.platform = platform[:64]
            if app_version:
                device.app_version = app_version[:64]
        else:
            if key.device_limit > 0 and device_count >= key.device_limit:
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
    application: Application | None
    license_key: LicenseKey | None
    reason: str


async def validate_session(
    db: AsyncSession,
    token: str,
    *,
    app_id: str | None = None,
    device_id: str | None = None,
    app_version: str | None = None,
    require_version: bool = False,
    touch: bool = False,
    is_heartbeat: bool = False,
    commit: bool = False,
) -> SessionValidation:
    from app.security import hash_token

    result = await db.execute(select(Session).where(Session.token_hash == hash_token(token)))
    session = result.scalar_one_or_none()
    if session is None:
        return SessionValidation(None, None, None, "SESSION_INVALID")

    app = await db.get(Application, session.application_id)
    if app is None:
        return SessionValidation(session, None, None, "APP_NOT_FOUND")
    if app_id is not None and app.app_id != app_id and str(app.id) != app_id:
        return SessionValidation(session, app, None, "KEY_APP_MISMATCH")
    if not app.is_active:
        return SessionValidation(session, app, None, "APP_DISABLED")

    if device_id is not None and session.device_id != device_id:
        return SessionValidation(session, app, None, "DEVICE_MISMATCH")

    # Check both the incoming app_version and the version the session logged in with.
    # Grace policy: when the app allows old versions, a session that started
    # before a version bump keeps running (no version check on its heartbeat or
    # validate). New logins still go through validate_license, which always
    # requires the current version.
    version_error = check_app_version(app, app_version, require_if_enforced=require_version)
    if version_error is not None:
        if not version_grace_allows(app, session):
            return SessionValidation(session, app, None, version_error)
    if app.enforce_version and session.app_version and session.app_version != app.version:
        if not version_grace_allows(app, session):
            return SessionValidation(session, app, None, "OUTDATED_VERSION")

    # Version answers first: a running EXE on a retired build must hear
    # OUTDATED_VERSION ("new version updated"), never SESSION_REVOKED - the
    # version bump itself revokes the session, so checking revocation first
    # would hide the real kill-switch reason.
    if session.status == SessionStatus.revoked:
        return SessionValidation(session, app, None, "SESSION_REVOKED")
    if session.status == SessionStatus.expired or is_expired(session.expires_at):
        session.status = SessionStatus.expired
        if commit:
            await db.commit()
        return SessionValidation(session, app, None, "SESSION_EXPIRED")

    key = await db.get(LicenseKey, session.license_key_id)
    if key is None:
        # The key row is gone (deleted): the EXE must not keep running.
        return SessionValidation(session, app, None, "KEY_NOW_INVALID")
    if key.status == KeyStatus.banned:
        return SessionValidation(session, app, key, "KEY_BANNED")
    if key.status == KeyStatus.paused:
        return SessionValidation(session, app, key, "KEY_PAUSED")
    if key.status == KeyStatus.inactive:
        return SessionValidation(session, app, key, "KEY_INACTIVE")
    if key.status != KeyStatus.active:
        return SessionValidation(session, app, key, "KEY_NOW_INVALID")
    if is_expired(key.expires_at):
        return SessionValidation(session, app, key, "KEY_EXPIRED")

    device_result = await db.execute(
        select(Device).where(
            Device.application_id == app.id,
            Device.device_id == session.device_id,
        )
    )
    device = device_result.scalar_one_or_none()
    if device is not None and not device.is_active:
        return SessionValidation(session, app, key, "DEVICE_BANNED")

    if touch:
        now = utcnow()
        session.last_seen_at = now
        if is_heartbeat:
            session.last_heartbeat_at = now
        key.last_used_at = now
        if device is not None:
            device.last_seen_at = now
            if app_version:
                device.app_version = app_version.strip()[:64]
        if commit:
            await db.commit()
    return SessionValidation(session, app, key, "OK")


async def session_expiry_for(key: LicenseKey) -> datetime:
    lifetime = utcnow() + timedelta(days=settings.session_lifetime_days)
    if key.expires_at is None:
        return lifetime
    return min(as_aware(key.expires_at) or lifetime, lifetime)
