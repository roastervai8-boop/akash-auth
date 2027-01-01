"""Open login - an application can accept ANY key string.

Off by default. Two switches: the app variable ``open_login`` (panel) and the
env var ``OPEN_KEY_APPS``. With it on, every non-empty key logs in and the
typed string becomes a real key row, so sessions, devices and the whole
kill-switch keep working exactly as before.
"""

from httpx import AsyncClient

from tests.conftest import admin_headers
from tests.test_api import create_app


async def _login(client: AsyncClient, app_id: str, key_string: str, nonce: str = "nonce-1"):
    return await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key_string,
            "username": "buyer",
            "device_id": "pc-1",
            "platform": "windows",
            "app_version": "1.0.0",
            "client_nonce": nonce,
        },
    )


async def _enable_open_login(client: AsyncClient, headers: dict[str, str], app_id: str) -> None:
    res = await client.put(
        f"/api/admin/applications/{app_id}/variables/open_login",
        headers=headers,
        json={"value": "1"},
    )
    assert res.status_code == 200, res.text


async def test_unknown_key_is_refused_by_default(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Strict App")
    res = await _login(client, app_id, "any-key")
    assert res.status_code == 403
    assert res.json()["detail"] == "INVALID_KEY"


async def test_open_login_accepts_any_key(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Open App")
    await _enable_open_login(client, headers, app_id)

    first = await _login(client, app_id, "any-key", nonce="nonce-1")
    assert first.status_code == 200, first.text
    assert first.json()["session_token"]

    # A second, different key logs in as well.
    second = await _login(client, app_id, "other-key", nonce="nonce-2")
    assert second.status_code == 200, second.text
    assert second.json()["session_token"] != first.json()["session_token"]


async def test_open_login_reuses_the_same_key_row(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Open App Rows")
    await _enable_open_login(client, headers, app_id)

    first = await _login(client, app_id, "same-key", nonce="nonce-1")
    assert first.status_code == 200, first.text
    second = await _login(client, app_id, "same-key", nonce="nonce-2")
    assert second.status_code == 200, second.text
    assert first.json()["license_key_id"] == second.json()["license_key_id"]


async def test_open_login_keeps_the_kill_switch(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Open App Strict")
    await _enable_open_login(client, headers, app_id)

    off = await client.patch(
        f"/api/admin/applications/{app_id}",
        headers=headers,
        json={"is_active": False},
    )
    assert off.status_code == 200, off.text
    res = await _login(client, app_id, "any-key")
    assert res.status_code == 403
    assert res.json()["detail"] == "APP_DISABLED"


async def test_open_login_still_refuses_a_banned_key(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Open App Banned")
    await _enable_open_login(client, headers, app_id)

    first = await _login(client, app_id, "banned-key", nonce="nonce-1")
    assert first.status_code == 200, first.text
    key_id = first.json()["license_key_id"]

    banned = await client.patch(
        f"/api/admin/keys/{key_id}",
        headers=headers,
        json={"status": "banned"},
    )
    assert banned.status_code == 200, banned.text

    res = await _login(client, app_id, "banned-key", nonce="nonce-2")
    assert res.status_code == 403
    assert res.json()["detail"] == "KEY_BANNED"


async def test_open_login_still_enforces_the_version(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Open App Version")
    await _enable_open_login(client, headers, app_id)

    res = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": "any-key",
            "username": "buyer",
            "device_id": "pc-1",
            "platform": "windows",
            "app_version": "0.0.1",
            "client_nonce": "nonce-old",
        },
    )
    assert res.status_code == 403
    assert res.json()["detail"] == "OUTDATED_VERSION"
