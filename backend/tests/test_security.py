"""Unit tests for cryptographic helpers."""

from app.security import (
    constant_time_equals,
    create_access_token,
    decode_access_token,
    derive_app_secret,
    derive_product_id,
    derive_public_key,
    generate_app_id,
    generate_key_string,
    hash_password,
    hash_token,
    is_valid_app_id_format,
    is_valid_key_format,
    verify_app_secret,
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
