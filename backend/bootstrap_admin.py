"""Create or repair the admin account(s).

Usage:
  python bootstrap_admin.py
  ADMIN_EMAIL=x@y.z ADMIN_PASSWORD='...' python bootstrap_admin.py

Runs on every boot from start.sh. Idempotent, and it is also the recovery
path when the panel says "Invalid email or password":

  * The baked account (BAKED_ADMIN_EMAIL / BAKED_ADMIN_PASSWORD) is ALWAYS
    ensured to exist and ALWAYS ensured to verify, so the documented
    credentials can never be locked out by a lost hash, a disabled flag or a
    stale 2FA seed.
  * If ADMIN_EMAIL / ADMIN_PASSWORD are set on the host, that account is
    ensured the same way. When it is a different email, both exist.
  * ADMIN_RESET_PASSWORD is therefore no longer required for the baked
    account; it is only needed to *stop* the repair (set it to "false") once
    the owner is settled on a different admin.
"""

import asyncio
import os
import sys

from sqlalchemy import select

from app.config import settings
from app.db import get_session_factory, init_engine
from app.models import Admin
from app.security import hash_password, verify_password

# The documented panel login. Baked on purpose: a free-tier deploy has no
# dashboard access guarantee, and "no admin in the database" was the cause of
# the invalid-password lockout. Change the password from the panel after the
# first login if you want a different one, then set ADMIN_REPAIR_BAKED=false.
BAKED_ADMIN_EMAIL = "akash"
BAKED_ADMIN_PASSWORD = "@akash123@@"

MIN_BOOTSTRAP_PASSWORD_LEN = 8


def _truthy(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


async def _ensure(db, email: str, password: str, repair: bool) -> str:
    """Create the account, or repair it while `repair` is on."""
    email = email.strip().lower()
    existing = await db.execute(select(Admin).where(Admin.email == email))
    admin = existing.scalar_one_or_none()

    if admin is None:
        db.add(Admin(email=email, password_hash=hash_password(password), is_active=True))
        await db.commit()
        return f"created {email}"

    if not repair:
        return f"exists {email}"

    if verify_password(password, admin.password_hash) and admin.is_active and not admin.totp_enabled:
        return f"ok {email}"

    admin.password_hash = hash_password(password)
    admin.is_active = True
    # A repair is a lockout recovery: drop the second factor with it, or a
    # lost authenticator would still keep the owner out.
    admin.totp_enabled = False
    admin.totp_secret = None
    await db.commit()
    return f"repaired {email}"


async def bootstrap() -> int:
    env_email = (os.getenv("ADMIN_EMAIL") or "").strip().lower()
    env_password = os.getenv("ADMIN_PASSWORD") or ""

    if env_password and len(env_password) < MIN_BOOTSTRAP_PASSWORD_LEN:
        print(
            f"ADMIN_PASSWORD must be at least {MIN_BOOTSTRAP_PASSWORD_LEN} characters.",
            file=sys.stderr,
        )
        return 2

    repair_baked = _truthy(os.getenv("ADMIN_REPAIR_BAKED"), True)
    repair_env = _truthy(os.getenv("ADMIN_RESET_PASSWORD"), True)

    init_engine(settings.database_url)
    async with get_session_factory()() as db:
        results = [await _ensure(db, BAKED_ADMIN_EMAIL, BAKED_ADMIN_PASSWORD, repair_baked)]
        if env_email and env_password and env_email != BAKED_ADMIN_EMAIL:
            results.append(await _ensure(db, env_email, env_password, repair_env))

    for line in results:
        print(f"admin: {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(bootstrap()))
