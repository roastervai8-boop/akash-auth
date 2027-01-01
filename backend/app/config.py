"""Central configuration loaded from environment variables."""

from functools import lru_cache
from typing import Any

from pydantic import Field, model_validator
from pydantic.fields import FieldInfo
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    EnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)


class _CsvListMixin:
    """Accept a plain comma-separated list for list-valued env fields.

    pydantic-settings JSON-decodes every complex field, so a Railway variable
    like ``ADMIN_IP_ALLOWLIST=1.2.3.4,5.6.7.8`` would raise a SettingsError
    and kill the container at import time. This mixin keeps the JSON array
    form working while also accepting the comma-separated form.
    """

    def prepare_field_value(
        self,
        field_name: str,
        field: FieldInfo,
        value: Any,
        value_is_complex: bool,
    ) -> Any:
        if field_name in _CSV_LIST_FIELDS and isinstance(value, str):
            text = value.strip()
            if not text.startswith("["):
                parts = [part.strip() for part in text.replace(";", ",").split(",")]
                return [part for part in parts if part]
        return super().prepare_field_value(  # type: ignore[misc]
            field_name, field, value, value_is_complex
        )


_CSV_LIST_FIELDS = frozenset({"admin_ip_allowlist", "allowed_origins", "open_key_apps"})


class _CsvListEnvSource(_CsvListMixin, EnvSettingsSource):
    pass


class _CsvListDotEnvSource(_CsvListMixin, DotEnvSettingsSource):
    pass


def normalize_database_url(url: str) -> str:
    """Accept common Postgres URL spellings and return an async SQLAlchemy URL."""
    cleaned = url.strip().strip('"').strip("'")
    if not cleaned:
        return cleaned
    if cleaned.startswith("postgres://"):
        return "postgresql+asyncpg://" + cleaned[len("postgres://") :]
    if cleaned.startswith("postgresql://"):
        return "postgresql+asyncpg://" + cleaned[len("postgresql://") :]
    return cleaned


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_database_url_field(cls, values: object) -> object:
        if isinstance(values, dict):
            url = values.get("database_url")
            if isinstance(url, str):
                values["database_url"] = normalize_database_url(url)
        return values

    environment: str = "development"
    database_url: str = "postgresql+asyncpg://akash:akash@localhost:5432/akash_auth"
    public_api_url: str = "http://localhost:8000"
    jwt_secret: str = "dev-only-jwt-secret-replace-me-1234567890"
    app_secret_master_key: str = "dev-only-master-key-replace-me-1234567890"
    access_token_expire_minutes: int = 60
    # Long-lived "remember me" window: after a browser restart the panel trades
    # its expired access token for a fresh one without asking for a password
    # again. 0 disables the sliding renewal entirely.
    refresh_window_days: int = 30
    allowed_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )
    rate_limit_per_minute: int = 60
    session_lifetime_days: int = 30
    secure_cookie: bool = False
    # Open login: the applications listed here accept ANY key string. Comma
    # separated app_ids, or "*" for every application. The per-app switch is the
    # app variable "open_login" (panel: Applications -> Variables) and is the
    # one to use for a normal app. Off by default.
    open_key_apps: list[str] = Field(default_factory=list)
    # Optional panel lockdown: when set, only these client IPs may sign in.
    admin_ip_allowlist: list[str] = Field(default_factory=list)
    # Label shown in the authenticator app for the TOTP account.
    admin_totp_issuer: str = "AKASH AUTH"
    # Open panel login: when enabled, ANY username + ANY password opens
    # the panel login form. This is the username/password surface; the
    # licence-key surface (/api/sdk/auth/login) stays untouched.
    # Off by default; the panel can also flip it at runtime through the
    # key_values row "admin.open_login".
    open_admin_login: bool = False
    # --- Deploy Status (GET /api/status) -------------------------------------
    # Where the source of truth lives, so the panel can read the live HEAD
    # commit instead of trusting a snapshot baked before the push. The GitHub
    # repo is read unauthenticated: no token ever reaches the server or browser.
    github_repo: str = "roastervai8-boop/akash-auth"
    github_branch: str = "main"
    # A probe is reused for this many seconds; GitHub answers ~60 req/hour per
    # egress IP without a token, so the panel must not pay for it per request.
    status_cache_seconds: int = 120
    status_probe_timeout: float = 8.0

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (
            init_settings,
            _CsvListEnvSource(settings_cls),
            _CsvListDotEnvSource(settings_cls),
            file_secret_settings,
        )

    @model_validator(mode="after")
    def enforce_production_secrets(self) -> "Settings":
        if self.environment.lower() == "production":
            if len(self.jwt_secret) < 32:
                raise RuntimeError("JWT_SECRET must be at least 32 characters in production")
            if len(self.app_secret_master_key) < 32:
                raise RuntimeError(
                    "APP_SECRET_MASTER_KEY must be at least 32 characters in production"
                )
            if self.secure_cookie is False:
                raise RuntimeError("SECURE_COOKIE must be true in production")
            if not self.database_url or "${{" in self.database_url:
                raise RuntimeError(
                    "DATABASE_URL must be a resolved PostgreSQL connection string"
                )
        return self

    @property
    def is_development(self) -> bool:
        return self.environment.lower() == "development"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
