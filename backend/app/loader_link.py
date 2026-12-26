"""Global loader link — the one EXE every application starts through.

The owner drops ONE download link (``.../api/sdk/updates/{id}/download``) and
every generated integration (C++ / C# / Python / Android / Flutter / Web)
starts the real program through a small launcher instead of running the main
window directly. The launcher shows a loader, downloads the file behind the
link (or updates it when the link's file changed) and then runs it.

Storage is a single ``KeyValue`` row (``loader.download_link``), so the link is
global: the admin sets it once in Workspace -> Updates and every application —
existing and future — sees it. The SDK responses also carry the link (and the
loader settings) so a generated client never has to hard-code it.
"""

from __future__ import annotations

import re
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Admin, AppRelease, KeyValue
from app.service import as_aware, utcnow

LOADER_LINK_KEY = "loader.download_link"

# ``/api/sdk/updates/{uuid}/download`` — the link the panel's upload returns.
_RELEASE_LINK = re.compile(r"/api/sdk/updates/([0-9a-fA-F-]{36})/download/?$")

DEFAULT_LOADER_EXE_NAME = "AkashLoader.exe"


async def _get_row(db: AsyncSession, key: str) -> KeyValue | None:
    result = await db.execute(select(KeyValue).where(KeyValue.key == key))
    return result.scalar_one_or_none()


async def read_loader_link_row(db: AsyncSession) -> str | None:
    row = await _get_row(db, LOADER_LINK_KEY)
    if row is None:
        return None
    value = (row.value or "").strip()
    return value or None


def release_id_from_link(link: str | None) -> str | None:
    """The release UUID inside a one-link update URL, or None."""
    if not link:
        return None
    match = _RELEASE_LINK.search(link.strip())
    return match.group(1).lower() if match else None


def normalize_loader_link(link: str | None) -> str | None:
    """Clean an admin-supplied link.

    The launcher reads ``[link]/meta`` and downloads ``[link]``, so only the
    release download shape is accepted; anything else is refused with 422.
    """
    cleaned = (link or "").strip()
    if not cleaned:
        return None
    if len(cleaned) > 500:
        raise HTTPException(status_code=422, detail="Link is too long (max 500)")
    if not cleaned.lower().startswith(("http://", "https://")):
        raise HTTPException(status_code=422, detail="Link must start with http:// or https://")
    if release_id_from_link(cleaned) is None:
        raise HTTPException(
            status_code=422,
            detail="Link must be an update download link: .../api/sdk/updates/{id}/download",
        )
    return cleaned


def _release_id_uuid(link: str) -> UUID | None:
    raw = release_id_from_link(link)
    if not raw:
        return None
    try:
        return UUID(raw)
    except ValueError:
        return None


async def get_loader_release(db: AsyncSession) -> AppRelease | None:
    """The published release behind the global link, or None."""
    link = await read_loader_link_row(db)
    if not link:
        return None
    rid = _release_id_uuid(link)
    if rid is None:
        return None
    release = await db.get(AppRelease, rid)
    if release is None or not release.is_published:
        return None
    return release


async def loader_link_payload(db: AsyncSession) -> dict:
    """Everything a client needs to start through the loader."""
    link = await read_loader_link_row(db)
    rid = _release_id_uuid(link) if link else None
    release = await get_loader_release(db)
    return {
        "link": link,
        "release_id": (str(rid) if rid is not None else None),
        "file_name": (release.file_name if release is not None else DEFAULT_LOADER_EXE_NAME),
    }


async def set_loader_link_row(
    db: AsyncSession, link: str | None, admin: Admin | None = None
) -> str | None:
    """Persist the global link (called by the admin endpoint and by uploads)."""
    cleaned = normalize_loader_link(link)
    row = await _get_row(db, LOADER_LINK_KEY)
    if row is None:
        db.add(KeyValue(key=LOADER_LINK_KEY, value=cleaned or ""))
    else:
        row.value = cleaned or ""
    await db.flush()
    return cleaned


async def remember_link_for_release(db: AsyncSession, link: str) -> bool:
    """An admin just uploaded a file and got its link — that link becomes the loader.

    Called from the upload endpoint so the manual copy-paste flow stays simple:
    upload EXE -> the global loader link is already saved. Only a link whose
    release is still published is remembered.
    """
    if normalize_loader_link(link) is None:
        return False
    rid = _release_id_uuid(link)
    if rid is None:
        return False
    release = await db.get(AppRelease, rid)
    if release is None or not release.is_published:
        return False
    row = await _get_row(db, LOADER_LINK_KEY)
    if row is None:
        db.add(KeyValue(key=LOADER_LINK_KEY, value=link.strip()))
    else:
        row.value = link.strip()
    await db.flush()
    return True


def release_summary(release: AppRelease) -> dict:
    return {
        "release_id": str(release.id),
        "file_name": release.file_name,
        "version": release.version,
        "sha256": release.sha256,
        "size_bytes": release.size_bytes,
        "download_url": f"{settings.public_api_url.rstrip('/')}/api/sdk/updates/{release.id}/download",
        "is_published": bool(release.is_published),
        "updated_at": (as_aware(release.updated_at) or release.updated_at or utcnow()).isoformat(),
    }


def loader_api_url() -> str:
    return f"{settings.public_api_url.rstrip('/')}/api/sdk/updates"
