"""Create the first admin account.

Usage:
  ADMIN_EMAIL=admin@example.com ADMIN_PASSWORD='a-strong-password' python bootstrap_admin.py
"""

import asyncio
import os
import sys

from sqlalchemy import select

from app.config import settings
from app.db import get_session_factory, init_engine
from app.models import Admin
from app.security import hash_password


async def bootstrap() -> int:
    email = os.getenv("ADMIN_EMAIL", "").strip().lower()
    password = os.getenv("ADMIN_PASSWORD", "")
    if not email or not password:
        print("ADMIN_EMAIL and ADMIN_PASSWORD must be set.", file=sys.stderr)
        return 2
    if len(password) < 12:
        print("ADMIN_PASSWORD must be at least 12 characters.", file=sys.stderr)
        return 2

    init_engine(settings.database_url)
    async with get_session_factory()() as db:
        existing = await db.execute(select(Admin).where(Admin.email == email))
        if existing.scalar_one_or_none() is not None:
            print("Admin already exists.")
            return 1
        db.add(Admin(email=email, password_hash=hash_password(password), is_active=True))
        await db.commit()
        print(f"Admin created: {email}")
        return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(bootstrap()))
