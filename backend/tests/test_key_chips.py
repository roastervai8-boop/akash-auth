"""v2.6.0: compact license keys, chip-style key creation, key counts.

Covers the admin-side key features (custom key, bulk mint, keys minted with
an application) and the server-side brute-force guard that protects the
smaller 32-bit compact key space.
"""

from httpx import AsyncClient

from app.keyguard import cooldown_seconds, record_failure, reset
from app.security import is_compact_key, is_valid_key_format
from tests.conftest import admin_headers
from tests.test_api import create_app, create_key


async def test_generated_keys_are_compact(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Compact App")
    key = await create_key(client, headers, app_id)

    assert is_compact_key(key["key_string"])
    assert len(key["key_string"]) == 8
    assert is_valid_key_format(key["key_string"])


async def test_custom_key_is_stored_verbatim(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Custom Key App")

    created = await client.post(
        "/api/admin/keys",
        json={
            "application_id": app_id,
            "label": "typed by admin",
            "duration": "30d",
            "device_limit": 1,
            "key_string": "ea8dab6a",
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    assert created.json()["key_string"] == "ea8dab6a"

    # Uppercase input is normalized to the canonical lowercase spelling.
    upper = await client.post(
        "/api/admin/keys",
        json={"application_id": app_id, "key_string": "DEADBEEF"},
        headers=headers,
    )
    assert upper.status_code == 201, upper.text
    assert upper.json()["key_string"] == "deadbeef"

    # The same key cannot be minted twice.
    duplicate = await client.post(
        "/api/admin/keys",
        json={"application_id": app_id, "key_string": "ea8dab6a"},
        headers=headers,
    )
    assert duplicate.status_code == 409

    # Garbage is rejected by the schema, not silently stored.
    invalid = await client.post(
        "/api/admin/keys",
        json={"application_id": app_id, "key_string": "not-a-key"},
        headers=headers,
    )
    assert invalid.status_code == 422


async def test_bulk_mint_reports_the_exact_count(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Bulk App")

    response = await client.post(
        "/api/admin/keys/bulk",
        json={
            "application_id": app_id,
            "count": 5,
            "duration": "30d",
            "device_limit": 1,
            "label_prefix": "batch",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["count"] == 5
    assert len(body["keys"]) == 5
    assert len({key["key_string"] for key in body["keys"]}) == 5
    assert all(is_compact_key(key["key_string"]) for key in body["keys"])
    assert all(key["label"] == f"batch-{index + 1}" for index, key in enumerate(body["keys"]))

    listed = await client.get(f"/api/admin/keys?application_id={app_id}", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 5

    # A custom key takes the first slot of the batch.
    mixed = await client.post(
        "/api/admin/keys/bulk",
        json={"application_id": app_id, "count": 2, "key_string": "feedface"},
        headers=headers,
    )
    assert mixed.status_code == 201, mixed.text
    assert mixed.json()["keys"][0]["key_string"] == "feedface"
    assert mixed.json()["count"] == 2


async def test_application_can_be_created_with_initial_keys(client: AsyncClient) -> None:
    headers = await admin_headers(client)

    response = await client.post(
        "/api/admin/applications",
        json={
            "name": "App With Keys",
            "version": "1.0.0",
            "initial_key": "c0ffee42",
            "initial_key_count": 3,
            "initial_key_duration": "lifetime",
            "initial_key_device_limit": 0,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    app = response.json()
    assert app["key_count"] == 4
    assert app["active_key_count"] == 4

    listed = await client.get(f"/api/admin/keys?application_id={app['app_id']}", headers=headers)
    keys = listed.json()
    assert len(keys) == 4
    assert "c0ffee42" in [key["key_string"] for key in keys]
    assert all(key["device_limit"] == 0 for key in keys)

    # A rejected custom key blocks the whole creation (no orphan app).
    bad = await client.post(
        "/api/admin/applications",
        json={"name": "Broken App", "initial_key": "zzzz"},
        headers=headers,
    )
    assert bad.status_code == 422


async def test_key_count_is_reported_on_the_application(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Counted App")

    empty = await client.get("/api/admin/applications", headers=headers)
    entry = next(item for item in empty.json() if item["app_id"] == app_id)
    assert entry["key_count"] == 0
    assert entry["active_key_count"] == 0

    await create_key(client, headers, app_id)
    await client.post(
        "/api/admin/keys/bulk",
        json={"application_id": app_id, "count": 2},
        headers=headers,
    )

    listed = await client.get("/api/admin/applications", headers=headers)
    entry = next(item for item in listed.json() if item["app_id"] == app_id)
    assert entry["key_count"] == 3
    assert entry["active_key_count"] == 3


async def test_compact_key_verifies_case_insensitively(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Case App")
    key = await create_key(client, headers, app_id)

    upper = await client.post(
        "/api/sdk/licenses/verify",
        json={"app_id": app_id, "key_string": key["key_string"].upper()},
    )
    assert upper.status_code == 200
    assert upper.json()["valid"] is True


async def test_rejected_keys_are_throttled(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Throttle App")
    key = await create_key(client, headers, app_id)
    reset()

    payload = {"app_id": app_id, "key_string": "deadbeef"}
    for _ in range(5):
        rejected = await client.post("/api/sdk/licenses/verify", json=payload)
        assert rejected.status_code == 200
        assert rejected.json()["valid"] is False

    # The next probe is blocked before the database is touched.
    blocked = await client.post("/api/sdk/licenses/verify", json=payload)
    assert blocked.status_code == 429
    assert blocked.headers.get("Retry-After")

    # A valid key still works for another app: the budget is per app.
    other = await create_app(client, headers, "Clean App")
    other_key = await create_key(client, headers, other)
    ok = await client.post(
        "/api/sdk/licenses/verify",
        json={"app_id": other, "key_string": other_key["key_string"]},
    )
    assert ok.status_code == 200
    assert ok.json()["valid"] is True

    # A successful check clears that app's budget again.
    reset()
    assert cooldown_seconds(app_id) == 0
    record_failure(app_id)
    assert cooldown_seconds(app_id) == 0  # under the first tier


async def test_legacy_keys_convert_to_compact(client: AsyncClient) -> None:
    """POST /admin/keys/convert-legacy rewrites AKSH-... keys to 8 hex chars."""
    headers = await admin_headers(client)
    reset()
    app_id = await create_app(client, headers, "Legacy Convert App")
    legacy = "AKSH-SW2A-CR7M-3K2Q-52TQ"
    created = await client.post(
        "/api/admin/keys",
        json={
            "application_id": app_id,
            "key_string": legacy,
            "duration": "lifetime",
            "device_limit": 0,
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text

    # The long key works before conversion.
    before = await client.post(
        "/api/sdk/licenses/verify",
        json={"app_id": app_id, "key_string": legacy},
    )
    assert before.status_code == 200
    assert before.json()["valid"] is True

    # A second app's legacy key must survive a scoped conversion.
    other_id = await create_app(client, headers, "Other Legacy App")
    other_legacy = "AKSH-AAAA-BBBB-CCCC-DDDD"
    other_created = await client.post(
        "/api/admin/keys",
        json={"application_id": other_id, "key_string": other_legacy},
        headers=headers,
    )
    assert other_created.status_code == 201, other_created.text

    scoped = await client.post(
        "/api/admin/keys/convert-legacy",
        json={"application_id": app_id},
        headers=headers,
    )
    assert scoped.status_code == 200, scoped.text
    body = scoped.json()
    assert body["count"] == 1
    new_key = body["keys"][0]["key_string"]
    assert is_compact_key(new_key)
    assert new_key != legacy

    # The old string is dead; the returned key verifies.
    dead = await client.post(
        "/api/sdk/licenses/verify",
        json={"app_id": app_id, "key_string": legacy},
    )
    assert dead.status_code == 200
    assert dead.json()["valid"] is False
    alive = await client.post(
        "/api/sdk/licenses/verify",
        json={"app_id": app_id, "key_string": new_key},
    )
    assert alive.status_code == 200
    assert alive.json()["valid"] is True

    # Unscoped conversion sweeps every remaining legacy key.
    rest = await client.post("/api/admin/keys/convert-legacy", json={}, headers=headers)
    assert rest.status_code == 200, rest.text
    assert rest.json()["count"] == 1

    listed = await client.get("/api/admin/keys", headers=headers)
    keys = listed.json()
    assert len(keys) == 2
    assert all(is_compact_key(key["key_string"]) for key in keys)

    # An unknown application scopes to nothing and 404s instead of sweeping.
    missing = await client.post(
        "/api/admin/keys/convert-legacy",
        json={"application_id": "app_doesnotexist"},
        headers=headers,
    )
    assert missing.status_code == 404
    again = await client.post("/api/admin/keys/convert-legacy", json={}, headers=headers)
    assert again.json()["count"] == 0
