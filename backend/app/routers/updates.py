"""Online auto-update files: one uploaded EXE/DLL per release, served by the SDK.

Admin side (`/api/admin/...`, multipart upload): list, upload, publish /
unpublish, pin (kill-switch), delete. The raw bytes of the newest published
release per ``file_name`` form the manifest a loader reads after a successful
license login, and ``GET /api/sdk/updates/{release_id}/download`` streams them.

The download URL carries a random UUID, so it cannot be guessed; it is only
handed out in the manifest of a verified session.
"""

import hashlib
import json
import re
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import Response
from sqlalchemy import LargeBinary, bindparam, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import log_audit
from app.config import settings
from app.db import get_db
from app.deps import require_admin
from app.loader_link import (
    loader_api_url,
    loader_link_payload,
    release_summary,
    remember_link_for_release,
    set_loader_link_row,
)
from app.models import (
    Admin,
    AppRelease,
    Application,
    ReleaseBlob,
    Session,
    SessionStatus,
)
from app.schemas import (
    LoaderInfoOut,
    LoaderLinkOut,
    LoaderLinkUpdate,
    MessageResponse,
    ReleaseOut,
    UpdateCheckRequest,
    UpdateCheckResponse,
    UpdateFileStatus,
    UpdateManifestResponse,
)
from app.security import derive_signing_public_key_hex
from app.service import as_aware, find_application, utcnow

# 200 MB is the hard ceiling for one uploaded file. Render's free instance
# has 512 MB of RAM and the bytes are buffered once for SHA-256 + storage.
MAX_RELEASE_BYTES = 200 * 1024 * 1024
_READ_CHUNK = 1024 * 1024

# One statement may only take a few seconds (see ``command_timeout`` in
# app/db.py). A big file is therefore written to the database in pieces and
# read back in pieces, so that no single statement has to carry the whole
# file - 34 MB in one statement needs longer than the budget and the upload
# dies with HTTP 500.
_BLOB_CHUNK_BYTES = 4 * 1024 * 1024

# Executables and libraries a loader may ship. Anything else is refused.
_ALLOWED_EXT = (
    ".exe",
    ".dll",
    ".bin",
    ".dat",
    ".zip",
    ".pak",
    ".resources",
    ".pyd",
    ".so",
)
_CONTENT_TYPES = {
    ".exe": "application/vnd.microsoft.portable-executable",
    ".dll": "application/vnd.microsoft.portable-executable",
    ".zip": "application/zip",
}

admin_router = APIRouter(prefix="/admin", tags=["admin"])
sdk_router = APIRouter(tags=["sdk"])


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _clean_file_name(name: str) -> str:
    """Reduce an arbitrary client name to a safe base name."""
    base = (name or "").replace("\\", "/").split("/")[-1].strip()
    base = re.sub(r"[\x00-\x1f]", "", base)
    return base[:200]


def _is_postgres(db: AsyncSession) -> bool:
    """True when the session talks to PostgreSQL (not to the SQLite setup)."""
    try:
        return db.get_bind().dialect.name == "postgresql"
    except Exception:  # noqa: BLE001 - no bind means "not postgres"
        return False


async def _store_blob(db: AsyncSession, release_id: UUID, data: bytes) -> None:
    """Put the file bytes of one release into the database.

    On PostgreSQL the bytes are written in pieces: the first piece creates the
    row, every next piece is appended to it (``bytea || bytea``). One single
    statement with the whole file needs longer than a statement is allowed to
    take, and every piece on its own stays small enough to be quick.
    """
    if not _is_postgres(db):
        db.add(ReleaseBlob(release_id=release_id, data=data))
        await db.flush()
        return

    table = ReleaseBlob.__table__
    for offset in range(0, len(data), _BLOB_CHUNK_BYTES):
        piece = data[offset:offset + _BLOB_CHUNK_BYTES]
        if offset == 0:
            db.add(ReleaseBlob(release_id=release_id, data=piece))
            await db.flush()
            continue
        await db.execute(
            update(table)
            .where(table.c.release_id == release_id)
            .values(data=table.c.data.concat(bindparam("piece", type_=LargeBinary))),
            {"piece": piece},
        )


async def _read_blob(db: AsyncSession, release_id: UUID) -> bytes | None:
    """Get the file bytes of one release back (``None`` when there are none).

    On PostgreSQL the bytes come in pieces (``substring(bytea, from, for)``),
    for the same reason they are written in pieces.
    """
    table = ReleaseBlob.__table__
    if not _is_postgres(db):
        return await db.scalar(
            select(table.c.data).where(table.c.release_id == release_id)
        )

    try:
        size = await db.scalar(
            select(func.length(table.c.data)).where(table.c.release_id == release_id)
        )
        if size is None:
            return None
        parts: list[bytes] = []
        offset = 0
        while offset < size:
            piece = await db.scalar(
                select(
                    func.substring(table.c.data, offset + 1, _BLOB_CHUNK_BYTES)
                ).where(table.c.release_id == release_id)
            )
            if not piece:
                break
            parts.append(piece)
            offset += len(piece)
        return b"".join(parts)
    except Exception:  # noqa: BLE001 - the whole row is the fallback
        await db.rollback()
        return await db.scalar(
            select(table.c.data).where(table.c.release_id == release_id)
        )


def release_to_out(release: AppRelease, app: Application | None = None) -> ReleaseOut:
    app_id = app.app_id if app is not None else release.application.app_id
    url = f"/api/sdk/updates/{release.id}/download"
    download_url = f"{settings.public_api_url.rstrip('/')}{url}"
    return ReleaseOut(
        id=str(release.id),
        application_id=str(release.application_id),
        app_id=app_id,
        file_name=release.file_name,
        version=release.version,
        size_bytes=release.size_bytes,
        sha256=release.sha256,
        notes=release.notes,
        content_type=release.content_type,
        is_published=release.is_published,
        is_active=release.is_active,
        download_count=release.download_count,
        download_url=download_url,
        created_at=as_aware(release.created_at) or release.created_at,
        updated_at=as_aware(release.updated_at) or release.updated_at,
    )


async def _release_or_404(db: AsyncSession, release_id: str) -> AppRelease:
    try:
        rid = UUID(release_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Release not found")
    release = await db.get(AppRelease, rid)
    if release is None:
        raise HTTPException(status_code=404, detail="Release not found")
    return release


async def published_files_for_app(
    db: AsyncSession, application_id: UUID
) -> list[AppRelease]:
    """Newest published release for every distinct file_name of one app."""
    result = await db.execute(
        select(AppRelease)
        .where(
            AppRelease.application_id == application_id,
            AppRelease.is_published.is_(True),
        )
        .order_by(AppRelease.updated_at.desc(), AppRelease.created_at.desc())
    )
    rows = result.scalars().all()
    # Timestamp precision on SQLite can tie two uploads made in the same
    # second; the newest row in that tie is the last one inserted.
    newest: dict[str, AppRelease] = {}
    for row in rows:
        key = row.file_name.lower()
        if key not in newest:
            newest[key] = row
    return list(newest.values())


# ---------------------------------------------------------------------------
# admin: upload / manage
# ---------------------------------------------------------------------------


@admin_router.get("/applications/{app_id}/releases", response_model=list[ReleaseOut])
async def list_releases(
    app_id: str,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> list[ReleaseOut]:
    app = await find_application(db, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    result = await db.execute(
        select(AppRelease)
        .where(AppRelease.application_id == app.id)
        .order_by(AppRelease.created_at.desc())
        .limit(200)
    )
    return [release_to_out(row, app) for row in result.scalars().all()]


@admin_router.post(
    "/applications/{app_id}/releases",
    response_model=ReleaseOut,
    status_code=status.HTTP_201_CREATED,
)
async def upload_release(
    app_id: str,
    request: Request,
    file: UploadFile = File(...),
    version: str = Form(""),
    notes: str = Form(""),
    bump_app_version: bool = Form(False),
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> ReleaseOut:
    """Upload one update file (EXE / DLL / ...) for an application.

    The file is hashed with SHA-256 server-side and stored in the database, so
    it survives Render restarts and is downloadable from any instance.
    ``bump_app_version`` moves the application's required version (the
    kill-switch) to the uploaded version at the same time.
    """
    app = await find_application(db, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")

    file_name = _clean_file_name(file.filename or "")
    if not file_name:
        raise HTTPException(status_code=400, detail="A file name is required")
    lowered = file_name.lower()
    if not lowered.endswith(_ALLOWED_EXT):
        raise HTTPException(
            status_code=400,
            detail="Unsupported file type. Allowed: " + ", ".join(_ALLOWED_EXT),
        )

    cleaned_version = version.strip()
    if not cleaned_version:
        cleaned_version = app.version
    if len(cleaned_version) > 64:
        raise HTTPException(status_code=422, detail="Version is too long")
    cleaned_notes = notes.strip()[:1000] or None

    digest = hashlib.sha256()
    chunks: list[bytes] = []
    size = 0
    while True:
        chunk = await file.read(_READ_CHUNK)
        if not chunk:
            break
        size += len(chunk)
        if size > MAX_RELEASE_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"File is too large (max {MAX_RELEASE_BYTES // (1024 * 1024)} MB)",
            )
        digest.update(chunk)
        chunks.append(chunk)
    await file.close()
    if size == 0:
        raise HTTPException(status_code=400, detail="File is empty")
    data = b"".join(chunks)

    ext = "." + lowered.rsplit(".", 1)[-1]
    release = AppRelease(
        application_id=app.id,
        file_name=file_name,
        content_type=_CONTENT_TYPES.get(ext, "application/octet-stream"),
        version=cleaned_version,
        size_bytes=size,
        sha256=digest.hexdigest(),
        notes=cleaned_notes,
        is_published=True,
        is_active=True,
        uploaded_by=admin.id,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    db.add(release)
    await db.flush()
    await _store_blob(db, release.id, data)

    changes: dict[str, object] = {
        "file_name": file_name,
        "version": cleaned_version,
        "size_bytes": size,
        "sha256": release.sha256,
    }
    if bump_app_version and cleaned_version != app.version:
        changes["app_version"] = {"from": app.version, "to": cleaned_version}
        app.version = cleaned_version
        # Same rule as update_application: a version bump in hard-kill mode
        # revokes every live session of the app.
        if app.enforce_version and not app.old_version_allowed:
            result = await db.execute(
                select(Session).where(
                    Session.application_id == app.id,
                    Session.status == SessionStatus.active,
                )
            )
            revoked = 0
            for session in result.scalars().all():
                session.status = SessionStatus.revoked
                revoked += 1
            if revoked:
                changes["revoked_sessions"] = revoked

    await log_audit(
        db,
        action="release.upload",
        target_type="application",
        target_id=app.app_id,
        details=changes,
        request=request,
        admin_id=admin.id,
    )
    await db.flush()
    # The link the panel is about to offer ("Copy link") is the global loader
    # link from now on, so every application — existing and future — starts
    # through this file without the admin pasting anything.
    link = f"{_download_base(request)}/api/sdk/updates/{release.id}/download"
    if await remember_link_for_release(db, link):
        changes["loader_link"] = link
    await db.commit()
    await db.refresh(release)
    if changes.get("loader_link"):
        await log_audit(
            db,
            action="loader.link",
            target_type="application",
            target_id=app.app_id,
            details={"link": changes["loader_link"], "source": "upload"},
            request=request,
            admin_id=admin.id,
        )
        await db.commit()
    return release_to_out(release, app)


@admin_router.patch("/releases/{release_id}", response_model=ReleaseOut)
async def update_release(
    release_id: str,
    request: Request,
    is_published: bool | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    version: str | None = Query(default=None),
    notes: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> ReleaseOut:
    release = await _release_or_404(db, release_id)
    app = await db.get(Application, release.application_id)
    changes: dict[str, object] = {}
    if is_published is not None and is_published != release.is_published:
        changes["is_published"] = {"from": release.is_published, "to": is_published}
        release.is_published = is_published
    if is_active is not None and is_active != release.is_active:
        changes["is_active"] = {"from": release.is_active, "to": is_active}
        release.is_active = is_active
    if version is not None:
        cleaned_version = version.strip()
        if not cleaned_version:
            raise HTTPException(status_code=422, detail="Version cannot be empty")
        if len(cleaned_version) > 64:
            raise HTTPException(status_code=422, detail="Version is too long")
        if cleaned_version != release.version:
            changes["version"] = {"from": release.version, "to": cleaned_version}
            release.version = cleaned_version
    if notes is not None:
        cleaned_notes = notes.strip()[:1000] or None
        if cleaned_notes != release.notes:
            changes["notes"] = {"from": release.notes, "to": cleaned_notes}
            release.notes = cleaned_notes
    release.updated_at = utcnow()
    if changes:
        await log_audit(
            db,
            action="release.update",
            target_type="release",
            target_id=str(release.id),
            details=changes,
            request=request,
            admin_id=admin.id,
        )
    await db.commit()
    await db.refresh(release)
    return release_to_out(release, app)


@admin_router.delete("/releases/{release_id}", response_model=MessageResponse)
async def delete_release(
    release_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> MessageResponse:
    release = await _release_or_404(db, release_id)
    await log_audit(
        db,
        action="release.delete",
        target_type="release",
        target_id=str(release.id),
        details={"file_name": release.file_name, "version": release.version},
        request=request,
        admin_id=admin.id,
    )
    await db.execute(delete(ReleaseBlob).where(ReleaseBlob.release_id == release.id))
    await db.delete(release)
    await db.commit()
    return MessageResponse(message="Release deleted")


# ---------------------------------------------------------------------------
# SDK: manifest / download / check-in (public, token-free like the manifest)
# ---------------------------------------------------------------------------


def _download_base(request: Request) -> str:
    base = settings.public_api_url.rstrip("/") if settings.public_api_url else ""
    if base and "localhost" not in base and "127.0.0.1" not in base:
        return base
    if base:
        return base
    return str(request.base_url).rstrip("/") or f"https://{request.headers.get('host', '')}"


@admin_router.get(
    "/applications/{app_id}/update-manifest", response_model=UpdateManifestResponse
)
async def admin_update_manifest(
    app_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> UpdateManifestResponse:
    """Preview of the manifest a loader receives for this application."""
    app = await find_application(db, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return await _build_manifest(db, app, request)


@sdk_router.get("/sdk/updates/manifest", response_model=UpdateManifestResponse)
async def sdk_update_manifest(
    request: Request,
    app_id: str = Query(min_length=1, max_length=100),
    db: AsyncSession = Depends(get_db),
) -> UpdateManifestResponse:
    """Every currently published update file for one application."""
    app = await find_application(db, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    if not app.is_active:
        raise HTTPException(status_code=403, detail="APP_DISABLED")
    return await _build_manifest(db, app, request)


async def _build_manifest(
    db: AsyncSession, app: Application, request: Request
) -> UpdateManifestResponse:
    releases = await published_files_for_app(db, app.id)
    base = _download_base(request)
    files: list[UpdateFileStatus] = []
    for release in releases:
        files.append(
            UpdateFileStatus(
                file_name=release.file_name,
                version=release.version,
                sha256=release.sha256,
                size_bytes=release.size_bytes,
                notes=release.notes,
                release_id=str(release.id),
                download_url=f"{base}/api/sdk/updates/{release.id}/download",
                download_count=release.download_count,
                updated_at=as_aware(release.updated_at) or release.updated_at,
                pinned=bool(release.is_active),
            )
        )
    return UpdateManifestResponse(
        app_id=app.app_id,
        app_name=app.name,
        app_version=app.version,
        update_url=app.update_url,
        loader=await _loader_info(db),
        public_key=derive_signing_public_key_hex(app.app_id),
        generated_at=utcnow(),
        files=files,
    )


async def _loader_info(db: AsyncSession) -> LoaderInfoOut:
    """Global loader settings, shared by every application."""
    payload = await loader_link_payload(db)
    return LoaderInfoOut(
        link=payload["link"],
        file_name=payload["file_name"],
        api_url=loader_api_url(),
    )


async def _loader_link_out(db: AsyncSession, request: Request) -> LoaderLinkOut:
    payload = await loader_link_payload(db)
    summary: dict = {}
    if payload["release_id"]:
        release = await db.get(AppRelease, UUID(payload["release_id"]))
        if release is not None:
            summary = release_summary(release)
    app_count = (await db.execute(select(func.count(Application.id)))).scalar_one()
    return LoaderLinkOut(
        link=payload["link"],
        release_id=payload["release_id"],
        file_name=summary.get("file_name") or payload["file_name"],
        version=summary.get("version"),
        sha256=summary.get("sha256"),
        size_bytes=summary.get("size_bytes"),
        is_published=summary.get("is_published", None),
        updated_at=summary.get("updated_at"),
        api_url=loader_api_url(),
        app_count=int(app_count or 0),
    )


@admin_router.get("/updates/loader-link", response_model=LoaderLinkOut)
async def admin_get_loader_link(
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> LoaderLinkOut:
    """The global loader link shown in Workspace -> Updates."""
    return await _loader_link_out(db, request)


@admin_router.put("/updates/loader-link", response_model=LoaderLinkOut)
async def admin_set_loader_link(
    payload: LoaderLinkUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> LoaderLinkOut:
    """Set (or clear) the one link every application starts through."""
    previous = (await loader_link_payload(db))["link"]
    cleaned = await set_loader_link_row(db, payload.link, admin)
    await log_audit(
        db,
        action="loader.link",
        target_type="application",
        target_id="-",
        details={"from": previous, "to": cleaned, "source": "admin"},
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    return await _loader_link_out(db, request)


@sdk_router.get("/sdk/updates/loader", response_model=LoaderLinkOut)
async def sdk_loader_link(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> LoaderLinkOut:
    """Public: the link a generated launcher fetches at runtime.

    Unknown link -> 404 ``LOADER_LINK_MISSING`` so the launcher keeps trying
    later; a hidden (unpublished) release is treated the same way.
    """
    out = await _loader_link_out(db, request)
    if not out.link or not out.release_id or out.is_published is False:
        raise HTTPException(status_code=404, detail="LOADER_LINK_MISSING")
    return out


@admin_router.post("/updates/check", response_model=UpdateCheckResponse)
async def admin_update_check(
    payload: UpdateCheckRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: Admin = Depends(require_admin),
) -> UpdateCheckResponse:
    """Dry-run what one loader (with the given local file hashes) would be told."""
    app = await find_application(db, payload.app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    result = await _evaluate_update(db, app, payload, request)
    await log_audit(
        db,
        action="release.check",
        target_type="application",
        target_id=app.app_id,
        details=payload.model_dump(),
        request=request,
        admin_id=admin.id,
    )
    await db.commit()
    return result


@sdk_router.post("/sdk/updates/check", response_model=UpdateCheckResponse)
async def sdk_update_check(
    payload: UpdateCheckRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> UpdateCheckResponse:
    """Loader check-in: which files are newer than the ones it reports."""
    app = await find_application(db, payload.app_id)
    if app is None:
        raise HTTPException(status_code=403, detail="INVALID_APP")
    if not app.is_active:
        raise HTTPException(status_code=403, detail="APP_DISABLED")
    return await _evaluate_update(db, app, payload, request)


async def _evaluate_update(
    db: AsyncSession,
    app: Application,
    payload: UpdateCheckRequest,
    request: Request,
) -> UpdateCheckResponse:
    releases = await published_files_for_app(db, app.id)
    base = _download_base(request)
    by_name = {release.file_name.lower(): release for release in releases}
    client_hashes = {
        item.file_name.lower(): item.sha256.strip().lower()
        for item in payload.local_files
        if item.file_name.strip()
    }
    updates: list[UpdateFileStatus] = []
    up_to_date: list[str] = []

    for release in releases:
        key = release.file_name.lower()
        if client_hashes.get(key) == release.sha256.lower():
            up_to_date.append(release.file_name)
            continue
        if not release.is_active:
            # Published but not pinned: only clients that already know this
            # file (by name) are nudged. New files arrive via the manifest.
            if key not in client_hashes:
                continue
        updates.append(
            UpdateFileStatus(
                file_name=release.file_name,
                version=release.version,
                sha256=release.sha256,
                size_bytes=release.size_bytes,
                notes=release.notes,
                release_id=str(release.id),
                download_url=f"{base}/api/sdk/updates/{release.id}/download",
                download_count=release.download_count,
                updated_at=as_aware(release.updated_at) or release.updated_at,
                pinned=bool(release.is_active),
            )
        )

    # A file the loader already ships and that was pinned but pulled off the
    # shelf (unpublished) is simply absent: nothing to do.
    return UpdateCheckResponse(
        app_id=app.app_id,
        app_version=app.version,
        client_version=payload.client_version,
        update_required=bool(updates),
        updates=updates,
        up_to_date=up_to_date,
        generated_at=utcnow(),
    )


@sdk_router.get("/sdk/updates/{release_id}/download/meta")
async def download_release_meta(
    release_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Metadata for one update link: file name, SHA-256 and the plain URL.

    ``AkashUpdater.CheckAndUpdateFromLinkAsync`` calls this on
    ``{copied link}/meta`` before downloading, so one copied link is all a
    loader needs. 404 for unknown or hidden releases, same as the download.
    """
    release = await _published_release(db, release_id)
    return Response(
        content=json.dumps(
            {
                "file_name": release.file_name,
                "sha256": release.sha256,
                "size_bytes": release.size_bytes,
                "content_type": release.content_type or "application/octet-stream",
                "download_url": f"{_download_base(request)}/api/sdk/updates/{release.id}/download",
            }
        ),
        media_type="application/json",
        headers={"Cache-Control": "no-store", "X-Update-Sha256": release.sha256},
    )


async def _published_release(db: AsyncSession, release_id: str) -> AppRelease:
    """The published release - without the file bytes.

    The bytes live in their own table and are only read when a client really
    downloads the file, so the metadata of a link stays cheap.
    """
    try:
        rid = UUID(release_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Release not found")
    release = await db.scalar(
        select(AppRelease).where(AppRelease.id == rid, AppRelease.is_published.is_(True))
    )
    if release is None:
        raise HTTPException(status_code=404, detail="Release not found or not published")
    return release


@sdk_router.get("/sdk/updates/{release_id}/download")
async def download_release(
    release_id: str,
    db: AsyncSession = Depends(get_db),
) -> Response:
    # A browser that opened the "Copy link" URL ends in "/download" and gets
    # the raw file, so the copied link works on its own.
    release = await _published_release(db, release_id)
    data = await _read_blob(db, release.id)
    if data is None:
        raise HTTPException(status_code=404, detail="Release not found or not published")
    release.download_count = (release.download_count or 0) + 1
    await db.commit()
    # ASCII-safe Content-Disposition: the stored name is already sanitised.
    filename = release.file_name.replace('"', "") or "update.bin"
    return Response(
        content=data,
        media_type=release.content_type or "application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(len(data)),
            "X-Update-Sha256": release.sha256,
            "Cache-Control": "no-store",
            # Let nginx/Render proxy stream the file instead of buffering it.
            "X-Accel-Buffering": "no",
        },
    )
