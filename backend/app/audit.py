"""Audit log helper for privileged admin actions and SDK activity events."""

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.models import AuditLog


def client_ip(request: Request | None) -> str | None:
    """Real client IP behind the Railway proxy.

    The rightmost X-Forwarded-For entry is the one appended by our own proxy,
    so client-supplied spoofed entries to the left are ignored. Falls back to
    the direct peer address when no forwarding header exists (tests, direct).
    """
    if request is None:
        return None
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        parts = [part.strip() for part in forwarded.split(",") if part.strip()]
        if parts:
            return parts[-1][:64]
    return request.client.host[:64] if request.client else None


def user_agent(request: Request | None) -> str | None:
    """Truncated User-Agent so activity rows show what client made the call."""
    if request is None:
        return None
    value = request.headers.get("user-agent")
    return value[:160] if value else None


def mask_key(key_string: str) -> str:
    """Show only the head and tail of a license key in activity feeds."""
    value = (key_string or "").strip()
    if len(value) <= 4:
        return value
    if len(value) <= 8:
        # Compact key (8 hex chars): enough to identify it, middle hidden.
        return f"{value[:3]}...{value[-2:]}"
    if len(value) <= 14:
        return value
    return f"{value[:9]}...{value[-4:]}"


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
        ip_address=client_ip(request),
    )
    db.add(entry)
