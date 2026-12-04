"""Tests for the account-level slowdown (IP-independent brute-force guard).

The per-IP lockout tiers are useless against an attacker who rotates source
addresses: every request lands in a brand new bucket. The account counter is
keyed by the email alone, so rotating addresses cannot buy unlimited guesses.
"""

import time

from httpx import AsyncClient

from app.antitamper import account_delay, reset_antitamper
from app.rate_limit import reset_rate_limits
from tests.conftest import login_payload, seed_admin


async def _fail_once(client: AsyncClient, email: str, ip: str) -> None:
    reset_rate_limits()
    await client.post(
        "/api/auth/login",
        json=await login_payload(client, email, "wrong-password-123"),
        headers={"X-Forwarded-For": ip},
    )


async def test_account_delay_is_independent_of_source_address(
    client: AsyncClient,
) -> None:
    reset_antitamper()
    await seed_admin()

    # Ten failures, each from a different source address.
    for i in range(10):
        await _fail_once(client, "admin@akash.auth", f"203.0.113.{i + 1}")

    delay = account_delay("admin@akash.auth")
    assert delay >= 1.0, f"expected the account to be slowed down, got {delay}s"


async def test_account_delay_grows_with_failures(client: AsyncClient) -> None:
    reset_antitamper()
    await seed_admin()

    for i in range(10):
        await _fail_once(client, "admin@akash.auth", f"198.51.100.{i + 1}")
    first = account_delay("admin@akash.auth")

    for i in range(10):
        await _fail_once(client, "admin@akash.auth", f"192.0.2.{i + 1}")
    second = account_delay("admin@akash.auth")

    assert second > first, f"delay did not grow: {first}s -> {second}s"


async def test_successful_login_clears_the_account_delay(client: AsyncClient) -> None:
    reset_antitamper()
    await seed_admin()

    for i in range(10):
        await _fail_once(client, "admin@akash.auth", f"203.0.113.{i + 1}")
    assert account_delay("admin@akash.auth") > 0

    reset_rate_limits()
    ok = await client.post(
        "/api/auth/login",
        json=await login_payload(client, "admin@akash.auth", "StrongAdminPass123!"),
    )
    assert ok.status_code == 200, ok.text
    assert account_delay("admin@akash.auth") == 0.0


async def test_wrong_attempt_actually_waits(client: AsyncClient) -> None:
    """The delay must be real time, not just a counter."""
    reset_antitamper()
    await seed_admin()

    for i in range(10):
        await _fail_once(client, "admin@akash.auth", f"203.0.113.{i + 1}")

    reset_rate_limits()
    started = time.monotonic()
    await client.post(
        "/api/auth/login",
        json=await login_payload(client, "admin@akash.auth", "wrong-password-123"),
        headers={"X-Forwarded-For": "203.0.113.200"},
    )
    elapsed = time.monotonic() - started
    assert elapsed >= 0.9, f"attempt was not slowed down ({elapsed:.2f}s)"
