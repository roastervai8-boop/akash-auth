"""Open panel login - any username, any password.

The panel login form (Username + Password, POST /api/auth/login) is a
completely separate system from the licence-key login the SDK clients use
(POST /api/sdk/auth/login). This module adds the owner-controlled switch that
turns the panel form into a "sign in with anything" form:

* ``OPEN_ADMIN_LOGIN=true`` in the environment, or
* the runtime row ``admin.open_login`` in the ``key_values`` table - the switch
  the panel flips from Security -> Open login.

While the switch is on, ANY username with ANY password opens the panel. The
username still has to become a real ``admins`` row, because every admin API
call resolves the JWT subject back to a live admin - so an unknown username is
auto-provisioned on the fly with an unusable random password hash.

Everything that is not about the credential still applies:

* the signed single-use login challenge (the panel always sends one),
* the honeytoken trap (``AKASH_TRAP_`` passwords are still burned),
* the IP allowlist,
* the per-path rate limit.

The switch is OFF by default, so a normal deployment keeps the real
password + TOTP gate.
"""

from __future__ import annotations

import secrets
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Admin, KeyValue
from app.security import hash_password

OPEN_ADMIN_LOGIN_KEY = "admin.open_login"

_TRUTHY = frozenset({"1", "true", "yes", "on", "enabled"})


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in _TRUTHY


async def _get_row(db: AsyncSession, key: str) -> KeyValue | None:
    result = await db.execute(select(KeyValue).where(KeyValue.key == key))
    return result.scalar_one_or_none()


async def read_open_login_row(db: AsyncSession) -> bool | None:
    """The runtime switch, or None when the owner never touched it."""
    row = await _get_row(db, OPEN_ADMIN_LOGIN_KEY)
    if row is None:
        return None
    return _truthy(row.value)


async def open_admin_login_enabled(db: AsyncSession) -> bool:
    """True when the panel must accept any username + any password.

    The runtime row wins over the environment variable, so the panel switch can
    turn the feature OFF on a deployment that starts it ON in the env.
    """
    runtime = await read_open_login_row(db)
    if runtime is not None:
        return runtime
    return bool(settings.open_admin_login)


async def set_open_login_row(db: AsyncSession, enabled: bool) -> bool:
    """Persist the runtime switch and return the effective state."""
    row = await _get_row(db, OPEN_ADMIN_LOGIN_KEY)
    value = "1" if enabled else "0"
    if row is None:
        db.add(KeyValue(key=OPEN_ADMIN_LOGIN_KEY, value=value))
    else:
        row.value = value
    await db.flush()
    return enabled


async def find_or_create_open_admin(db: AsyncSession, username: str) -> Admin:
    """Return the admin row for ``username``, creating it when it is new.

    The panel resolves every request back to a live ``admins`` row, so an
    unknown username has to exist as a real row. The generated password hash
    is random and never shown, so the account cannot be signed into through
    the normal password path.
    """
    email = (username or "").strip().lower()
    result = await db.execute(select(Admin).where(Admin.email == email))
    admin = result.scalar_one_or_none()
    if admin is not None:
        if not admin.is_active:
            admin.is_active = True
            await db.flush()
        return admin

    candidate = Admin(
        email=email,
        password_hash=hash_password(secrets.token_urlsafe(48)),
        is_active=True,
        totp_enabled=False,
        created_at=datetime.now(timezone.utc),
    )
    try:
        async with db.begin_nested():
            db.add(candidate)
            await db.flush()
    except IntegrityError:
        # Two logins with the same brand-new username raced; the first one
        # that inserted the row owns it.
        result = await db.execute(select(Admin).where(Admin.email == email))
        admin = result.scalar_one_or_none()
        if admin is None:
            raise
        return admin
    return candidate
