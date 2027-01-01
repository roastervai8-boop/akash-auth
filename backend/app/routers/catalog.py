"""Public catalog - the applications the login page lists.

Read-only and unauthenticated on purpose: the login page shows what this
platform protects before anyone signs in. Only the public identity of an
application is exposed (app id, display name, current version) - never a
secret, a key count, an owner or an audit row.
"""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import Application
from app.schemas import PublicApplicationOut

router = APIRouter(prefix="/public", tags=["public"])


@router.get("/applications", response_model=list[PublicApplicationOut])
async def list_public_applications(
    db: AsyncSession = Depends(get_db),
) -> list[PublicApplicationOut]:
    """Every active application, exactly as the login page shows them."""
    result = await db.execute(
        select(Application)
        .where(Application.is_active.is_(True))
        .order_by(Application.name)
    )
    return [
        PublicApplicationOut(
            app_id=app.app_id,
            name=app.name,
            version=app.version,
        )
        for app in result.scalars().all()
    ]
