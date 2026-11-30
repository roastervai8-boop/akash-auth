"""Pydantic request and response schemas."""

from datetime import datetime
from enum import Enum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models import KeyStatus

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
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class AdminOut(ORMModel):
    id: str
    email: EmailStr
    is_active: bool
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ApplicationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class ApplicationOut(ORMModel):
    id: str
    app_id: str
    name: str
    is_active: bool
    created_at: datetime
    key_count: int = 0


class CredentialsOut(BaseModel):
    app_id: str
    app_secret: str
    api_url: str
    public_key: str
    product_id: str


class KeyCreate(BaseModel):
    application_id: str = Field(min_length=1, max_length=100)
    label: str | None = Field(default=None, max_length=120)
    duration: DurationLiteral = "30d"
    device_limit: int = Field(default=1, ge=1, le=100)


class KeyOut(ORMModel):
    id: str
    key_string: str
    application_id: str
    application_name: str | None = None
    label: str | None = None
    status: KeyStatus
    expires_at: datetime | None = None
    device_limit: int
    created_at: datetime
    activated_at: datetime | None = None
    last_used_at: datetime | None = None
    device_count: int = 0


class KeyStatusRequest(BaseModel):
    app_id: str = Field(min_length=1, max_length=100)
    app_secret: str | None = Field(default=None, max_length=128)
    key_string: str = Field(min_length=1, max_length=64)
    device_id: str | None = Field(default=None, max_length=255)
    platform: str | None = Field(default=None, max_length=64)
    app_version: str | None = Field(default=None, max_length=64)


class KeyStatusResponse(BaseModel):
    valid: bool
    application_id: str | None = None
    status: str | None = None
    expires_at: datetime | None = None
    device_limit: int | None = None
    device_count: int = 0
    reason: str


class AppVerifyRequest(BaseModel):
    app_id: str = Field(min_length=1, max_length=100)
    app_secret: str | None = Field(default=None, max_length=128)


class AppVerifyResponse(BaseModel):
    valid: bool
    application_id: str | None = None
    name: str | None = None
    reason: str


class UserAuthRequest(BaseModel):
    app_id: str = Field(min_length=1, max_length=100)
    app_secret: str | None = Field(default=None, max_length=128)
    key_string: str = Field(min_length=1, max_length=64)
    username: str = Field(min_length=1, max_length=320)
    device_id: str = Field(min_length=1, max_length=255)
    platform: str | None = Field(default=None, max_length=64)
    app_version: str | None = Field(default=None, max_length=64)


class UserAuthResponse(BaseModel):
    session_token: str
    expires_at: datetime
    application_id: str
    license_key_id: str
    device_id: str
    reason: str = "AUTH_OK"


class SessionValidateRequest(BaseModel):
    session_token: str = Field(min_length=1, max_length=200)


class SessionValidateResponse(BaseModel):
    valid: bool
    application_id: str | None = None
    license_key_id: str | None = None
    device_id: str | None = None
    expires_at: datetime | None = None
    reason: str


class DeviceValidateRequest(BaseModel):
    session_token: str = Field(min_length=1, max_length=200)
    device_id: str = Field(min_length=1, max_length=255)
    platform: str | None = Field(default=None, max_length=64)
    app_version: str | None = Field(default=None, max_length=64)


class DeviceValidateResponse(BaseModel):
    valid: bool
    application_id: str | None = None
    device_id: str | None = None
    reason: str


class KeyStatusUpdate(BaseModel):
    status: Literal["active", "inactive", "banned"]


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
