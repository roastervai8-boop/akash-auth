"""v2.8.0: reseller accounts.

A reseller is a username/password account scoped to one application: the
admin picks the application and creates the username, the reseller signs in
on their own panel and mints keys for that application only. The tests here
walk the whole loop and then beat on the boundary — reseller tokens must
never reach the admin surface, admin tokens never reach the reseller
surface, and a tampered body must not aim a mint at someone else's app.
"""

from httpx import AsyncClient

from app.security import is_compact_key
from tests.conftest import admin_headers
from tests.test_api import create_app


def _challenge_body(challenge: dict) -> dict:
    """Map GET /api/auth/challenge onto the login body's field names."""
    return {
        "challenge": challenge["challenge"],
        "challenge_expires_at": challenge["expires_at"],
        "challenge_sig": challenge["challenge_sig"],
    }


async def _create_reseller(
    client: AsyncClient,
    headers: dict,
    app_id: str,
    username: str,
    password: str | None = None,
):
    body: dict = {"application_id": app_id, "username": username}
    if password is not None:
        body["password"] = password
    return await client.post("/api/admin/resellers", json=body, headers=headers)


async def _reseller_login(client: AsyncClient, username: str, password: str):
    challenge = await client.get("/api/auth/challenge")
    assert challenge.status_code == 200, challenge.text
    body = {"username": username, "password": password, **_challenge_body(challenge.json())}
    return await client.post("/api/reseller/login", json=body)


async def test_admin_creates_reseller_and_gets_password_once(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Reseller App")

    created = await _create_reseller(client, headers, app_id, "Seller.One")
    assert created.status_code == 201, created.text
    body = created.json()
    # Username is normalized to lowercase; a generated password comes back
    # exactly once, on this response only.
    assert body["username"] == "seller.one"
    assert body["application_app_id"] == app_id
    assert body["application_name"] == "Reseller App"
    assert body["password"] and len(body["password"]) >= 12
    assert body["key_count"] == 0
    assert body["is_active"] is True

    # Usernames are global: the same name cannot be reused on another app.
    duplicate = await _create_reseller(client, headers, app_id, "seller.one")
    assert duplicate.status_code == 409

    # Bad shapes are rejected by the schema, not stored.
    for bad_username in ("ab", "has space", "bad!name"):
        bad = await _create_reseller(client, headers, app_id, bad_username)
        assert bad.status_code == 422, bad_username

    # Unknown application → 404, nothing created.
    missing = await _create_reseller(client, headers, "app_nope", "ghost")
    assert missing.status_code == 404

    # Listing is scoped by application and never leaks the password again.
    listed = await client.get(f"/api/admin/resellers?application_id={app_id}", headers=headers)
    assert listed.status_code == 200
    rows = listed.json()
    assert [row["username"] for row in rows] == ["seller.one"]
    assert all(row.get("password") is None for row in rows)


async def test_reseller_login_and_scoped_key_minting(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Mint App")
    await _create_reseller(client, headers, app_id, "mintseller", "SellerPass123!")

    # No challenge → rejected before the password is ever checked.
    nochallenge = await client.post(
        "/api/reseller/login", json={"username": "mintseller", "password": "SellerPass123!"}
    )
    assert nochallenge.status_code == 401

    # Wrong password behind a fresh challenge → generic 401.
    wrong = await _reseller_login(client, "mintseller", "wrong-password-x")
    assert wrong.status_code == 401

    ok = await _reseller_login(client, "mintseller", "SellerPass123!")
    assert ok.status_code == 200, ok.text
    auth = {"Authorization": f"Bearer {ok.json()['access_token']}"}

    # The session is bound to the right application.
    me = await client.get("/api/reseller/me", headers=auth)
    assert me.status_code == 200, me.text
    session = me.json()
    assert session["username"] == "mintseller"
    assert session["application"]["app_id"] == app_id
    assert session["total_keys"] == 0

    # Mint three keys: the application comes from the reseller row.
    mint = await client.post(
        "/api/reseller/keys",
        json={"count": 3, "duration": "30d", "device_limit": 1, "label_prefix": "cust"},
        headers=auth,
    )
    assert mint.status_code == 201, mint.text
    minted = mint.json()
    assert minted["count"] == 3
    assert all(is_compact_key(key["key_string"]) for key in minted["keys"])
    assert all(key["label"] == f"cust-{index + 1}" for index, key in enumerate(minted["keys"]))

    # The admin sees the same keys, attributed to the reseller.
    admin_keys = await client.get(f"/api/admin/keys?application_id={app_id}", headers=headers)
    assert len(admin_keys.json()) == 3
    resellers = (
        await client.get(f"/api/admin/resellers?application_id={app_id}", headers=headers)
    ).json()
    assert resellers[0]["key_count"] == 3

    # The reseller's own list shows exactly what they minted.
    mine = await client.get("/api/reseller/keys", headers=auth)
    assert mine.status_code == 200
    assert len(mine.json()) == 3

    # Admin drill-down: /admin/keys?reseller_id= returns only their keys.
    resellers = (
        await client.get(f"/api/admin/resellers?application_id={app_id}", headers=headers)
    ).json()
    theirs = await client.get(
        f"/api/admin/keys?reseller_id={resellers[0]['id']}", headers=headers
    )
    assert theirs.status_code == 200
    assert len(theirs.json()) == 3
    # A malformed reseller id answers an empty list, not a 500.
    bad = await client.get("/api/admin/keys?reseller_id=not-a-uuid", headers=headers)
    assert bad.status_code == 200
    assert bad.json() == []
    # Without the filter the app's full stock (admin-made + reseller-made) shows.
    everything = await client.get(f"/api/admin/keys?application_id={app_id}", headers=headers)
    assert len(everything.json()) == 3

    # Stats move after the mint.
    after = (await client.get("/api/reseller/me", headers=auth)).json()
    assert after["total_keys"] == 3
    assert after["active_keys"] == 3


async def test_reseller_tokens_cannot_cross_the_boundary(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Sealed App")
    await _create_reseller(client, headers, app_id, "sealed", "SealedPass123!")
    ok = await _reseller_login(client, "sealed", "SealedPass123!")
    assert ok.status_code == 200, ok.text
    auth = {"Authorization": f"Bearer {ok.json()['access_token']}"}

    # Reseller token on admin endpoints → 401, every time.
    for path in (
        "/api/admin/applications",
        "/api/admin/keys",
        "/api/admin/resellers",
        "/api/admin/audit-logs",
    ):
        response = await client.get(path, headers=auth)
        assert response.status_code == 401, path

    # A mint aimed at an ungranted application is rejected outright. The
    # grant table, not the request body, decides what the reseller may sell.
    other_app = await create_app(client, headers, "Someone Else")
    mint = await client.post(
        "/api/reseller/keys",
        json={"count": 1, "application_id": other_app},
        headers=auth,
    )
    assert mint.status_code == 403, mint.text

    # A mint without an explicit application_id lands in the primary app.
    mint = await client.post("/api/reseller/keys", json={"count": 1}, headers=auth)
    assert mint.status_code == 201, mint.text
    mine = (await client.get("/api/reseller/keys", headers=auth)).json()
    assert len(mine) == 1
    assert mine[0]["application_app_id"] == app_id

    # Admin token on reseller endpoints → 401 too.
    assert (await client.get("/api/reseller/me", headers=headers)).status_code == 401
    assert (
        await client.post("/api/reseller/keys", json={"count": 1}, headers=headers)
    ).status_code == 401

    # A forged token signed with the wrong key dies at decode time.
    forged = {
        "Authorization": "Bearer "
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        "eyJzdWIiOiJmYWtlIiwicm9sZSI6InJlc2VsbGVyIiwiaXNzIjoiYWthc2gtYXV0aCJ9."
        "not-a-signature"
    }
    assert (await client.get("/api/reseller/me", headers=forged)).status_code == 401


async def test_reseller_deactivate_reset_and_delete(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Lifecycle App")
    created = (await _create_reseller(client, headers, app_id, "lifecycle")).json()
    reseller_id = created["id"]

    first = await _reseller_login(client, "lifecycle", created["password"])
    assert first.status_code == 200, first.text
    auth = {"Authorization": f"Bearer {first.json()['access_token']}"}
    assert (await client.get("/api/reseller/me", headers=auth)).status_code == 200

    # Deactivation kills the live token on its next use, not at expiry.
    disabled = await client.patch(
        f"/api/admin/resellers/{reseller_id}", json={"is_active": False}, headers=headers
    )
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["is_active"] is False
    assert (await client.get("/api/reseller/me", headers=auth)).status_code == 401
    blocked = await _reseller_login(client, "lifecycle", created["password"])
    assert blocked.status_code == 401

    # Password reset returns the new password once; the old one is dead.
    reset = await client.patch(
        f"/api/admin/resellers/{reseller_id}",
        json={"is_active": True, "password": "FreshPass456!"},
        headers=headers,
    )
    assert reset.status_code == 200, reset.text
    assert reset.json()["password"] == "FreshPass456!"
    old_dead = await _reseller_login(client, "lifecycle", created["password"])
    assert old_dead.status_code == 401
    fresh = await _reseller_login(client, "lifecycle", "FreshPass456!")
    assert fresh.status_code == 200, fresh.text

    # reset_password=True mints a server-generated password (the panel's
    # "Reset PW" button) and returns it exactly once.
    reseat = await client.patch(
        f"/api/admin/resellers/{reseller_id}",
        json={"reset_password": True},
        headers=headers,
    )
    assert reseat.status_code == 200, reseat.text
    minted_pw = reseat.json()["password"]
    assert minted_pw and len(minted_pw) >= 12
    assert minted_pw != "FreshPass456!"
    assert (
        await _reseller_login(client, "lifecycle", "FreshPass456!")
    ).status_code == 401
    assert (
        await _reseller_login(client, "lifecycle", minted_pw)
    ).status_code == 200

    # Delete: the account is gone, its minted keys survive for the buyer.
    mint = await client.post(
        "/api/reseller/keys",
        json={"count": 2},
        headers={"Authorization": f"Bearer {fresh.json()['access_token']}"},
    )
    assert mint.status_code == 201, mint.text
    deleted = await client.delete(
        f"/api/admin/resellers/{reseller_id}", headers=headers
    )
    assert deleted.status_code == 200, deleted.text
    gone = await _reseller_login(client, "lifecycle", "FreshPass456!")
    assert gone.status_code == 401

    admin_keys = await client.get(f"/api/admin/keys?application_id={app_id}", headers=headers)
    assert len(admin_keys.json()) == 2

    # Unknown ids answer 404, not 500.
    assert (
        await client.patch(
            "/api/admin/resellers/not-a-uuid", json={"is_active": False}, headers=headers
        )
    ).status_code == 404
    assert (
        await client.delete("/api/admin/resellers/not-a-uuid", headers=headers)
    ).status_code == 404


async def _reseller_key_login(client: AsyncClient, key: str, device_id: str | None = None):
    challenge = await client.get("/api/auth/challenge")
    assert challenge.status_code == 200, challenge.text
    body: dict = {"key": key, **_challenge_body(challenge.json())}
    if device_id is not None:
        body["device_id"] = device_id
    return await client.post("/api/reseller/login", json=body)


async def test_reseller_key_login_single_device_lock_and_quota(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Key Login App")

    # Admin creates a reseller without typing a username, with max_keys=2.
    created_resp = await client.post(
        "/api/admin/resellers",
        json={"application_id": app_id, "max_keys": 2},
        headers=headers,
    )
    assert created_resp.status_code == 201, created_resp.text
    created = created_resp.json()
    login_key = created["login_key"]
    assert login_key and login_key.startswith("RSL-")
    assert created["max_keys"] == 2
    assert created["device_locked"] is False

    # First PC logs in with the key and binds device-pc-1.
    pc1 = await _reseller_key_login(client, login_key, device_id="device-pc-1")
    assert pc1.status_code == 200, pc1.text
    auth1 = {"Authorization": f"Bearer {pc1.json()['access_token']}"}

    # Second PC is blocked with 403.
    pc2 = await _reseller_key_login(client, login_key, device_id="device-pc-2")
    assert pc2.status_code == 403

    # Same PC can still log in.
    pc1_again = await _reseller_key_login(client, login_key, device_id="device-pc-1")
    assert pc1_again.status_code == 200

    # Reseller can mint up to max_keys (2), but 3rd is rejected.
    mint_two = await client.post("/api/reseller/keys", json={"count": 2}, headers=auth1)
    assert mint_two.status_code == 201, mint_two.text
    mint_over = await client.post("/api/reseller/keys", json={"count": 1}, headers=auth1)
    assert mint_over.status_code == 403

    # Admin resets device lock -> PC 2 can now bind and log in.
    unlock = await client.patch(
        f"/api/admin/resellers/{created['id']}",
        json={"reset_device": True},
        headers=headers,
    )
    assert unlock.status_code == 200, unlock.text
    assert unlock.json()["device_locked"] is False

    pc2_ok = await _reseller_key_login(client, login_key, device_id="device-pc-2")
    assert pc2_ok.status_code == 200, pc2_ok.text
