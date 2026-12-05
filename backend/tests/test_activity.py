"""Run Details and Login Details activity feed tests."""

from httpx import AsyncClient

from tests.conftest import admin_headers
from tests.test_api import create_app, create_key


async def _login(
    client: AsyncClient,
    app_id: str,
    key_string: str,
    nonce: str,
    device: str = "run-pc-1",
    username: str = "buyer1",
):
    return await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key_string,
            "username": username,
            "device_id": device,
            "platform": "windows",
            "app_version": "1.0.0",
            "client_nonce": nonce,
        },
    )


async def test_login_details_capture_success_and_failure(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Activity App")
    key = await create_key(client, headers, app_id)

    # Failed attempt with a dead key
    fail = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": "AKSH-AAAA-BBBB-CCCC-DDDD",
            "username": "intruder",
            "device_id": "bad-pc",
            "platform": "linux",
            "app_version": "1.0.0",
            "client_nonce": "fail-nonce-1",
        },
    )
    assert fail.status_code == 403

    # Successful key login
    ok = await _login(client, app_id, key["key_string"], "good-nonce-1")
    assert ok.status_code == 200, ok.text

    res = await client.get("/api/admin/activity/logins", headers=headers)
    assert res.status_code == 200
    rows = res.json()
    actions = [row["action"] for row in rows]
    assert "sdk.login" in actions
    assert "sdk.login_failed" in actions

    success = next(row for row in rows if row["action"] == "sdk.login")
    details = success["details"]
    assert details["device_id"] == "run-pc-1"  # PC / hardware name
    assert details["username"] == "buyer1"
    assert details["platform"] == "windows"
    assert details["reason"] == "AUTH_OK"
    assert details["key_label"] == "test key"
    assert details["key_masked"].startswith(key["key_string"][:3])
    assert details["user_agent"]
    assert success["ip_address"]  # client IP recorded

    failed = next(row for row in rows if row["action"] == "sdk.login_failed")
    assert failed["details"]["reason"]  # e.g. INVALID_KEY
    assert failed["details"]["device_id"] == "bad-pc"
    assert failed["ip_address"]

    # Admin-only endpoint
    anon = await client.get("/api/admin/activity/logins")
    assert anon.status_code == 401


async def test_run_details_from_license_check_and_heartbeat(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Run App")
    key = await create_key(client, headers, app_id)

    # EXE startup license check creates a run row
    verify_payload = {
        "app_id": app_id,
        "key_string": key["key_string"],
        "device_id": "gaming-pc",
        "platform": "windows",
        "app_version": "1.0.0",
    }
    verify = await client.post("/api/sdk/licenses/verify", json=verify_payload)
    assert verify.status_code == 200
    assert verify.json()["valid"] is True

    # Throttle: an immediate re-check from the same device adds no second row
    repeat = await client.post("/api/sdk/licenses/verify", json=verify_payload)
    assert repeat.status_code == 200

    runs = (await client.get("/api/admin/activity/runs", headers=headers)).json()
    lic_rows = [row for row in runs if row["details"].get("source") == "license_check"]
    assert len(lic_rows) == 1
    assert lic_rows[0]["details"]["device_id"] == "gaming-pc"
    assert lic_rows[0]["details"]["platform"] == "windows"
    assert lic_rows[0]["details"]["key_masked"].startswith(key["key_string"][:3])
    assert lic_rows[0]["ip_address"]

    # First heartbeat of the session marks the EXE as live
    login = await _login(client, app_id, key["key_string"], "run-login-1", device="gaming-pc")
    assert login.status_code == 200, login.text
    token = login.json()["session_token"]

    hb_payload = {
        "app_id": app_id,
        "session_token": token,
        "device_id": "gaming-pc",
        "app_version": "1.0.0",
    }
    hb1 = await client.post("/api/sdk/auth/heartbeat", json={**hb_payload, "client_nonce": "run-scan-1"})
    assert hb1.json()["valid"] is True

    # Later scans of the same session never add more run rows
    hb2 = await client.post("/api/sdk/auth/heartbeat", json={**hb_payload, "client_nonce": "run-scan-2"})
    assert hb2.json()["valid"] is True

    runs = (await client.get("/api/admin/activity/runs", headers=headers)).json()
    hb_rows = [row for row in runs if row["details"].get("source") == "heartbeat"]
    assert len(hb_rows) == 1
    assert hb_rows[0]["details"]["device_id"] == "gaming-pc"
    assert hb_rows[0]["details"]["app_name"] == "Run App"
    assert hb_rows[0]["ip_address"]

    # Admin-only endpoint
    anon = await client.get("/api/admin/activity/runs")
    assert anon.status_code == 401


async def test_audit_logs_stay_admin_only(client: AsyncClient) -> None:
    """SDK activity rows must not leak into the admin Audit Logs view."""
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Separation App")
    key = await create_key(client, headers, app_id)
    assert (await _login(client, app_id, key["key_string"], "sep-nonce-1")).status_code == 200

    audit = await client.get("/api/admin/audit-logs", headers=headers)
    assert audit.status_code == 200
    actions = [row["action"] for row in audit.json()]
    assert actions, "admin login action should be present"
    assert all(not action.startswith("sdk.") for action in actions)
    assert "admin.login" in actions
