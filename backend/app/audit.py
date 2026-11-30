"""Audit log helper for privileged admin actions."""

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.models import AuditLog


async def log_audit(
    db: AsyncSession,
    action: str,
    target_type: str,
    target_id: str | UUID | None = None,
    details: dict[str, Any] | None = None,
    request: Request | None = None,
    admin_id: UUID | None = None,
) -> None:
    entry = AuditLog(
        admin_id=admin_id,
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        details=details or {},
        ip_address=request.client.host if request and request.client else None,
    )
    db.add(entry)
