"""Panel hardening tests: challenge gate, honeytoken, 2FA, allowlist,
spray lockout, password policy, session check, and security headers."""

from httpx import AsyncClient
from sqlalchemy import select

from app.config import settings
from app.db import get_session_factory
from app.models import AuditLog
from app.security import sign_login_challenge, totp_code as current_totp
from tests.conftest import admin_headers, login_payload, seed_admin


# ---------------------------------------------------------------------------
# Login challenge gate
# ---------------------------------------------------------------------------


async def test_challenge_endpoint_returns_signed_payload(client: AsyncClient) -> None:
    res = await client.get("/api/auth/challenge")
    assert res.status_code == 200
    data = res.json()
    assert len(data["challenge"]) == 32
    assert data["expires_at"] > 0
    expected = sign_login_challenge(data["challenge"], data["expires_at"])
    assert data["challenge_sig"] == expected


async def test_login_without_challenge_is_rejected(client: AsyncClient) -> None:
    await seed_admin()
    res = await client.post(
        "/api/auth/login",
        json={"email": "admin@akash.auth", "password": "StrongAdminPass123!"},
    )
    assert res.status_code == 401
    assert res.json()["detail"] == "Invalid email or password"


async def test_login_with_forged_signature_is_rejected(client: AsyncClient) -> None:
    await seed_admin()
    challenge = (await client.get("/api/auth/challenge")).json()
    res = await client.post(
        "/api/auth/login",
        json={
            "email": "admin@akash.auth",
            "password": "StrongAdminPass123!",
            "challenge": challenge["challenge"],
            "challenge_expires_at": challenge["expires_at"],
            "challenge_sig": "0" * 64,  # forged without the master key
        },
    )
    assert res.status_code == 401


async def test_login_with_expired_challenge_is_rejected(client: AsyncClient) -> None:
    await seed_admin()
    challenge = (await client.get("/api/auth/challenge")).json()
    past = challenge["expires_at"] - 10_000
    # Signature is valid for the past timestamp, but the TTL check fails.
    res = await client.post(
        "/api/auth/login",
        json={
            "email": "admin@akash.auth",
            "password": "StrongAdminPass123!",
            "challenge": challenge["challenge"],
            "challenge_expires_at": past,
            "challenge_sig": sign_login_challenge(challenge["challenge"], past),
        },
    )
    assert res.status_code == 401


async def test_challenge_is_single_use(client: AsyncClient) -> None:
    await seed_admin()
    body = await login_payload(client, "admin@akash.auth", "StrongAdminPass123!")
    first = await client.post("/api/auth/login", json=body)
    assert first.status_code == 200, first.text
    # Replaying the exact same captured request must fail.
    replay = await client.post("/api/auth/login", json=body)
    assert replay.status_code == 401


async def test_failed_challenge_is_audited(client: AsyncClient) -> None:
    await seed_admin()
    challenge = (await client.get("/api/auth/challenge")).json()
    await client.post(
        "/api/auth/login",
        json={
            "email": "admin@akash.auth",
            "password": "StrongAdminPass123!",
            "challenge": challenge["challenge"],
            "challenge_expires_at": challenge["expires_at"],
            "challenge_sig": "f" * 64,
        },
    )
    async with get_session_factory()() as db:
        rows = (await db.execute(select(AuditLog))).scalars().all()
    assert any(r.action == "admin.challenge_rejected" for r in rows)


# ---------------------------------------------------------------------------
# Honeytoken trap (fake frontend backdoor)
# ---------------------------------------------------------------------------


async def test_honeytoken_password_is_rejected_and_audited(client: AsyncClient) -> None:
    await seed_admin()
    body = await login_payload(client, "admin@akash.auth", "AKASH_TRAP_debug-session-000")
    res = await client.post("/api/auth/login", json=body)
    assert res.status_code == 401
    assert res.json()["detail"] == "Invalid email or password"
    async with get_session_factory()() as db:
        rows = (await db.execute(select(AuditLog))).scalars().all()
    assert any(r.action == "admin.honeytoken_hit" for r in rows)


# ---------------------------------------------------------------------------
# Session check (the dashboard's boot gate)
# ---------------------------------------------------------------------------


async def test_session_check_requires_live_token(client: AsyncClient) -> None:
    # No token: the dashboard must never mount.
    assert (await client.get("/api/auth/me")).status_code == 401
    # Garbage token: same result.
    forged = await client.get(
        "/api/auth/me", headers={"Authorization": "Bearer not.a.token"}
    )
    assert forged.status_code == 401
    # Real token: dashboard allowed.
    headers = await admin_headers(client)
    ok = await client.get("/api/auth/me", headers=headers)
    assert ok.status_code == 200
    assert ok.json()["email"] == "admin@akash.auth"


# ---------------------------------------------------------------------------
# TOTP second factor
# ---------------------------------------------------------------------------


async def test_totp_login_flow(client: AsyncClient) -> None:
    headers = await admin_headers(client)

    setup = await client.post("/api/auth/2fa/setup", headers=headers)
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]

    enable = await client.post(
        "/api/auth/2fa/enable", json={"code": current_totp(secret)}, headers=headers
    )
    assert enable.status_code == 200
    assert enable.json()["totp_enabled"] is True

    # Password alone is no longer enough.
    missing = await client.post(
        "/api/auth/login", json=await login_payload(client, "admin@akash.auth", "StrongAdminPass123!")
    )
    assert missing.status_code == 401
    assert missing.json()["detail"] == "TOTP_REQUIRED"

    # Wrong code is rejected.
    wrong = await client.post(
        "/api/auth/login",
        json=await login_payload(client, "admin@akash.auth", "StrongAdminPass123!", "000000"),
    )
    assert wrong.status_code == 401

    # Correct code signs in.
    good = await client.post(
        "/api/auth/login",
        json=await login_payload(
            client, "admin@akash.auth", "StrongAdminPass123!", current_totp(secret)
        ),
    )
    assert good.status_code == 200, good.text

    # Disabling requires password + a valid code.
    disable = await client.post(
        "/api/auth/2fa/disable",
        json={"code": current_totp(secret), "current_password": "StrongAdminPass123!"},
        headers=headers,
    )
    assert disable.status_code == 200
    assert disable.json()["totp_enabled"] is False


# ---------------------------------------------------------------------------
# IP allowlist
# ---------------------------------------------------------------------------


async def test_ip_allowlist_blocks_other_addresses(
    client: AsyncClient, monkeypatch
) -> None:
    await seed_admin()
    monkeypatch.setattr(settings, "admin_ip_allowlist", ["203.0.113.7"])
    body = await login_payload(client, "admin@akash.auth", "StrongAdminPass123!")
    res = await client.post("/api/auth/login", json=body)
    assert res.status_code == 403

    # Allowlisted address passes the gate (and fails later only if wrong).
    monkeypatch.setattr(settings, "admin_ip_allowlist", ["127.0.0.1"])
    res2 = await client.post("/api/auth/login", json=body)
    assert res2.status_code in (200, 401)


# ---------------------------------------------------------------------------
# Per-IP password-spray lockout
# ---------------------------------------------------------------------------


async def test_per_ip_spray_lockout(client: AsyncClient) -> None:
    # 20 failures across 20 different emails from one IP trips the IP bucket.
    # The request rate limiter is reset per attempt so this exercises the
    # lockout tier itself, not the per-minute request budget.
    from app.rate_limit import reset_rate_limits

    for i in range(20):
        reset_rate_limits()
        body = await login_payload(client, f"victim-{i}@akash.auth", f"wrong-pass-{i}")
        res = await client.post("/api/auth/login", json=body)
        assert res.status_code == 401, res.text

    # Any further attempt from that IP is locked regardless of email.
    reset_rate_limits()
    final = await client.post(
        "/api/auth/login",
        json=await login_payload(client, "fresh@example.com", "whatever-123"),
    )
    assert final.status_code == 429


# ---------------------------------------------------------------------------
# Password policy
# ---------------------------------------------------------------------------


async def test_password_change_policy(client: AsyncClient) -> None:
    headers = await admin_headers(client)

    # Wrong current password.
    bad_current = await client.post(
        "/api/auth/change-password",
        json={"current_password": "Nope!", "new_password": "NewStrongPass123!"},
        headers=headers,
    )
    assert bad_current.status_code == 401

    # Too weak: 12+ chars but only one character class (policy needs three).
    weak = await client.post(
        "/api/auth/change-password",
        json={"current_password": "StrongAdminPass123!", "new_password": "abcdefghijkl"},
        headers=headers,
    )
    assert weak.status_code == 400

    # Honeytoken prefix can never become a real password.
    trap = await client.post(
        "/api/auth/change-password",
        json={
            "current_password": "StrongAdminPass123!",
            "new_password": "AKASH_TRAP_master-key-9",
        },
        headers=headers,
    )
    assert trap.status_code == 400

    # Valid change revokes the current token immediately.
    ok = await client.post(
        "/api/auth/change-password",
        json={"current_password": "StrongAdminPass123!", "new_password": "RotatedPass2026!"},
        headers=headers,
    )
    assert ok.status_code == 200
    assert ok.json()["reauth_required"] is True
    after = await client.get("/api/auth/me", headers=headers)
    assert after.status_code == 401


# ---------------------------------------------------------------------------
# Security headers
# ---------------------------------------------------------------------------


async def test_api_security_headers(client: AsyncClient) -> None:
    res = await client.get("/api/health")
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "DENY"
    assert "no-store" in res.headers.get("Cache-Control", "")
    assert "no-referrer" in res.headers.get("Referrer-Policy", "")
