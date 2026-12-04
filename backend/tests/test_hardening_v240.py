"""Tests for the v2.4.0 hardening: durable revocation, per-client rate
limiting, and credential-rotation invalidation.

These cover the attacks that survive a naive implementation:

* a logged-out token must stay dead after the in-memory blacklist is gone
  (a restart used to resurrect it),
* a token minted before a password rotation must be rejected even when the
  process restarted,
* the rate limiter must key on the real client address so one attacker
  cannot exhaust a shared bucket for everybody else.
"""

from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.db import get_session_factory
from app.models import Admin, RevokedToken
from app.rate_limit import limit_for, reset_rate_limits
from app.security import hash_password
from tests.conftest import admin_headers, login_payload, seed_admin


# ---------------------------------------------------------------------------
# Durable revocation
# ---------------------------------------------------------------------------


async def test_logout_revocation_is_persisted(client: AsyncClient) -> None:
    await seed_admin()
    login = await client.post(
        "/api/auth/login",
        json=await login_payload(client, "admin@akash.auth", "StrongAdminPass123!"),
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]

    out = await client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert out.status_code == 200

    async with get_session_factory()() as db:
        rows = (await db.execute(select(RevokedToken))).scalars().all()
    assert rows, "logout did not persist a revocation row"
    now = datetime.now(timezone.utc)
    live_rows = []
    for row in rows:
        expires_at = row.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        live_rows.append(expires_at > now)
    assert any(live_rows)


async def test_revocation_survives_memory_wipe(client: AsyncClient) -> None:
    """A revoked token stays dead even if the process-local cache is lost."""
    await seed_admin()
    login = await client.post(
        "/api/auth/login",
        json=await login_payload(client, "admin@akash.auth", "StrongAdminPass123!"),
    )
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    await client.post("/api/auth/logout", headers=headers)

    # Simulate a redeploy: the in-memory blacklist is gone, the row is not.
    from app.antitamper import reset_antitamper

    reset_antitamper()

    after = await client.get("/api/auth/me", headers=headers)
    assert after.status_code == 401, after.text
    assert after.json()["detail"] == "Token revoked"


async def test_token_issued_before_password_change_is_rejected(client: AsyncClient) -> None:
    """Password rotation kills older tokens even without the blacklist."""
    await seed_admin()
    first = await client.post(
        "/api/auth/login",
        json=await login_payload(client, "admin@akash.auth", "StrongAdminPass123!"),
    )
    second = await client.post(
        "/api/auth/login",
        json=await login_payload(client, "admin@akash.auth", "StrongAdminPass123!"),
    )
    rotator_headers = {"Authorization": f"Bearer {first.json()['access_token']}"}
    other_headers = {"Authorization": f"Bearer {second.json()['access_token']}"}

    change = await client.post(
        "/api/auth/change-password",
        json={
            "current_password": "StrongAdminPass123!",
            "new_password": "RotatedPass2026!",
        },
        headers=rotator_headers,
    )
    assert change.status_code == 200, change.text

    from app.antitamper import reset_antitamper

    reset_antitamper()

    # The second token was never revoked explicitly, but it predates the
    # credential rotation, so the rotation still kills it.
    after = await client.get("/api/auth/me", headers=other_headers)
    assert after.status_code == 401, after.text
    assert "credential change" in after.json()["detail"]

    # The new password works and gets a fresh token.
    fresh = await client.post(
        "/api/auth/login",
        json=await login_payload(client, "admin@akash.auth", "RotatedPass2026!"),
    )
    assert fresh.status_code == 200, fresh.text


async def test_expired_revocations_are_pruned(client: AsyncClient) -> None:
    async with get_session_factory()() as db:
        db.add(
            RevokedToken(
                jti="old-jti",
                expires_at=datetime.now(timezone.utc) - timedelta(days=1),
            )
        )
        await db.commit()

    headers = await admin_headers(client)
    login = await client.post(
        "/api/auth/login",
        json=await login_payload(client, "admin@akash.auth", "StrongAdminPass123!"),
    )
    token = login.json()["access_token"]
    await client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})

    async with get_session_factory()() as db:
        remaining = (await db.execute(select(RevokedToken.jti))).scalars().all()
    assert "old-jti" not in remaining


# ---------------------------------------------------------------------------
# Rate limiting
# ---------------------------------------------------------------------------


def test_sensitive_paths_get_a_tighter_budget() -> None:
    assert limit_for("/api/auth/login") <= 10
    assert limit_for("/api/auth/challenge") <= 30
    assert limit_for("/api/auth/2fa/enable") <= 6
    assert limit_for("/api/sdk/auth/validate") > limit_for("/api/auth/login")


async def test_rate_limit_is_per_client_not_global(client: AsyncClient) -> None:
    """Exhausting one client's budget must not lock out another client."""
    reset_rate_limits()
    limit = limit_for("/api/auth/challenge")
    for _ in range(limit + 2):
        await client.get("/api/auth/challenge")
    blocked = await client.get("/api/auth/challenge")
    assert blocked.status_code == 429

    # A different client address gets its own bucket.
    other = await client.get(
        "/api/auth/challenge", headers={"X-Forwarded-For": "203.0.113.55"}
    )
    assert other.status_code == 200, other.text
    reset_rate_limits()


async def test_login_rate_limit_blocks_spraying(client: AsyncClient) -> None:
    reset_rate_limits()
    for _ in range(12):
        await client.post(
            "/api/auth/login",
            json=await login_payload(client, "victim@akash.auth", "wrong-pass-123"),
        )
    blocked = await client.post(
        "/api/auth/login",
        json=await login_payload(client, "victim@akash.auth", "wrong-pass-123"),
    )
    assert blocked.status_code == 429
    reset_rate_limits()


# ---------------------------------------------------------------------------
# Admin row sanity (regression guard for the new column usage)
# ---------------------------------------------------------------------------


async def test_admin_password_change_timestamp_is_persisted(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    res = await client.post(
        "/api/auth/change-password",
        json={
            "current_password": "StrongAdminPass123!",
            "new_password": "AnotherStrong2026!",
        },
        headers=headers,
    )
    assert res.status_code == 200
    async with get_session_factory()() as db:
        admin = (await db.execute(select(Admin))).scalars().first()
    assert admin is not None
    assert admin.password_changed_at is not None
