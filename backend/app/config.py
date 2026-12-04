"""Central configuration loaded from environment variables."""

from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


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
    allowed_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )
    rate_limit_per_minute: int = 60
    session_lifetime_days: int = 30
    secure_cookie: bool = False
    # Optional panel lockdown: when set, only these client IPs may sign in.
    admin_ip_allowlist: list[str] = Field(default_factory=list)
    # Label shown in the authenticator app for the TOTP account.
    admin_totp_issuer: str = "AKASH AUTH"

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
