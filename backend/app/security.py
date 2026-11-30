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
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
        "iss": "akash-auth",
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> str | None:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=["HS256"],
            issuer="akash-auth",
        )
    except JWTError:
        return None
    subject = payload.get("sub")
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
