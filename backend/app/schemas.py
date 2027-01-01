"""Pydantic request and response schemas."""

import re
from datetime import datetime
from enum import Enum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models import KeyStatus, SessionStatus
from app.security import is_valid_key_format, normalize_key_string

DurationLiteral = Literal["1d", "7d", "30d", "90d", "365d", "lifetime"]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    @field_validator("*", mode="before")
    @classmethod
    def normalize_orm_values(cls, value: object) -> object:
        if isinstance(value, UUID):
            return str(value)
        if isinstance(value, Enum):
            return value.value
        return value


class AdminLogin(BaseModel):
    email: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=200)
    totp_code: str | None = Field(default=None, max_length=12)
    # Server-signed single-use challenge. Missing/forged/expired values are
    # rejected with the same generic 401 as a bad password.
    challenge: str | None = Field(default=None, max_length=128)
    challenge_expires_at: int | None = None
    challenge_sig: str | None = Field(default=None, max_length=128)


class AdminOut(ORMModel):
    id: str
    email: str
    is_active: bool
    created_at: datetime
    totp_enabled: bool = False
    last_login_at: datetime | None = None
    last_login_ip: str | None = None
    password_changed_at: datetime | None = None


class OpenLoginIn(BaseModel):
    """Turn the "any username / any password" panel login on or off."""

    enabled: bool


class OpenLoginOut(BaseModel):
    """Effective state of the open panel login switch."""

    enabled: bool
    source: str = "off"


class PublicApplicationOut(BaseModel):
    """One entry of the public application catalog (login page list)."""

    app_id: str
    name: str
    version: str


class TwoFactorSetupOut(BaseModel):
    """One-time payload for the authenticator app; the seed is shown once."""

    secret: str
    otpauth_uri: str
    digits: int = 6
    period_sec: int = 30


class TwoFactorCodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=12)


class TwoFactorDisableIn(BaseModel):
    code: str = Field(min_length=6, max_length=12)
    current_password: str = Field(min_length=1, max_length=200)


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=12, max_length=200)


class PasswordChangeOut(BaseModel):
    status: str = "password_changed"
    reauth_required: bool = True


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ApplicationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    version: str = Field(default="1.0.0", min_length=1, max_length=64)
    enforce_version: bool = True
    old_version_allowed: bool = False
    update_url: str | None = Field(default=None, max_length=500)
    heartbeat_interval_sec: int = Field(default=30, ge=5, le=3600)
    # Optional first license key, typed by the admin in the chip input.
    initial_key: str | None = Field(default=None, max_length=32)
    # How many extra keys to mint with the application (0 = none).
    initial_key_count: int = Field(default=0, ge=0, le=25)
    # Duration/device limit applied to the minted initial keys.
    initial_key_duration: DurationLiteral = "30d"
    initial_key_device_limit: int = Field(default=1, ge=0, le=10000)

    @field_validator("initial_key")
    @classmethod
    def validate_initial_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        candidate = value.strip()
        if not candidate:
            return None
        if not is_valid_key_format(candidate):
            raise ValueError(
                "Key must be 8 hex characters (ea8dab6a) or the legacy "
                "AKSH-XXXX-XXXX-XXXX-XXXX format"
            )
        return normalize_key_string(candidate)


class ApplicationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    version: str | None = Field(default=None, min_length=1, max_length=64)
    enforce_version: bool | None = None
    old_version_allowed: bool | None = None
    is_active: bool | None = None
    update_url: str | None = Field(default=None, max_length=500)
    heartbeat_interval_sec: int | None = Field(default=None, ge=5, le=3600)


class ApplicationOut(ORMModel):
    id: str
    app_id: str
    name: str
    version: str = "1.0.0"
    enforce_version: bool = True
    old_version_allowed: bool = False
    update_url: str | None = None
    heartbeat_interval_sec: int = 30
    is_active: bool
    created_at: datetime
    key_count: int = 0
    active_key_count: int = 0
    active_session_count: int = 0
    device_count: int = 0


class CredentialsOut(BaseModel):
    app_id: str
    app_secret: str
    api_url: str
    public_key: str
    product_id: str
    signing_public_key: str
    version: str
    enforce_version: bool
    heartbeat_interval_sec: int
    # Kill-switch notice policy: a version bump is a hard block when the app
    # enforces the version and grants no grace to older builds.
    old_version_allowed: bool = False
    hard_kill_on_version_bump: bool = True
    cmd_window_seconds: int = 4
    cmd_window_text: str = ""


class AppVariableUpsert(BaseModel):
    value: str = Field(max_length=2000)
    is_secret: bool = False


class AppVariableOut(ORMModel):
    id: str
    key: str
    value: str
    is_secret: bool
    created_at: datetime
    updated_at: datetime


class SessionOut(ORMModel):
    id: str
    application_id: str
    license_key_id: str
    key_string: str | None = None
    device_id: str
    app_version: str | None = None
    status: SessionStatus
    created_at: datetime
    expires_at: datetime
    last_seen_at: datetime
    last_heartbeat_at: datetime | None = None


class KeyCreate(BaseModel):
    application_id: str = Field(min_length=1, max_length=100)
    label: str | None = Field(default=None, max_length=120)
    duration: DurationLiteral = "30d"
    device_limit: int = Field(default=1, ge=0, le=10000)
    # Optional admin-chosen key (typed in the chip input). Omitted means the
    # server mints one.
    key_string: str | None = Field(default=None, max_length=32)

    @field_validator("key_string")
    @classmethod
    def validate_key_string(cls, value: str | None) -> str | None:
        if value is None:
            return None
        candidate = value.strip()
        if not candidate:
            return None
        if not is_valid_key_format(candidate):
            raise ValueError(
                "Key must be 8 hex characters (ea8dab6a) or the legacy "
                "AKSH-XXXX-XXXX-XXXX-XXXX format"
            )
        return normalize_key_string(candidate)


class KeyBulkCreate(BaseModel):
    """Mint several keys in one call (the "how many" field in the UI)."""

    application_id: str = Field(min_length=1, max_length=100)
    count: int = Field(default=1, ge=1, le=25)
    duration: DurationLiteral = "30d"
    device_limit: int = Field(default=1, ge=0, le=10000)
    label_prefix: str | None = Field(default=None, max_length=100)
    # Optional admin-chosen key used for the first slot of the batch.
    key_string: str | None = Field(default=None, max_length=32)

    @field_validator("key_string")
    @classmethod
    def validate_key_string(cls, value: str | None) -> str | None:
        if value is None:
            return None
        candidate = value.strip()
        if not candidate:
            return None
        if not is_valid_key_format(candidate):
            raise ValueError(
                "Key must be 8 hex characters (ea8dab6a) or the legacy "
                "AKSH-XXXX-XXXX-XXXX-XXXX format"
            )
        return normalize_key_string(candidate)


class KeyOut(ORMModel):
    id: str
    key_string: str
    application_id: str
    application_app_id: str | None = None
    application_name: str | None = None
    label: str | None = None
    status: KeyStatus
    expires_at: datetime | None = None
    device_limit: int
    created_at: datetime
    activated_at: datetime | None = None
    last_used_at: datetime | None = None
    device_count: int = 0


class KeyBulkOut(BaseModel):
    """Result of a bulk mint: the keys plus the count that was created."""

    count: int
    keys: list[KeyOut]


class LegacyKeyConvert(BaseModel):
    """Rewrite legacy AKSH-XXXX-XXXX-XXXX-XXXX keys to the compact format."""

    # Restrict the sweep to one application; omitted means every legacy key.
    application_id: str | None = Field(default=None, max_length=100)


# ---------------------------------------------------------------------------
# Resellers — a username/password account scoped to one application.
# ---------------------------------------------------------------------------

_USERNAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9._-]{2,49}")


class ResellerCreate(BaseModel):
    application_id: str = Field(min_length=1, max_length=100)
    username: str | None = Field(default=None, max_length=50)
    # Omitted = the server mints a strong password / login key and returns it once.
    password: str | None = Field(default=None, min_length=8, max_length=200)
    max_keys: int | None = Field(default=None, ge=0, le=100000)

    @field_validator("username")
    @classmethod
    def validate_username(cls, value: str | None) -> str | None:
        if value is None:
            return None
        candidate = value.strip().lower()
        if not candidate:
            return None
        if not _USERNAME_PATTERN.fullmatch(candidate):
            raise ValueError(
                "Username must be 3-50 characters: a-z, 0-9, dot, dash or "
                "underscore, starting with a letter or number"
            )
        return candidate


class ResellerAppGrant(BaseModel):
    app_id: str
    name: str
    is_primary: bool = False


class ResellerOut(BaseModel):
    id: str
    username: str
    application_app_id: str | None = None
    application_name: str | None = None
    applications: list[ResellerAppGrant] = []
    key_preview: str | None = None
    max_keys: int | None = None
    is_active: bool
    device_locked: bool = False
    bound_ip: str | None = None
    created_at: datetime
    last_login_at: datetime | None = None
    key_count: int = 0


class ResellerCreatedOut(ResellerOut):
    """Create/reset response — ``login_key`` and ``password`` are only ever present here."""

    password: str | None = None
    login_key: str | None = None


class ResellerUpdate(BaseModel):
    is_active: bool | None = None
    # Full replacement of the reseller's permitted applications. Entries are
    # public app_ids (e.g. "OPT"). The primary app is always kept; the list
    # can never be empty. Existing login key and password are unaffected.
    application_ids: list[str] | None = Field(default=None, max_length=200)
    primary_application_id: str | None = Field(default=None, max_length=100)
    # Setting a password resets it; the old one stops working immediately.
    password: str | None = Field(default=None, min_length=8, max_length=200)
    # reset_password=True mints a fresh random password and returns it once.
    reset_password: bool = False
    # reset_key=True mints a fresh reseller login key and clears the active session.
    reset_key: bool = False
    # reset_device=True unbinds the PC/IP lock so the reseller can sign in on a new PC.
    reset_device: bool = False
    max_keys: int | None = Field(default=None, ge=0, le=100000)


class ResellerLogin(BaseModel):
    key: str | None = Field(default=None, min_length=1, max_length=128)
    username: str | None = Field(default=None, min_length=1, max_length=50)
    password: str | None = Field(default=None, min_length=1, max_length=200)
    device_id: str | None = Field(default=None, min_length=4, max_length=128)
    # Same signed single-use challenge as the admin login (GET /auth/challenge).
    challenge: str | None = Field(default=None, max_length=128)
    challenge_expires_at: int | None = None
    challenge_sig: str | None = Field(default=None, max_length=128)


class ResellerAppInfo(BaseModel):
    app_id: str
    name: str
    version: str
    enforce_version: bool
    heartbeat_interval_sec: int


class ResellerMeOut(BaseModel):
    id: str
    username: str
    application: ResellerAppInfo
    applications: list[ResellerAppInfo] = []
    total_keys: int = 0
    active_keys: int = 0
    unlimited_keys: int = 0
    max_keys: int | None = None
    remaining_keys: int | None = None


class ResellerKeyCreate(BaseModel):
    """What a reseller may mint: keys for one of their granted apps only."""

    application_id: str | None = Field(default=None, max_length=100)
    count: int = Field(default=1, ge=1, le=25)
    duration: DurationLiteral = "30d"
    device_limit: int = Field(default=1, ge=0, le=10000)
    label_prefix: str | None = Field(default=None, max_length=100)
    key_string: str | None = Field(default=None, max_length=32)

    @field_validator("key_string")
    @classmethod
    def validate_key_string(cls, value: str | None) -> str | None:
        if value is None:
            return None
        candidate = value.strip()
        if not candidate:
            return None
        if not is_valid_key_format(candidate):
            raise ValueError(
                "Key must be 8 hex characters (ea8dab6a) or the legacy "
                "AKSH-XXXX-XXXX-XXXX-XXXX format"
            )
        return normalize_key_string(candidate)


class KeyStatusRequest(BaseModel):
    app_id: str = Field(min_length=1, max_length=100)
    app_secret: str | None = Field(default=None, max_length=128)
    key_string: str = Field(min_length=1, max_length=64)
    device_id: str | None = Field(default=None, max_length=255)
    platform: str | None = Field(default=None, max_length=64)
    app_version: str | None = Field(default=None, max_length=64)
    client_nonce: str | None = Field(default=None, max_length=128)


class KeyStatusResponse(BaseModel):
    valid: bool
    application_id: str | None = None
    status: str | None = None
    expires_at: datetime | None = None
    device_limit: int | None = None
    unlimited_devices: bool = False
    device_count: int = 0
    required_version: str | None = None
    update_url: str | None = None
    server_time: int | None = None
    nonce: str | None = None
    signature: str | None = None
    reason: str


class AppVerifyRequest(BaseModel):
    app_id: str = Field(min_length=1, max_length=100)
    app_secret: str | None = Field(default=None, max_length=128)
    app_version: str | None = Field(default=None, max_length=64)
    client_nonce: str | None = Field(default=None, max_length=128)


class AppVerifyResponse(BaseModel):
    valid: bool
    application_id: str | None = None
    name: str | None = None
    version: str | None = None
    enforce_version: bool = True
    required_version: str | None = None
    update_url: str | None = None
    update_manifest_url: str | None = None
    loader_link: str | None = None
    heartbeat_interval_sec: int | None = None
    signing_public_key: str | None = None
    server_time: int | None = None
    nonce: str | None = None
    signature: str | None = None
    reason: str


class UserAuthRequest(BaseModel):
    app_id: str = Field(min_length=1, max_length=100)
    app_secret: str | None = Field(default=None, max_length=128)
    key_string: str = Field(min_length=1, max_length=64)
    # Optional: license-only clients send the key alone (no username, no
    # password). When it is missing the audit row keeps username empty, the
    # license key is never copied into the log.
    username: str | None = Field(default=None, max_length=320)
    device_id: str = Field(min_length=1, max_length=255)
    platform: str | None = Field(default=None, max_length=64)
    app_version: str | None = Field(default=None, max_length=64)
    client_nonce: str | None = Field(default=None, max_length=128)


class UserAuthResponse(BaseModel):
    session_token: str
    expires_at: datetime
    application_id: str
    app_id: str | None = None
    license_key_id: str
    device_id: str
    app_version: str | None = None
    heartbeat_interval_sec: int = 30
    server_time: int = 0
    nonce: str | None = None
    signature: str | None = None
    variables: dict[str, str] = Field(default_factory=dict)
    reason: str = "AUTH_OK"
    # Global loader link (Workspace -> Updates). The client starts the loader
    # after a successful login, so the login response carries it too.
    loader_link: str | None = None


class SessionValidateRequest(BaseModel):
    session_token: str = Field(min_length=1, max_length=200)
    app_version: str | None = Field(default=None, max_length=64)
    device_id: str | None = Field(default=None, max_length=255)
    client_nonce: str | None = Field(default=None, max_length=128)


class SessionValidateResponse(BaseModel):
    valid: bool
    application_id: str | None = None
    app_id: str | None = None
    license_key_id: str | None = None
    device_id: str | None = None
    expires_at: datetime | None = None
    app_version: str | None = None
    required_version: str | None = None
    update_url: str | None = None
    server_time: int | None = None
    nonce: str | None = None
    signature: str | None = None
    reason: str


class HeartbeatRequest(BaseModel):
    app_id: str = Field(min_length=1, max_length=100)
    app_secret: str | None = Field(default=None, max_length=128)
    session_token: str = Field(min_length=1, max_length=200)
    device_id: str = Field(min_length=1, max_length=255)
    app_version: str | None = Field(default=None, max_length=64)
    client_nonce: str | None = Field(default=None, max_length=128)


class HeartbeatResponse(BaseModel):
    valid: bool
    reason: str
    app_id: str | None = None
    application_id: str | None = None
    device_id: str | None = None
    app_version: str | None = None
    required_version: str | None = None
    update_url: str | None = None
    heartbeat_interval_sec: int = 30
    server_time: int = 0
    nonce: str | None = None
    signature: str | None = None
    variables: dict[str, str] = Field(default_factory=dict)
    expires_at: datetime | None = None


class DeviceValidateRequest(BaseModel):
    session_token: str = Field(min_length=1, max_length=200)
    app_id: str | None = Field(default=None, max_length=100)
    device_id: str = Field(min_length=1, max_length=255)
    platform: str | None = Field(default=None, max_length=64)
    app_version: str | None = Field(default=None, max_length=64)
    client_nonce: str | None = Field(default=None, max_length=128)


class DeviceValidateResponse(BaseModel):
    valid: bool
    application_id: str | None = None
    device_id: str | None = None
    required_version: str | None = None
    update_url: str | None = None
    server_time: int | None = None
    nonce: str | None = None
    signature: str | None = None
    reason: str


class KeyStatusUpdate(BaseModel):
    status: Literal["active", "paused", "inactive", "banned"] | None = None
    device_limit: int | None = Field(default=None, ge=0, le=10000)


class AuditLogOut(ORMModel):
    id: str
    admin_id: str | None = None
    action: str
    target_type: str
    target_id: str | None = None
    details: dict
    ip_address: str | None = None
    created_at: datetime


class MessageResponse(BaseModel):
    message: str


# ---------------------------------------------------------------------------
# Main Page Builder (protected content, server-side only)
# ---------------------------------------------------------------------------


class PageBuilderRequest(BaseModel):
    """Ask the server for the protected AI prompt / manual snippets."""

    app_id: str = Field(min_length=1, max_length=64)
    target: str = Field(default="cpp", min_length=1, max_length=32)
    mode: Literal["prompt", "manual", "both"] = "both"
    feature: str | None = Field(default=None, max_length=2000)


class PageBuilderSnippet(BaseModel):
    id: str
    title: str
    language: str
    filename: str
    content: str


class PageBuilderResponse(BaseModel):
    app_id: str
    app_name: str
    target: str
    target_label: str
    mode: str
    prompt: str | None = None
    snippets: list[PageBuilderSnippet] = []
    server_time: int
    nonce: str
    signature: str
    signing_public_key: str
    expires_at: int


# ---------------------------------------------------------------------------
# Deploy Status (GET /api/status) - public, versions and timestamps only
# ---------------------------------------------------------------------------


class ReleaseOut(BaseModel):
    """One uploaded update file as the admin panel sees it."""

    id: str
    application_id: str
    app_id: str
    file_name: str
    version: str
    size_bytes: int
    sha256: str
    notes: str | None = None
    content_type: str = "application/octet-stream"
    is_published: bool = True
    is_active: bool = True
    download_count: int = 0
    download_url: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class UpdateFileStatus(BaseModel):
    """One update file the SDK tells a loader about."""

    file_name: str
    version: str
    sha256: str
    size_bytes: int
    notes: str | None = None
    release_id: str
    download_url: str
    download_count: int = 0
    updated_at: datetime | None = None
    pinned: bool = True


class LoaderLinkOut(BaseModel):
    """Global loader link — every application starts through this one EXE."""

    link: str | None = None
    release_id: str | None = None
    file_name: str | None = None
    version: str | None = None
    sha256: str | None = None
    size_bytes: int | None = None
    is_published: bool | None = None
    updated_at: datetime | None = None
    api_url: str | None = None
    app_count: int = 0


class LoaderLinkUpdate(BaseModel):
    link: str | None = Field(default=None, max_length=500)


class LoaderInfoOut(BaseModel):
    """What the generated integrations bake in: the link + loader settings."""

    link: str | None = None
    file_name: str = "AkashLoader.exe"
    api_url: str | None = None
    check_interval_min: int = 10
    version: str | None = None


class UpdateManifestResponse(BaseModel):
    app_id: str
    app_name: str | None = None
    app_version: str
    update_url: str | None = None
    loader: LoaderInfoOut | None = None
    public_key: str | None = None
    generated_at: datetime
    files: list[UpdateFileStatus] = Field(default_factory=list)


class LocalUpdateFile(BaseModel):
    """What a loader currently has on disk: file name + SHA-256."""

    file_name: str = Field(min_length=1, max_length=255)
    sha256: str = Field(min_length=64, max_length=64)


class UpdateCheckRequest(BaseModel):
    app_id: str = Field(min_length=1, max_length=100)
    client_version: str | None = Field(default=None, max_length=64)
    local_files: list[LocalUpdateFile] = Field(default_factory=list, max_length=100)


class UpdateCheckResponse(BaseModel):
    app_id: str
    app_version: str
    client_version: str | None = None
    update_required: bool = False
    updates: list[UpdateFileStatus] = Field(default_factory=list)
    up_to_date: list[str] = Field(default_factory=list)
    generated_at: datetime


class ServiceLiveStatus(BaseModel):
    """One service as the API can actually observe it.

    `source` tells the panel where the number came from so a stale fallback is
    never rendered as a live value.
    """

    version: str | None = None
    deployed_at: str | None = None
    sha: str | None = None
    message: str | None = None
    online: bool = True
    source: Literal["live", "build", "boot", "panel"] = "build"


class MigrationStatus(BaseModel):
    """Alembic state of the database this process is talking to.

    A failed migration leaves the API serving the old schema, so a kill-switch
    rule can be dead in production while `/api/health` still says ok.
    """

    applied: str | None = None
    expected: str | None = None
    up_to_date: bool = False


class DeployStatusResponse(BaseModel):
    version: str
    generated_at: str
    github: ServiceLiveStatus
    netlify: ServiceLiveStatus
    render: ServiceLiveStatus
    migrations: MigrationStatus = MigrationStatus()
