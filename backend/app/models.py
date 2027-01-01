"""SQLAlchemy ORM models."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    LargeBinary,
    String,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class KeyStatus(StrEnum):
    active = "active"
    # Paused: the key is not deleted and not banned. The EXE is refused with
    # KEY_PAUSED (the client shows "paused"), and every live session dies on
    # its next heartbeat. Resuming flips it back to active.
    paused = "paused"
    # Inactive: permanently retired by the admin, refused with KEY_INACTIVE.
    inactive = "inactive"
    # Banned: blacklisted after abuse, refused with KEY_BANNED.
    banned = "banned"


class SessionStatus(StrEnum):
    active = "active"
    revoked = "revoked"
    expired = "expired"


class Admin(Base):
    __tablename__ = "admins"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Second factor: the TOTP seed is stored AES-GCM encrypted, never in clear.
    totp_secret: Mapped[str | None] = mapped_column(String(256), nullable=True)
    totp_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    password_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    applications: Mapped[list["Application"]] = relationship(back_populates="owner")
    keys: Mapped[list["LicenseKey"]] = relationship(back_populates="creator")


class Application(Base):
    __tablename__ = "applications"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    app_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    owner_admin_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("admins.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[str] = mapped_column(String(64), default="1.0.0", server_default="1.0.0", nullable=False)
    enforce_version: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)
    # Grace policy: when False (default), bumping ``version`` is the hard
    # kill-switch — every older build fails login AND its running EXE is
    # terminated on the next heartbeat scan (OUTDATED_VERSION, no variables,
    # no signature), so the app cannot even reach its login page.
    # Set True only if you deliberately want old logins to keep working.
    old_version_allowed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    update_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    heartbeat_interval_sec: Mapped[int] = mapped_column(Integer, default=30, server_default="30", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    owner: Mapped["Admin"] = relationship(back_populates="applications")
    keys: Mapped[list["LicenseKey"]] = relationship(
        back_populates="application", cascade="all, delete-orphan", passive_deletes=True
    )
    devices: Mapped[list["Device"]] = relationship(
        back_populates="application", cascade="all, delete-orphan", passive_deletes=True
    )
    sessions: Mapped[list["Session"]] = relationship(
        back_populates="application", cascade="all, delete-orphan", passive_deletes=True
    )
    variables: Mapped[list["AppVariable"]] = relationship(
        back_populates="application", cascade="all, delete-orphan", passive_deletes=True
    )


class Reseller(Base):
    """A reselling account scoped to exactly one application.

    Resellers sign in with a username/password (separate from the admin
    email login) and can only mint and read keys for their own application.
    They never reach the admin surface: the ``role=reseller`` claim in the
    token is rejected by ``require_admin``, and vice versa.
    """

    __tablename__ = "resellers"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    username: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    key_lookup_hash: Mapped[str | None] = mapped_column(
        String(64), unique=True, index=True, nullable=True
    )
    key_preview: Mapped[str | None] = mapped_column(String(32), nullable=True)
    max_keys: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bound_device_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    bound_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    active_session_jti: Mapped[str | None] = mapped_column(String(64), nullable=True)
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("applications.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    created_by: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("admins.id", ondelete="SET NULL"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    application: Mapped["Application"] = relationship()
    # Effective app permissions. `application_id` above stays as the primary
    # (home) app for backwards compatibility; this table is the source of
    # truth for which applications the reseller may open and mint for.
    app_grants: Mapped[list["ResellerApplication"]] = relationship(
        back_populates="reseller", cascade="all, delete-orphan", passive_deletes=True
    )


class ResellerApplication(Base):
    """One granted application for one reseller.

    A reseller always keeps at least one grant. Newly created applications
    can be granted later without touching the reseller's login key.
    """

    __tablename__ = "reseller_applications"

    reseller_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("resellers.id", ondelete="CASCADE"),
        primary_key=True,
    )
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("applications.id", ondelete="CASCADE"),
        primary_key=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    reseller: Mapped["Reseller"] = relationship(back_populates="app_grants")
    application: Mapped["Application"] = relationship()


class LicenseKey(Base):
    __tablename__ = "license_keys"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    key_string: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("applications.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    created_by: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("admins.id", ondelete="SET NULL"), nullable=True
    )
    # Set when a reseller minted this key, so the owner can see who sold what.
    # NULL for admin-minted keys; the row survives a reseller deletion.
    reseller_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("resellers.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[KeyStatus] = mapped_column(
        Enum(KeyStatus, name="key_status"), default=KeyStatus.active, nullable=False
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    device_limit: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    application: Mapped["Application"] = relationship(back_populates="keys")
    creator: Mapped["Admin | None"] = relationship(back_populates="keys")
    devices: Mapped[list["Device"]] = relationship(
        back_populates="license_key", cascade="all, delete-orphan", passive_deletes=True
    )
    sessions: Mapped[list["Session"]] = relationship(
        back_populates="license_key", cascade="all, delete-orphan", passive_deletes=True
    )


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (
        Index("ix_devices_app_device", "application_id", "device_id", unique=True),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("applications.id", ondelete="CASCADE"),
        nullable=False,
    )
    license_key_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("license_keys.id", ondelete="CASCADE"),
        nullable=False,
    )
    device_id: Mapped[str] = mapped_column(String(255), nullable=False)
    platform: Mapped[str | None] = mapped_column(String(64), nullable=True)
    app_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    application: Mapped["Application"] = relationship(back_populates="devices")
    license_key: Mapped["LicenseKey"] = relationship(back_populates="devices")


class Session(Base):
    __tablename__ = "sessions"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("applications.id", ondelete="CASCADE"),
        nullable=False,
    )
    license_key_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("license_keys.id", ondelete="CASCADE"),
        nullable=False,
    )
    device_id: Mapped[str] = mapped_column(String(255), nullable=False)
    app_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    status: Mapped[SessionStatus] = mapped_column(
        Enum(SessionStatus, name="session_status"), default=SessionStatus.active, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    application: Mapped["Application"] = relationship(back_populates="sessions")
    license_key: Mapped["LicenseKey"] = relationship(back_populates="sessions")


class AppVariable(Base):
    __tablename__ = "app_variables"
    __table_args__ = (
        Index("ix_app_variables_app_key", "application_id", "key", unique=True),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("applications.id", ondelete="CASCADE"),
        nullable=False,
    )
    key: Mapped[str] = mapped_column(String(100), nullable=False)
    value: Mapped[str] = mapped_column(String(2000), nullable=False)
    is_secret: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    application: Mapped["Application"] = relationship(back_populates="variables")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    admin_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("admins.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    target_type: Mapped[str] = mapped_column(String(60), nullable=False)
    target_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True, nullable=False
    )


class ReleaseBlob(Base):
    """Raw bytes of one uploaded update file.

    Kept in its own table so the release list query never has to drag
    megabytes of EXE/DLL through PostgreSQL; the bytes are only read when a
    client actually downloads the file.
    """

    __tablename__ = "release_blobs"

    release_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("app_releases.id", ondelete="CASCADE"),
        primary_key=True,
    )
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class ReleaseBlobChunk(Base):
    """One piece of the raw bytes of an uploaded update file.

    A big file is stored in pieces: one statement with the whole file needs
    longer than a single statement may take on a small database (a 34 MB
    upload ended in HTTP 500), while every piece on its own stays quick.
    """

    __tablename__ = "release_blob_chunks"

    release_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("app_releases.id", ondelete="CASCADE"),
        primary_key=True,
    )
    chunk_index: Mapped[int] = mapped_column(Integer, primary_key=True, default=0)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class AppRelease(Base):
    """One uploaded update file (EXE / DLL / any binary) for one application.

    Every upload gets a new UUID, so the download URL is unguessable even
    though the endpoints are public: a loader only knows the URL after its
    license login returned the manifest. ``is_published`` is the switch a
    loader follows; ``is_active`` turns a release into a kill-switch pin (a
    client whose ``file_name`` is pinned to this release and whose hash
    differs is told to update from it).
    """

    __tablename__ = "app_releases"
    __table_args__ = (
        Index("ix_app_releases_app_created", "application_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("applications.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    file_name: Mapped[str] = mapped_column(String(200), nullable=False)
    content_type: Mapped[str] = mapped_column(
        String(120), default="application/octet-stream", nullable=False
    )
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    is_published: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    download_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    uploaded_by: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("admins.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    application: Mapped["Application"] = relationship()
    blob: Mapped["ReleaseBlob | None"] = relationship(
        cascade="all, delete-orphan", passive_deletes=True, uselist=False
    )


class KeyValue(Base):
    """Tiny global key -> value store for settings that are not tied to an admin.

    Used by the global loader link (``loader.download_link``): one link every
    application of the platform starts through, existing and future ones.
    """

    __tablename__ = "key_values"

    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    value: Mapped[str] = mapped_column(String(2000), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class RevokedToken(Base):
    """Durable access-token blacklist.

    The in-memory blacklist in app.antitamper dies with the process, so a
    redeploy would resurrect an already-logged-out token. This table keeps
    the revocation on disk: a revoked jti stays dead across restarts until
    its own expiry.
    """

    __tablename__ = "revoked_tokens"

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    revoked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


__all__ = [
    "Admin",
    "Application",
    "AppVariable",
    "LicenseKey",
    "Device",
    "Session",
    "AuditLog",
    "Reseller",
    "KeyValue",
    "RevokedToken",
    "AppRelease",
    "ReleaseBlob",
    "ReleaseBlobChunk",
    "KeyStatus",
    "SessionStatus",
]
