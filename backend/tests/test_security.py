"""Unit tests for cryptographic helpers."""

from app.security import (
    build_auth_signature_message,
    constant_time_equals,
    create_access_token,
    decode_access_token,
    derive_app_secret,
    derive_product_id,
    derive_public_key,
    derive_signing_public_key_hex,
    generate_app_id,
    generate_key_string,
    hash_password,
    hash_token,
    is_compact_key,
    is_valid_app_id_format,
    is_valid_key_format,
    normalize_key_string,
    sign_auth_payload,
    verify_app_secret,
    verify_auth_signature,
    verify_password,
)


def test_credentials_are_deterministic_and_app_scoped() -> None:
    app_id = generate_app_id()
    assert is_valid_app_id_format(app_id)
    assert derive_app_secret(app_id) == derive_app_secret(app_id)
    assert derive_public_key(app_id) == derive_public_key(app_id)
    assert derive_app_secret(app_id) != derive_app_secret(generate_app_id())
    assert derive_product_id(app_id).startswith("prod_")
    assert verify_app_secret(app_id, derive_app_secret(app_id))
    assert not verify_app_secret(app_id, "wrong-secret")


def test_key_generation_format() -> None:
    key = generate_key_string()
    assert is_valid_key_format(key)
    assert key != generate_key_string()
    assert not is_valid_key_format("AKSH-IIII-IIII-IIII-IIII")
    assert not is_valid_key_format("AKSH-0000-0000-0000-0000")


def test_compact_key_format() -> None:
    """v2.6.0: keys are 8 lowercase hex chars (e.g. ea8dab6a)."""
    key = generate_key_string()
    assert len(key) == 8
    assert is_compact_key(key)
    assert key == key.lower()
    assert all(char in "0123456789abcdef" for char in key)

    # Legacy dashed keys are still accepted, so old clients keep working.
    assert is_valid_key_format("AKSH-ABCD-EFGH-JKMN-PQR2")
    assert not is_compact_key("AKSH-ABCD-EFGH-JKMN-PQR2")
    assert not is_valid_key_format("ea8dab6")
    assert not is_valid_key_format("ea8dab6az")
    assert not is_valid_key_format("zzzzzzzz")

    # One canonical spelling per key, whatever case the admin typed.
    assert normalize_key_string("EA8DAB6A") == "ea8dab6a"
    assert normalize_key_string("  ea8dab6a ") == "ea8dab6a"
    assert normalize_key_string("aksh-abcd-efgh-jkmn-pqr2") == "AKSH-ABCD-EFGH-JKMN-PQR2"


def test_password_hashing_and_tokens() -> None:
    hashed = hash_password("correct horse battery staple")
    assert verify_password("correct horse battery staple", hashed)
    assert not verify_password("wrong password", hashed)
    token = create_access_token("subject-123")
    assert decode_access_token(token) == "subject-123"
    assert decode_access_token("not-a-token") is None
    assert hash_token(token) != token
    assert constant_time_equals("abc", "abc")
    assert not constant_time_equals("abc", "abd")


def test_ed25519_signing_and_tamper_detection() -> None:
    app_id = generate_app_id()
    pub_hex = derive_signing_public_key_hex(app_id)
    assert len(pub_hex) == 64
    msg = build_auth_signature_message(
        app_id=app_id,
        app_version="1.0.0",
        session_token="tok-123",
        device_id="dev-1",
        nonce="nonce-abc",
        server_time=1700000000,
        status="AUTH_OK",
    )
    sig = sign_auth_payload(app_id, msg)
    assert verify_auth_signature(pub_hex, msg, sig)
    assert not verify_auth_signature(pub_hex, msg.replace("1.0.0", "1.0.1"), sig)
    other_pub = derive_signing_public_key_hex(generate_app_id())
    assert not verify_auth_signature(other_pub, msg, sig)
