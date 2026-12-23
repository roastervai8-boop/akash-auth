"""End-to-end API tests against an in-memory database."""

from uuid import UUID

from httpx import AsyncClient

from app.db import get_session_factory
from app.models import LicenseKey
from app.page_builder import cmd_notice_lines
from app.security import (
    build_auth_signature_message,
    derive_app_secret,
    verify_auth_signature,
)
from tests.conftest import admin_headers


async def create_app(client: AsyncClient, headers: dict[str, str], name: str = "Test App") -> str:
    response = await client.post(
        "/api/admin/applications", json={"name": name}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()["app_id"]


async def create_key(
    client: AsyncClient,
    headers: dict[str, str],
    app_id: str,
    duration: str = "30d",
) -> dict:
    response = await client.post(
        "/api/admin/keys",
        json={
            "application_id": app_id,
            "label": "test key",
            "duration": duration,
            "device_limit": 1,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_credentials_publish_the_cmd_notice_policy(client: AsyncClient) -> None:
    """The panel must state what a refused EXE does: block, show the CMD notice,
    close it by itself - and say honestly when grace mode weakens the block."""
    headers = await admin_headers(client)
    app_id = await create_app(client, headers)

    body = (
        await client.get(f"/api/admin/applications/{app_id}/credentials", headers=headers)
    ).json()
    assert body["hard_kill_on_version_bump"] is True, "a version bump blocks by default"
    assert body["old_version_allowed"] is False
    assert body["cmd_window_seconds"] == 4
    assert "new version updated" in body["cmd_window_text"]
    assert "Panel is updating" in body["cmd_window_text"]
    # only the two operator banners may ever reach that window
    for token in ("paused", "banned", "revoked"):
        assert token not in body["cmd_window_text"]

    granted = await client.patch(
        f"/api/admin/applications/{app_id}",
        json={"old_version_allowed": True},
        headers=headers,
    )
    assert granted.status_code == 200, granted.text
    relaxed = (
        await client.get(f"/api/admin/applications/{app_id}/credentials", headers=headers)
    ).json()
    assert relaxed["hard_kill_on_version_bump"] is False


def test_notice_window_text_is_valid_cmd_input() -> None:
    """The preview the panel shows is the text cmd.exe actually has to run."""
    lines = cmd_notice_lines("new version updated", "1.0.0", "2.0.0")
    assert any("new version updated" in line for line in lines)
    assert any(line.startswith("  Current Version : 1.0.0") for line in lines)
    assert any(line.startswith("  Server Version  : 2.0.0") for line in lines)
    assert any("(4s)" in line for line in lines), "the hold has to be visible"


async def test_full_authentication_flow(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers)
    key = await create_key(client, headers, app_id, "lifetime")
    key_string = key["key_string"]

    credentials = await client.get(
        f"/api/admin/applications/{app_id}/credentials", headers=headers
    )
    assert credentials.status_code == 200
    body = credentials.json()
    assert body["app_id"] == app_id
    assert body["app_secret"] == derive_app_secret(app_id)
    assert "app_secret_master_key" not in body

    verify = await client.post(
        "/api/sdk/licenses/verify",
        json={"app_id": app_id, "key_string": key_string, "device_id": "device-1"},
    )
    assert verify.status_code == 200
    assert verify.json()["valid"] is True
    assert verify.json()["reason"] == "OK"

    auth = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key_string,
            "username": "user@example.com",
            "device_id": "device-1",
            "platform": "python",
            "app_version": "1.0.0",
            "client_nonce": "boot-login-1",
        },
    )
    assert auth.status_code == 200, auth.text
    token = auth.json()["session_token"]

    validate = await client.post("/api/sdk/auth/validate", json={"session_token": token})
    assert validate.status_code == 200
    assert validate.json()["valid"] is True

    device = await client.post(
        "/api/sdk/devices/validate",
        json={"session_token": token, "device_id": "device-1"},
    )
    assert device.json()["valid"] is True

    status = await client.post(
        "/api/sdk/licenses/status", json={"app_id": app_id, "key_string": key_string}
    )
    assert status.json()["valid"] is True
    assert status.json()["device_count"] == 1

    manifest = await client.get("/api/integration/manifest")
    assert manifest.status_code == 200
    assert manifest.json()["protocol"] == "akash-auth/v1"
    assert "/api/sdk/auth/login" in [
        item["path"] for item in manifest.json()["endpoints"]
    ]


async def test_keys_are_scoped_and_admin_protected(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_one = await create_app(client, headers, "Alpha")
    app_two = await create_app(client, headers, "Beta")
    key = await create_key(client, headers, app_one, "lifetime")

    mismatch = await client.post(
        "/api/sdk/licenses/verify",
        json={"app_id": app_two, "key_string": key["key_string"]},
    )
    assert mismatch.json()["reason"] == "KEY_APP_MISMATCH"

    no_auth = await client.get("/api/admin/applications")
    assert no_auth.status_code == 401

    banned = await client.patch(
        f"/api/admin/keys/{key['id']}", json={"status": "banned"}, headers=headers
    )
    assert banned.status_code == 200
    verify = await client.post(
        "/api/sdk/licenses/verify",
        json={"app_id": app_one, "key_string": key["key_string"]},
    )
    assert verify.json()["reason"] == "KEY_BANNED"


async def test_app_secret_is_optional_and_validated(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers)
    key = await create_key(client, headers, app_id, "lifetime")
    secret = derive_app_secret(app_id)

    good = await client.post(
        "/api/sdk/apps/verify", json={"app_id": app_id, "app_secret": secret}
    )
    assert good.json()["valid"] is True
    bad = await client.post(
        "/api/sdk/apps/verify", json={"app_id": app_id, "app_secret": "wrong"}
    )
    assert bad.json()["reason"] == "APP_SECRET_INVALID"

    bad_key = await client.post(
        "/api/sdk/licenses/verify",
        json={"app_id": app_id, "app_secret": "wrong", "key_string": key["key_string"]},
    )
    assert bad_key.json()["reason"] == "APP_SECRET_INVALID"
    good_key = await client.post(
        "/api/sdk/licenses/verify",
        json={"app_id": app_id, "app_secret": secret, "key_string": key["key_string"]},
    )
    assert good_key.json()["valid"] is True


async def test_device_limit_and_deletion(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers)
    key = await create_key(client, headers, app_id, "lifetime")

    first = await client.post(
        "/api/sdk/licenses/verify",
        json={"app_id": app_id, "key_string": key["key_string"], "device_id": "dev-a"},
    )
    assert first.json()["valid"] is True
    second = await client.post(
        "/api/sdk/licenses/verify",
        json={"app_id": app_id, "key_string": key["key_string"], "device_id": "dev-b"},
    )
    assert second.json()["reason"] == "DEVICE_LIMIT_REACHED"

    deleted = await client.delete(f"/api/admin/keys/{key['id']}", headers=headers)
    assert deleted.status_code == 200
    after = await client.post(
        "/api/sdk/licenses/status", json={"app_id": app_id, "key_string": key["key_string"]}
    )
    assert after.json()["reason"] == "INVALID_KEY"


async def test_expired_key_is_rejected(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers)
    key = await create_key(client, headers, app_id, "1d")
    async with get_session_factory()() as db:
        record = await db.get(LicenseKey, UUID(key["id"]))
        from datetime import datetime, timedelta, timezone

        record.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        await db.commit()
    result = await client.post(
        "/api/sdk/licenses/status", json={"app_id": app_id, "key_string": key["key_string"]}
    )
    assert result.json()["reason"] == "KEY_EXPIRED"


async def test_version_enforcement_heartbeat_variables_and_session_revoke(
    client: AsyncClient,
) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Versioned App")
    key = await create_key(client, headers, app_id, "lifetime")

    # Configure a server-gated variable for the main page
    var_res = await client.put(
        f"/api/admin/applications/{app_id}/variables/MAIN_SECRET",
        json={"value": "server-only-payload", "is_secret": True},
        headers=headers,
    )
    assert var_res.status_code == 200

    creds = (
        await client.get(f"/api/admin/applications/{app_id}/credentials", headers=headers)
    ).json()
    signing_pub = creds["signing_public_key"]

    # Missing or outdated version at login must fail
    no_ver = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key["key_string"],
            "username": "user",
            "device_id": "dev-win-1",
            "client_nonce": "nonce-1",
        },
    )
    assert no_ver.status_code == 403
    assert no_ver.json()["detail"] == "VERSION_REQUIRED"

    old_ver = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key["key_string"],
            "username": "user",
            "device_id": "dev-win-1",
            "app_version": "0.9.0",
            "client_nonce": "nonce-1",
        },
    )
    assert old_ver.status_code == 403
    assert old_ver.json()["detail"] == "OUTDATED_VERSION"

    # Matching version 1.0.0 succeeds and returns Ed25519 signature + server variables
    login_res = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key["key_string"],
            "username": "user",
            "device_id": "dev-win-1",
            "app_version": "1.0.0",
            "client_nonce": "nonce-login",
        },
    )
    assert login_res.status_code == 200, login_res.text
    login_body = login_res.json()
    assert login_body["variables"] == {"MAIN_SECRET": "server-only-payload"}
    assert verify_auth_signature(
        signing_pub,
        build_auth_signature_message(
            app_id=app_id,
            app_version="1.0.0",
            session_token=login_body["session_token"],
            device_id="dev-win-1",
            nonce="nonce-login",
            server_time=login_body["server_time"],
            status="AUTH_OK",
        ),
        login_body["signature"],
    )

    # Continuous main-page heartbeat succeeds while version matches
    hb = await client.post(
        "/api/sdk/auth/heartbeat",
        json={
            "app_id": app_id,
            "session_token": login_body["session_token"],
            "device_id": "dev-win-1",
            "app_version": "1.0.0",
            "client_nonce": "nonce-hb-1",
        },
    )
    assert hb.status_code == 200
    hb_body = hb.json()
    assert hb_body["valid"] is True
    assert hb_body["variables"] == {"MAIN_SECRET": "server-only-payload"}
    assert verify_auth_signature(
        signing_pub,
        build_auth_signature_message(
            app_id=app_id,
            app_version="1.0.0",
            session_token=login_body["session_token"],
            device_id="dev-win-1",
            nonce="nonce-hb-1",
            server_time=hb_body["server_time"],
            status="OK",
        ),
        hb_body["signature"],
    )

    # Admin bumps app version -> HARD kill-switch (default old_version_allowed
    # false): the EXE that is already running is kicked on its next heartbeat.
    patch_res = await client.patch(
        f"/api/admin/applications/{app_id}",
        json={"version": "1.0.1", "update_url": "https://example.com/update.exe"},
        headers=headers,
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["version"] == "1.0.1"
    assert patch_res.json()["old_version_allowed"] is False

    hb_after = await client.post(
        "/api/sdk/auth/heartbeat",
        json={
            "app_id": app_id,
            "session_token": login_body["session_token"],
            "device_id": "dev-win-1",
            "app_version": "1.0.0",
            "client_nonce": "nonce-hb-2",
        },
    )
    hb_after_body = hb_after.json()
    assert hb_after_body["valid"] is False
    assert hb_after_body["reason"] == "OUTDATED_VERSION"
    assert hb_after_body["required_version"] == "1.0.1"
    assert hb_after_body["variables"] == {}
    assert hb_after_body["signature"] is None

    # A fresh login from the old build is rejected and told to update.
    old_login = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key["key_string"],
            "username": "user",
            "device_id": "dev-win-1",
            "app_version": "1.0.0",
            "client_nonce": "nonce-login-old",
        },
    )
    assert old_login.status_code == 403
    assert old_login.json()["detail"] == "OUTDATED_VERSION"

    # Same block applies to the license verify endpoint.
    verify_old = await client.post(
        "/api/sdk/licenses/verify",
        json={
            "app_id": app_id,
            "key_string": key["key_string"],
            "device_id": "dev-win-1",
            "app_version": "1.0.0",
        },
    )
    assert verify_old.json()["valid"] is False
    assert verify_old.json()["reason"] == "OUTDATED_VERSION"
    assert verify_old.json()["required_version"] == "1.0.1"

    # Reset HWID allows binding a new device and revokes active sessions
    reset_res = await client.post(f"/api/admin/keys/{key['id']}/reset-hwid", headers=headers)
    assert reset_res.status_code == 200
    assert reset_res.json()["device_count"] == 0

    new_login = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key["key_string"],
            "username": "user",
            "device_id": "dev-win-2",
            "app_version": "1.0.1",
            "client_nonce": "nonce-login-2",
        },
    )
    assert new_login.status_code == 200


async def test_version_bump_kills_running_exes_by_default(client: AsyncClient) -> None:
    """Default policy: a version change kills running EXEs AND blocks old logins."""
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Kill Default App")
    key = await client.post(
        "/api/admin/keys",
        json={
            "application_id": app_id,
            "label": "shared",
            "duration": "lifetime",
            "device_limit": 0,
        },
        headers=headers,
    )
    assert key.status_code == 201, key.text
    key = key.json()

    tokens: dict[str, str] = {}
    for idx in (1, 2):
        res = await client.post(
            "/api/sdk/auth/login",
            json={
                "app_id": app_id,
                "key_string": key["key_string"],
                "username": f"user-{idx}",
                "device_id": f"dev-{idx}",
                "app_version": "1.0.0",
                "client_nonce": f"kill-default-login-{idx}",
            },
        )
        assert res.status_code == 200, res.text
        tokens[f"dev-{idx}"] = res.json()["session_token"]

    bump = await client.patch(
        f"/api/admin/applications/{app_id}",
        json={"version": "2.0.0"},
        headers=headers,
    )
    assert bump.status_code == 200
    assert bump.json()["version"] == "2.0.0"
    assert bump.json()["old_version_allowed"] is False

    for idx, (device_id, token) in enumerate(tokens.items(), start=1):
        hb = await client.post(
            "/api/sdk/auth/heartbeat",
            json={
                "app_id": app_id,
                "session_token": token,
                "device_id": device_id,
                "app_version": "1.0.0",
                "client_nonce": f"kill-default-hb-{idx}",
            },
        )
        body = hb.json()
        assert body["valid"] is False, body
        assert body["reason"] == "OUTDATED_VERSION"
        assert body["required_version"] == "2.0.0"
        assert body["variables"] == {}
        assert body["signature"] is None

        val = await client.post(
            "/api/sdk/auth/validate",
            json={
                "session_token": token,
                "device_id": device_id,
                "app_version": "1.0.0",
                "client_nonce": f"kill-default-val-{idx}",
            },
        )
        vbody = val.json()
        assert vbody["valid"] is False, vbody
        assert vbody["reason"] == "OUTDATED_VERSION"

    old_login = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key["key_string"],
            "username": "new-user",
            "device_id": "dev-3",
            "app_version": "1.0.0",
            "client_nonce": "kill-default-login-old",
        },
    )
    assert old_login.status_code == 403
    assert old_login.json()["detail"] == "OUTDATED_VERSION"

    new_login = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key["key_string"],
            "username": "new-user",
            "device_id": "dev-3",
            "app_version": "2.0.0",
            "client_nonce": "kill-default-login-new",
        },
    )
    assert new_login.status_code == 200, new_login.text


async def test_version_bump_grace_keeps_running_exes_alive(client: AsyncClient) -> None:
    """Opt-in grace mode: version change must not kill EXEs that are already running."""
    headers = await admin_headers(client)
    res = await client.post(
        "/api/admin/applications",
        json={"name": "Grace App", "old_version_allowed": True},
        headers=headers,
    )
    assert res.status_code == 201, res.text
    app_id = res.json()["app_id"]
    assert res.json()["old_version_allowed"] is True
    key = await client.post(
        "/api/admin/keys",
        json={
            "application_id": app_id,
            "label": "shared",
            "duration": "lifetime",
            "device_limit": 0,
        },
        headers=headers,
    )
    assert key.status_code == 201, key.text
    key = key.json()

    # Two EXEs log in on v1.0.0
    tokens: dict[str, str] = {}
    for idx in (1, 2):
        res = await client.post(
            "/api/sdk/auth/login",
            json={
                "app_id": app_id,
                "key_string": key["key_string"],
                "username": f"user-{idx}",
                "device_id": f"dev-{idx}",
                "app_version": "1.0.0",
                "client_nonce": f"grace-login-{idx}",
            },
        )
        assert res.status_code == 200, res.text
        tokens[f"dev-{idx}"] = res.json()["session_token"]

    # Admin bumps the version
    bump = await client.patch(
        f"/api/admin/applications/{app_id}",
        json={"version": "2.0.0"},
        headers=headers,
    )
    assert bump.status_code == 200
    assert bump.json()["version"] == "2.0.0"
    assert bump.json()["old_version_allowed"] is True

    # Running EXEs keep passing heartbeat + validate with their old version.
    for idx, (device_id, token) in enumerate(tokens.items(), start=1):
        hb = await client.post(
            "/api/sdk/auth/heartbeat",
            json={
                "app_id": app_id,
                "session_token": token,
                "device_id": device_id,
                "app_version": "1.0.0",
                "client_nonce": f"grace-hb-{idx}",
            },
        )
        body = hb.json()
        assert body["valid"] is True, body
        assert body["reason"] == "OK"
        assert body["required_version"] == "2.0.0"

        val = await client.post(
            "/api/sdk/auth/validate",
            json={
                "session_token": token,
                "device_id": device_id,
                "app_version": "1.0.0",
                "client_nonce": f"grace-val-{idx}",
            },
        )
        vbody = val.json()
        assert vbody["valid"] is True, vbody
        assert vbody["app_version"] == "2.0.0"

    # New logins from the old build are blocked.
    old_login = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key["key_string"],
            "username": "new-user",
            "device_id": "dev-3",
            "app_version": "1.0.0",
            "client_nonce": "grace-login-old",
        },
    )
    assert old_login.status_code == 403
    assert old_login.json()["detail"] == "OUTDATED_VERSION"

    # New logins on the new build succeed.
    new_login = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key["key_string"],
            "username": "new-user",
            "device_id": "dev-3",
            "app_version": "2.0.0",
            "client_nonce": "grace-login-new",
        },
    )
    assert new_login.status_code == 200, new_login.text


async def test_hard_kill_switch_terminates_running_exes(client: AsyncClient) -> None:
    """Explicit old_version_allowed=False on a grace-created app restores kill-switch."""
    headers = await admin_headers(client)
    created = await client.post(
        "/api/admin/applications",
        json={"name": "Kill App", "old_version_allowed": True},
        headers=headers,
    )
    assert created.status_code == 201
    app_id = created.json()["app_id"]
    key = await create_key(client, headers, app_id, "lifetime")

    login = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key["key_string"],
            "username": "user",
            "device_id": "dev-kill",
            "app_version": "1.0.0",
            "client_nonce": "kill-login-1",
        },
    )
    assert login.status_code == 200, login.text
    token = login.json()["session_token"]

    # Bump + disable the grace policy in one save.
    patch = await client.patch(
        f"/api/admin/applications/{app_id}",
        json={"version": "1.0.1", "old_version_allowed": False},
        headers=headers,
    )
    assert patch.status_code == 200
    assert patch.json()["old_version_allowed"] is False

    hb = await client.post(
        "/api/sdk/auth/heartbeat",
        json={
            "app_id": app_id,
            "session_token": token,
            "device_id": "dev-kill",
            "app_version": "1.0.0",
            "client_nonce": "kill-hb-1",
        },
    )
    body = hb.json()
    assert body["valid"] is False
    assert body["reason"] == "OUTDATED_VERSION"
    assert body["required_version"] == "1.0.1"
    assert body["variables"] == {}
    assert body["signature"] is None


async def test_unlimited_key_allows_multiple_devices_simultaneously(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Unlimited App")

    # Create a single unlimited key (device_limit = 0)
    res = await client.post(
        "/api/admin/keys",
        json={
            "application_id": app_id,
            "label": "Shared Unlimited",
            "duration": "lifetime",
            "device_limit": 0,
        },
        headers=headers,
    )
    assert res.status_code == 201, res.text
    key_data = res.json()
    assert key_data["device_limit"] == 0

    # 5 distinct devices log in concurrently with the exact same key
    sessions = []
    for idx in range(5):
        login_res = await client.post(
            "/api/sdk/auth/login",
            json={
                "app_id": app_id,
                "key_string": key_data["key_string"],
                "username": f"user-{idx}",
                "device_id": f"pc-device-{idx}",
                "app_version": "1.0.0",
                "client_nonce": f"nonce-{idx}",
            },
        )
        assert login_res.status_code == 200, login_res.text
        sessions.append((f"pc-device-{idx}", login_res.json()["session_token"]))

    # All 5 sessions pass main-page heartbeat scan simultaneously
    for device_id, token in sessions:
        hb = await client.post(
            "/api/sdk/auth/heartbeat",
            json={
                "app_id": app_id,
                "session_token": token,
                "device_id": device_id,
                "app_version": "1.0.0",
                "client_nonce": "scan-1",
            },
        )
        assert hb.json()["valid"] is True

    status_res = await client.post(
        "/api/sdk/licenses/status",
        json={"app_id": app_id, "key_string": key_data["key_string"]},
    )
    assert status_res.json()["unlimited_devices"] is True
    assert status_res.json()["device_count"] == 5

    # Also test upgrading a 1-device key to unlimited via PATCH
    locked_key = await create_key(client, headers, app_id, "30d")
    patch = await client.patch(
        f"/api/admin/keys/{locked_key['id']}",
        json={"device_limit": 0},
        headers=headers,
    )
    assert patch.status_code == 200
    assert patch.json()["device_limit"] == 0

    # Unlimited key works even on a device previously bound to another key
    rebind = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": locked_key["key_string"],
            "username": "user-rebind",
            "device_id": "pc-device-0",
            "app_version": "1.0.0",
            "client_nonce": "rebind-nonce",
        },
    )
    assert rebind.status_code == 200


async def test_deleting_a_key_kills_its_session_and_rows(client: AsyncClient) -> None:
    """A deleted key must never log in again and must not leave live sessions."""
    from sqlalchemy import func, select

    from app.models import Device, Session

    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Delete Kill")
    key = await create_key(client, headers, app_id, "lifetime")
    device_id = "pc-delete-1"

    login = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key["key_string"],
            "username": "u@example.com",
            "device_id": device_id,
            "platform": "python",
            "app_version": "1.0.0",
            "client_nonce": "del-login-1",
        },
    )
    assert login.status_code == 200, login.text
    token = login.json()["session_token"]

    deleted = await client.delete(f"/api/admin/keys/{key['id']}", headers=headers)
    assert deleted.status_code == 200

    # No session, device or key row survives the delete.
    async with get_session_factory()() as db:
        assert (await db.execute(select(func.count()).select_from(Session))).scalar_one() == 0
        assert (await db.execute(select(func.count()).select_from(Device))).scalar_one() == 0
        assert (await db.execute(select(func.count()).select_from(LicenseKey))).scalar_one() == 0

    # Same key string cannot log in again.
    again = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key["key_string"],
            "username": "u@example.com",
            "device_id": device_id,
            "platform": "python",
            "app_version": "1.0.0",
            "client_nonce": "del-login-2",
        },
    )
    assert again.status_code == 403
    assert again.json()["detail"] == "INVALID_KEY"

    # The old session token is dead.
    stale = await client.post(
        "/api/sdk/auth/validate",
        json={"session_token": token, "device_id": device_id},
    )
    assert stale.json()["valid"] is False
    assert stale.json()["reason"] == "SESSION_INVALID"

    heartbeat = await client.post(
        "/api/sdk/auth/heartbeat",
        json={
            "app_id": app_id,
            "session_token": token,
            "device_id": device_id,
            "app_version": "1.0.0",
            "client_nonce": "del-hb-1",
        },
    )
    assert heartbeat.json()["valid"] is False


async def test_banning_a_key_revokes_live_sessions_immediately(client: AsyncClient) -> None:
    """Banned / inactive keys stop logins AND kill already-running EXEs."""
    from sqlalchemy import func, select

    from app.models import Session, SessionStatus

    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Ban Kill")
    key = await create_key(client, headers, app_id, "lifetime")
    device_id = "pc-ban-1"

    login = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key["key_string"],
            "username": "u@example.com",
            "device_id": device_id,
            "platform": "python",
            "app_version": "1.0.0",
            "client_nonce": "ban-login-1",
        },
    )
    assert login.status_code == 200, login.text
    token = login.json()["session_token"]

    banned = await client.patch(
        f"/api/admin/keys/{key['id']}", json={"status": "banned"}, headers=headers
    )
    assert banned.status_code == 200

    async with get_session_factory()() as db:
        active = (
            await db.execute(
                select(func.count())
                .select_from(Session)
                .where(Session.status == SessionStatus.active)
            )
        ).scalar_one()
        assert active == 0

    # Heartbeat from the running EXE must fail right away.
    heartbeat = await client.post(
        "/api/sdk/auth/heartbeat",
        json={
            "app_id": app_id,
            "session_token": token,
            "device_id": device_id,
            "app_version": "1.0.0",
            "client_nonce": "ban-hb-1",
        },
    )
    body = heartbeat.json()
    assert body["valid"] is False
    assert body["reason"] in {"SESSION_REVOKED", "KEY_BANNED"}

    # A fresh login with the banned key is refused with KEY_BANNED.
    again = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key["key_string"],
            "username": "u@example.com",
            "device_id": device_id,
            "platform": "python",
            "app_version": "1.0.0",
            "client_nonce": "ban-login-2",
        },
    )
    assert again.status_code == 403
    assert again.json()["detail"] == "KEY_BANNED"

    # Inactive keys are refused too, and stop logins.
    inactivated_key = await create_key(client, headers, app_id, "lifetime")
    off = await client.patch(
        f"/api/admin/keys/{inactivated_key['id']}",
        json={"status": "inactive"},
        headers=headers,
    )
    assert off.status_code == 200
    off_login = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": inactivated_key["key_string"],
            "username": "u@example.com",
            "device_id": "pc-ban-2",
            "platform": "python",
            "app_version": "1.0.0",
            "client_nonce": "ban-login-3",
        },
    )
    assert off_login.status_code == 403
    assert off_login.json()["detail"] == "KEY_INACTIVE"


async def test_deleting_an_application_removes_everything(client: AsyncClient) -> None:
    """Deleting an application clears its keys, sessions and devices."""
    from sqlalchemy import func, select

    from app.models import Device, LicenseKey, Session

    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Wipe All")
    key = await create_key(client, headers, app_id, "lifetime")
    login = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key["key_string"],
            "username": "u@example.com",
            "device_id": "pc-wipe-1",
            "platform": "python",
            "app_version": "1.0.0",
            "client_nonce": "wipe-login-1",
        },
    )
    assert login.status_code == 200, login.text

    deleted = await client.delete(f"/api/admin/applications/{app_id}", headers=headers)
    assert deleted.status_code == 200

    async with get_session_factory()() as db:
        assert (await db.execute(select(func.count()).select_from(Device))).scalar_one() == 0
        assert (await db.execute(select(func.count()).select_from(Session))).scalar_one() == 0
        assert (await db.execute(select(func.count()).select_from(LicenseKey))).scalar_one() == 0
