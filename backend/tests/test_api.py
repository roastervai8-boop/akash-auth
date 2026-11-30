"""End-to-end API tests against an in-memory database."""

from uuid import UUID

from httpx import AsyncClient

from app.db import get_session_factory
from app.models import LicenseKey
from app.security import derive_app_secret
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
