"""Open panel login: any username + any password signs in."""

from httpx import AsyncClient
from sqlalchemy import select

from app.config import settings
from app.db import get_session_factory
from app.models import Admin, AuditLog
from app.open_admin_login import set_open_login_row
from tests.conftest import admin_headers, login_payload, seed_admin


async def _switch(enabled: bool) -> None:
    async with get_session_factory()() as db:
        await set_open_login_row(db, enabled)
        await db.commit()


async def test_open_login_is_off_by_default(client: AsyncClient) -> None:
    await seed_admin()
    res = await client.post(
        "/api/auth/login",
        json=await login_payload(client, "admin@akash.auth", "wrong-password"),
    )
    assert res.status_code == 401


async def test_any_username_passes_when_enabled(client: AsyncClient) -> None:
    await _switch(True)
    res = await client.post(
        "/api/auth/login",
        json=await login_payload(client, "random-guest", "whatever"),
    )
    assert res.status_code == 200, res.text
    token = res.json()["access_token"]

    # The auto-provisioned account is a real row, so the panel API works.
    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == "random-guest"

    async with get_session_factory()() as db:
        rows = (await db.execute(select(Admin))).scalars().all()
    assert any(row.email == "random-guest" for row in rows)


async def test_open_login_keeps_the_challenge_gate(client: AsyncClient) -> None:
    await _switch(True)
    res = await client.post("/api/auth/login", json={"email": "guest", "password": "x"})
    assert res.status_code == 401


async def test_open_login_still_burns_the_honeytoken(client: AsyncClient) -> None:
    await _switch(True)
    res = await client.post(
        "/api/auth/login",
        json=await login_payload(client, "guest", "AKASH_TRAP_master-key"),
    )
    assert res.status_code == 401


async def test_open_login_can_be_switched_off_again(client: AsyncClient) -> None:
    await _switch(True)
    ok = await client.post(
        "/api/auth/login", json=await login_payload(client, "guest", "whatever")
    )
    assert ok.status_code == 200
    await _switch(False)
    bad = await client.post(
        "/api/auth/login", json=await login_payload(client, "other-guest", "whatever")
    )
    assert bad.status_code == 401


async def test_env_switch_also_opens_the_login(client: AsyncClient, monkeypatch) -> None:
    monkeypatch.setattr(settings, "open_admin_login", True)
    res = await client.post(
        "/api/auth/login", json=await login_payload(client, "env-guest", "whatever")
    )
    assert res.status_code == 200


async def test_panel_can_toggle_the_switch(client: AsyncClient) -> None:
    headers = await admin_headers(client)

    state = await client.get("/api/auth/open-login", headers=headers)
    assert state.status_code == 200
    assert state.json()["enabled"] is False

    on = await client.post(
        "/api/auth/open-login", json={"enabled": True}, headers=headers
    )
    assert on.status_code == 200
    assert on.json()["enabled"] is True

    ok = await client.post(
        "/api/auth/login", json=await login_payload(client, "panel-guest", "whatever")
    )
    assert ok.status_code == 200

    off = await client.post(
        "/api/auth/open-login", json={"enabled": False}, headers=headers
    )
    assert off.status_code == 200
    assert off.json()["enabled"] is False


async def test_open_login_is_audited(client: AsyncClient) -> None:
    await _switch(True)
    await client.post(
        "/api/auth/login", json=await login_payload(client, "audited-guest", "x")
    )
    async with get_session_factory()() as db:
        rows = (await db.execute(select(AuditLog))).scalars().all()
    assert any(row.action == "admin.login_open" for row in rows)
