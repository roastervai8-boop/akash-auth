"""Signed-decision tests: every SDK decision endpoint carries a verifiable Ed25519 proof."""

from httpx import AsyncClient

from app.security import (
    build_decision_message,
    derive_signing_public_key_hex,
    verify_auth_signature,
)
from tests.conftest import admin_headers
from tests.test_api import create_app, create_key


def _verify_decision(
    pub_hex: str,
    *,
    app_id: str,
    app_version: str | None,
    subject: str,
    device_id: str,
    nonce: str | None,
    server_time: int,
    valid: bool,
    reason: str,
    signature: str | None,
) -> bool:
    message = build_decision_message(
        app_id=app_id,
        app_version=app_version,
        subject=subject,
        device_id=device_id,
        nonce=nonce,
        server_time=server_time,
        status=f"{int(valid)}:{reason}",
    )
    return bool(signature) and verify_auth_signature(pub_hex, message, signature or "")


async def test_app_verify_decision_is_signed(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Signed Decision App")
    pub = derive_signing_public_key_hex(app_id)

    ok = await client.post(
        "/api/sdk/apps/verify",
        json={"app_id": app_id, "app_version": "1.0.0", "client_nonce": "dec-nonce-1"},
    )
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["valid"] is True
    assert body["nonce"] == "dec-nonce-1"
    assert body["signature"]
    assert _verify_decision(
        pub,
        app_id=app_id,
        app_version="1.0.0",
        subject="",
        device_id="",
        nonce="dec-nonce-1",
        server_time=body["server_time"],
        valid=True,
        reason=body["reason"],
        signature=body["signature"],
    )

    # Tampering with any bound field invalidates the proof.
    assert not _verify_decision(
        pub,
        app_id=app_id,
        app_version="1.0.1",  # flipped version
        subject="",
        device_id="",
        nonce="dec-nonce-1",
        server_time=body["server_time"],
        valid=True,
        reason=body["reason"],
        signature=body["signature"],
    )

    # A failure decision is signed too, so clients can trust rejections as well.
    bad = await client.post(
        "/api/sdk/apps/verify",
        json={"app_id": "app_ffffffffffffffffffffffff", "client_nonce": "dec-nonce-2"},
    )
    bad_body = bad.json()
    assert bad_body["valid"] is False
    assert bad_body["signature"]
    unknown_pub = derive_signing_public_key_hex("app_ffffffffffffffffffffffff")
    assert _verify_decision(
        unknown_pub,
        app_id="app_ffffffffffffffffffffffff",
        app_version=None,
        subject="",
        device_id="",
        nonce="dec-nonce-2",
        server_time=bad_body["server_time"],
        valid=False,
        reason=bad_body["reason"],
        signature=bad_body["signature"],
    )


async def test_license_decisions_are_signed(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Signed License App")
    key = await create_key(client, headers, app_id, "lifetime")
    pub = derive_signing_public_key_hex(app_id)

    verify = await client.post(
        "/api/sdk/licenses/verify",
        json={
            "app_id": app_id,
            "key_string": key["key_string"],
            "device_id": "sign-dev-1",
            "platform": "python",
            "app_version": "1.0.0",
            "client_nonce": "lic-nonce-1",
        },
    )
    assert verify.status_code == 200, verify.text
    body = verify.json()
    assert body["valid"] is True
    assert body["nonce"] == "lic-nonce-1"
    assert _verify_decision(
        pub,
        app_id=app_id,
        app_version="1.0.0",
        subject=key["key_string"],
        device_id="sign-dev-1",
        nonce="lic-nonce-1",
        server_time=body["server_time"],
        valid=True,
        reason=body["reason"],
        signature=body["signature"],
    )
    # Wrong subject (another key) must not verify against this proof.
    assert not _verify_decision(
        pub,
        app_id=app_id,
        app_version="1.0.0",
        subject="AKSH-AAAA-BBBB-CCCC-DDDD",
        device_id="sign-dev-1",
        nonce="lic-nonce-1",
        server_time=body["server_time"],
        valid=True,
        reason=body["reason"],
        signature=body["signature"],
    )

    status = await client.post(
        "/api/sdk/licenses/status",
        json={
            "app_id": app_id,
            "key_string": key["key_string"],
            "client_nonce": "lic-nonce-2",
        },
    )
    assert status.status_code == 200, status.text
    sbody = status.json()
    assert sbody["valid"] is True
    assert _verify_decision(
        pub,
        app_id=app_id,
        app_version=None,
        subject=key["key_string"],
        device_id="",
        nonce="lic-nonce-2",
        server_time=sbody["server_time"],
        valid=True,
        reason=sbody["reason"],
        signature=sbody["signature"],
    )

    # Rejected key decision is signed with valid=0 so clients can trust it.
    rejected = await client.post(
        "/api/sdk/licenses/verify",
        json={
            "app_id": app_id,
            "key_string": "AKSH-AAAA-BBBB-CCCC-DDDD",
            "client_nonce": "lic-nonce-3",
        },
    )
    rbody = rejected.json()
    assert rbody["valid"] is False
    assert rbody["signature"]
    assert not _verify_decision(
        pub,
        app_id=app_id,
        app_version=None,
        subject="AKSH-AAAA-BBBB-CCCC-DDDD",
        device_id="",
        nonce="lic-nonce-3",
        server_time=rbody["server_time"],
        valid=True,  # attacker flipping valid to true breaks the proof
        reason=rbody["reason"],
        signature=rbody["signature"],
    )


async def test_device_validate_decision_is_signed(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Signed Device App")
    key = await create_key(client, headers, app_id, "lifetime")
    pub = derive_signing_public_key_hex(app_id)

    login = await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key["key_string"],
            "username": "sign-user",
            "device_id": "sign-dev-1",
            "platform": "python",
            "app_version": "1.0.0",
            "client_nonce": "dev-login-1",
        },
    )
    assert login.status_code == 200, login.text
    token = login.json()["session_token"]

    validate = await client.post(
        "/api/sdk/devices/validate",
        json={
            "app_id": app_id,
            "session_token": token,
            "device_id": "sign-dev-1",
            "app_version": "1.0.0",
            "client_nonce": "dev-nonce-1",
        },
    )
    assert validate.status_code == 200, validate.text
    body = validate.json()
    assert body["valid"] is True
    assert body["nonce"] == "dev-nonce-1"
    assert _verify_decision(
        pub,
        app_id=app_id,
        app_version="1.0.0",
        subject=token,
        device_id="sign-dev-1",
        nonce="dev-nonce-1",
        server_time=body["server_time"],
        valid=True,
        reason=body["reason"],
        signature=body["signature"],
    )
    # Binding the wrong session token invalidates the proof.
    assert not _verify_decision(
        pub,
        app_id=app_id,
        app_version="1.0.0",
        subject="forged-session-token",
        device_id="sign-dev-1",
        nonce="dev-nonce-1",
        server_time=body["server_time"],
        valid=True,
        reason=body["reason"],
        signature=body["signature"],
    )

    # Invalid session: still signed, with valid=0.
    dead = await client.post(
        "/api/sdk/devices/validate",
        json={
            "app_id": app_id,
            "session_token": "not-a-real-session",
            "device_id": "sign-dev-1",
            "client_nonce": "dev-nonce-2",
        },
    )
    dbody = dead.json()
    assert dbody["valid"] is False
    assert dbody["signature"]
    assert _verify_decision(
        pub,
        app_id=app_id,
        app_version=None,
        subject="not-a-real-session",
        device_id="sign-dev-1",
        nonce="dev-nonce-2",
        server_time=dbody["server_time"],
        valid=False,
        reason=dbody["reason"],
        signature=dbody["signature"],
    )


async def test_decision_manifest_documents_signed_contract(client: AsyncClient) -> None:
    res = await client.get("/api/integration/manifest")
    assert res.status_code == 200
    body = res.json()
    assert body["version"] == "1.4.0"
    anti = body["anti_tamper"]
    assert "signed_decisions" in anti
    assert "client_side_hardening" in anti
    assert "license_key_format" in anti
    assert "ea8dab6a" in anti["license_key_format"]
    assert "/api/sdk/licenses/verify" in anti["signed_decisions"]
    # The four decision endpoints all advertise signature fields.
    for name in ("verify_application", "verify_license", "license_status", "device_validation"):
        entry = next(e for e in body["endpoints"] if e["name"] == name)
        assert "signature" in entry["response"], name
        assert "server_time" in entry["response"], name
