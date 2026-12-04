"""Anti-tamper guard tests: nonce replay, login lockout, token revocation."""

from httpx import AsyncClient, Response

from tests.conftest import admin_headers, login_payload, seed_admin
from tests.test_api import create_app, create_key


async def _sdk_login(
    client: AsyncClient,
    app_id: str,
    key_string: str,
    nonce: str | None = None,
    device: str = "anti-dev-1",
) -> Response:
    payload = {
        "app_id": app_id,
        "key_string": key_string,
        "username": "anti-user",
        "device_id": device,
        "platform": "python",
        "app_version": "1.0.0",
    }
    if nonce is not None:
        payload["client_nonce"] = nonce
    return await client.post("/api/sdk/auth/login", json=payload)


async def test_login_requires_client_nonce(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Nonce Gate App")
    key = await create_key(client, headers, app_id)

    missing = await _sdk_login(client, app_id, key["key_string"], nonce=None)
    assert missing.status_code == 400
    assert missing.json()["detail"] == "NONCE_REQUIRED"

    too_short = await _sdk_login(client, app_id, key["key_string"], nonce="abc")
    assert too_short.status_code == 400
    assert too_short.json()["detail"] == "NONCE_REQUIRED"


async def test_login_nonce_is_single_use(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Replay App")
    key = await create_key(client, headers, app_id)

    first = await _sdk_login(client, app_id, key["key_string"], nonce="replay-nonce-1")
    assert first.status_code == 200, first.text

    replay = await _sdk_login(client, app_id, key["key_string"], nonce="replay-nonce-1")
    assert replay.status_code == 409
    assert replay.json()["detail"] == "NONCE_REUSED"

    # A fresh nonce on the same device works again: the guard blocks replay,
    # not the client. (Same device, so the1-device limit stays satisfied.)
    fresh = await _sdk_login(client, app_id, key["key_string"], nonce="replay-nonce-2")
    assert fresh.status_code == 200, fresh.text


async def test_heartbeat_requires_and_spends_nonce(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Hb Gate App")
    key = await create_key(client, headers, app_id)

    login = await _sdk_login(client, app_id, key["key_string"], nonce="hb-login-nonce")
    assert login.status_code == 200, login.text
    token = login.json()["session_token"]

    base = {
        "app_id": app_id,
        "session_token": token,
        "device_id": "anti-dev-1",
        "app_version": "1.0.0",
    }

    # Missing nonce -> structured failure, not a session kill.
    no_nonce = await client.post("/api/sdk/auth/heartbeat", json=base)
    assert no_nonce.status_code == 200
    assert no_nonce.json()["valid"] is False
    assert no_nonce.json()["reason"] == "NONCE_REQUIRED"

    framed = {**base, "client_nonce": "scan-nonce-9"}
    first = await client.post("/api/sdk/auth/heartbeat", json=framed)
    assert first.status_code == 200
    assert first.json()["valid"] is True
    assert first.json()["signature"]

    # Same frame replayed -> rejected as a replay with no signature.
    replay = await client.post("/api/sdk/auth/heartbeat", json=framed)
    assert replay.status_code == 200
    assert replay.json()["valid"] is False
    assert replay.json()["reason"] == "NONCE_REUSED"
    assert replay.json()["signature"] is None

    # A fresh nonce keeps scanning normally.
    next_scan = {**base, "client_nonce": "scan-nonce-10"}
    ok = await client.post("/api/sdk/auth/heartbeat", json=next_scan)
    assert ok.json()["valid"] is True


async def test_session_validate_rejects_nonce_replay(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Validate Replay App")
    key = await create_key(client, headers, app_id)

    login = await _sdk_login(client, app_id, key["key_string"], nonce="val-login-1")
    assert login.status_code == 200, login.text
    token = login.json()["session_token"]

    payload = {"session_token": token, "client_nonce": "val-frame-1"}
    first = await client.post("/api/sdk/auth/validate", json=payload)
    assert first.status_code == 200
    assert first.json()["valid"] is True

    replay = await client.post("/api/sdk/auth/validate", json=payload)
    assert replay.status_code == 200
    assert replay.json()["valid"] is False
    assert replay.json()["reason"] == "NONCE_REUSED"

    # Without a nonce the endpoint stays backward compatible.
    plain = await client.post("/api/sdk/auth/validate", json={"session_token": token})
    assert plain.status_code == 200
    assert plain.json()["valid"] is True


async def test_admin_lockout_after_repeated_failures(client: AsyncClient) -> None:
    for i in range(5):
        res = await client.post(
            "/api/auth/login",
            json=await login_payload(client, "admin@akash.auth", f"wrong-{i}"),
        )
        assert res.status_code == 401, res.text

    # Locked: even the correct password is refused, before any password check.
    locked = await client.post(
        "/api/auth/login",
        json=await login_payload(client, "admin@akash.auth", "StrongAdminPass123!"),
    )
    assert locked.status_code == 429
    assert int(locked.headers["Retry-After"]) > 0

    # A different email from the same IP is unaffected (lockout is per email+IP).
    other = await client.post(
        "/api/auth/login",
        json=await login_payload(client, "someone-else@akash.auth", "whatever"),
    )
    assert other.status_code == 401


async def test_logout_revokes_access_token(client: AsyncClient) -> None:
    await seed_admin()
    login = await client.post(
        "/api/auth/login",
        json=await login_payload(client, "admin@akash.auth", "StrongAdminPass123!"),
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    me = await client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200

    out = await client.post("/api/auth/logout", headers=headers)
    assert out.status_code == 200
    assert out.json()["status"] == "logged_out"

    after = await client.get("/api/auth/me", headers=headers)
    assert after.status_code == 401
    assert after.json()["detail"] == "Token revoked"

    # Revocation is per-token: a fresh login still works.
    fresh = await client.post(
        "/api/auth/login",
        json=await login_payload(client, "admin@akash.auth", "StrongAdminPass123!"),
    )
    assert fresh.status_code == 200
    fresh_me = await client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {fresh.json()['access_token']}"},
    )
    assert fresh_me.status_code == 200


async def test_failed_login_does_not_spend_nonce(client: AsyncClient) -> None:
    """A nonce used on a failed login can be retried after the cause is fixed."""
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Retry App")
    key = await create_key(client, headers, app_id)

    wrong_key = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": "AKSH-AAAA-BBBB-CCCC-DDDD",
            "username": "anti-user",
            "device_id": "anti-dev-1",
            "platform": "python",
            "app_version": "1.0.0",
            "client_nonce": "retry-nonce",
        },
    )
    assert wrong_key.status_code == 403

    # Same nonce now succeeds once the request itself is valid: failures do
    # not burn the nonce, only successes do.
    fixed = await _sdk_login(client, app_id, key["key_string"], nonce="retry-nonce")
    assert fixed.status_code == 200, fixed.text
