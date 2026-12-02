"""Cryptographic primitives for AKASH AUTH.

APP_SECRET and PUBLIC_KEY are derived from APP_SECRET_MASTER_KEY and an app_id.
The master key never leaves the server and is never stored in the database.
"""

import hashlib
import hmac
import re
import secrets
import string
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from jose import JWTError, jwt

from app.config import settings

_password_hasher = PasswordHasher()
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_KEY_PATTERN = re.compile(r"^AKSH-([A-HJ-NP-Z2-9]{4}-){3}[A-HJ-NP-Z2-9]{4}$")
_APP_ID_PATTERN = re.compile(r"^app_[0-9a-f]{24}$")


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def create_access_token(subject: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        # jti lets logout revoke this exact token before its natural expiry.
        "jti": secrets.token_urlsafe(18),
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
        "iss": "akash-auth",
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_access_token_full(token: str) -> dict | None:
    """Validate an access token and return every claim, or None if invalid."""
    try:
        payload: dict = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=["HS256"],
            issuer="akash-auth",
        )
    except JWTError:
        return None
    return payload


def decode_access_token(token: str) -> str | None:
    claims = decode_access_token_full(token)
    if claims is None:
        return None
    subject = claims.get("sub")
    return subject if isinstance(subject, str) else None


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def constant_time_equals(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def _derive(label: str, app_id: str) -> str:
    message = f"akash-auth/{label}/{app_id}".encode("utf-8")
    return hmac.new(
        settings.app_secret_master_key.encode("utf-8"), message, hashlib.sha256
    ).hexdigest()


def derive_app_secret(app_id: str) -> str:
    return _derive("app-secret", app_id)


def derive_public_key(app_id: str) -> str:
    return _derive("public-key", app_id)


def derive_product_id(app_id: str) -> str:
    return f"prod_{derive_public_key(app_id)[:24]}"


def verify_app_secret(app_id: str, secret: str) -> bool:
    return constant_time_equals(derive_app_secret(app_id), secret)


def derive_signing_private_key(app_id: str) -> Ed25519PrivateKey:
    """Derive a deterministic Ed25519 signing key per app from APP_SECRET_MASTER_KEY."""
    seed = hmac.new(
        settings.app_secret_master_key.encode("utf-8"),
        f"akash-auth/ed25519/{app_id}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return Ed25519PrivateKey.from_private_bytes(seed)


def derive_signing_public_key_hex(app_id: str) -> str:
    """Return the 32-byte raw Ed25519 public key as 64 lowercase hex characters."""
    pub = derive_signing_private_key(app_id).public_key()
    return pub.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    ).hex()


def build_auth_signature_message(
    *,
    app_id: str,
    app_version: str,
    session_token: str,
    device_id: str,
    nonce: str,
    server_time: int,
    status: str,
) -> str:
    return f"{app_id}|{app_version}|{session_token}|{device_id}|{nonce}|{server_time}|{status}"


def build_decision_message(
    *,
    app_id: str,
    app_version: str | None,
    subject: str | None,
    device_id: str | None,
    nonce: str | None,
    server_time: int,
    status: str,
) -> str:
    """Canonical message for signed SDK decisions (app/license/status/device).

    Same pipe format as the auth message so clients implement one verifier.
    subject is the license key, session token, or empty string depending on
    the endpoint; status is f"{int(valid)}:{reason}".
    """
    return (
        f"{app_id}|{app_version or ''}|{subject or ''}|{device_id or ''}|"
        f"{nonce or ''}|{server_time}|{status}"
    )


def sign_auth_payload(app_id: str, message: str) -> str:
    """Sign a canonical auth proof string with the app's Ed25519 private key."""
    signature = derive_signing_private_key(app_id).sign(message.encode("utf-8"))
    return signature.hex()


def verify_auth_signature(signing_public_key_hex: str, message: str, signature_hex: str) -> bool:
    """Verify an Ed25519 hex signature using the app's 32-byte hex public key."""
    try:
        pub = Ed25519PublicKey.from_public_bytes(bytes.fromhex(signing_public_key_hex))
        pub.verify(bytes.fromhex(signature_hex), message.encode("utf-8"))
        return True
    except (ValueError, InvalidSignature):
        return False


def generate_app_id() -> str:
    return f"app_{secrets.token_hex(12)}"


def generate_key_string() -> str:
    groups = ["".join(secrets.choice(_ALPHABET) for _ in range(4)) for _ in range(4)]
    return "AKSH-" + "-".join(groups)


def is_valid_key_format(key_string: str) -> bool:
    return bool(_KEY_PATTERN.fullmatch(key_string))


def is_valid_app_id_format(app_id: str) -> bool:
    return bool(_APP_ID_PATTERN.fullmatch(app_id))


def generate_session_token() -> str:
    return secrets.token_urlsafe(32)


def random_string(length: int = 32) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))
