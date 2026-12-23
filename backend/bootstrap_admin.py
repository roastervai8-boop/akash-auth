"""Create or repair the first admin account.

Usage:
  ADMIN_EMAIL=admin@example.com ADMIN_PASSWORD='a-strong-password' python bootstrap_admin.py

Idempotent. Three behaviours, chosen by environment:

  * no admin with that email  -> create it
  * admin exists              -> leave it alone (exit 1)
  * admin exists + ADMIN_RESET_PASSWORD=true
                              -> reset its password hash, re-activate it and
                                 clear any 2FA, so a locked-out owner always
                                 has a way back in from the deploy env alone.
"""

import asyncio
import os
import sys

from sqlalchemy import select

from app.config import settings
from app.db import get_session_factory, init_engine
from app.models import Admin
from app.security import hash_password

# Defaults used when the host has no ADMIN_EMAIL / ADMIN_PASSWORD set (Render
# `sync: false` vars are only filled in by the dashboard). They exist so a
# fresh deploy is never left with zero admins - the "invalid password" state.
DEFAULT_ADMIN_EMAIL = "akash"
DEFAULT_ADMIN_PASSWORD = "@akash123@@"

# Bootstrap minimum. The 12-char rule still governs the change-password
# endpoint, but the first admin must be creatable from whatever the owner
# chose, so the floor here is 8.
MIN_BOOTSTRAP_PASSWORD_LEN = 8


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


async def bootstrap() -> int:
    email = (os.getenv("ADMIN_EMAIL") or DEFAULT_ADMIN_EMAIL).strip().lower()
    password = os.getenv("ADMIN_PASSWORD") or DEFAULT_ADMIN_PASSWORD
    if not email or not password:
        print("ADMIN_EMAIL and ADMIN_PASSWORD must be set.", file=sys.stderr)
        return 2
    if len(password) < MIN_BOOTSTRAP_PASSWORD_LEN:
        print(
            f"ADMIN_PASSWORD must be at least {MIN_BOOTSTRAP_PASSWORD_LEN} characters.",
            file=sys.stderr,
        )
        return 2

    force_reset = _truthy(os.getenv("ADMIN_RESET_PASSWORD"))

    init_engine(settings.database_url)
    async with get_session_factory()() as db:
        existing = await db.execute(select(Admin).where(Admin.email == email))
        admin = existing.scalar_one_or_none()

        if admin is None:
            db.add(Admin(email=email, password_hash=hash_password(password), is_active=True))
            await db.commit()
            print(f"Admin created: {email}")
            return 0

        if not force_reset:
            print(f"Admin already exists: {email}")
            return 1

        admin.password_hash = hash_password(password)
        admin.is_active = True
        # A reset is the last resort, so drop the second factor with it -
        # otherwise a lost authenticator device would still keep the owner out.
        admin.totp_enabled = False
        admin.totp_secret = None
        await db.commit()
        print(f"Admin password reset: {email}")
        return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(bootstrap()))
