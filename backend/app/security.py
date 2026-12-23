"""Cryptographic primitives for AKASH AUTH.

APP_SECRET and PUBLIC_KEY are derived from APP_SECRET_MASTER_KEY and an app_id.
The master key never leaves the server and is never stored in the database.
"""

import base64
import hashlib
import hmac
import os
import re
import secrets
import string
import struct
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from jose import JWTError, jwt

from app.config import settings

_password_hasher = PasswordHasher()
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # legacy key alphabet
_KEY_PATTERN = re.compile(r"^AKSH-([A-HJ-NP-Z2-9]{4}-){3}[A-HJ-NP-Z2-9]{4}$")
_APP_ID_PATTERN = re.compile(r"^app_[0-9a-f]{24}$")

# Compact key format (v2.6.0): 8 lowercase hex characters, e.g. "ea8dab6a".
# 32 bits of entropy per key is only safe because probing is throttled
# server-side (app/keyguard.py) and every key is globally unique.
COMPACT_KEY_LENGTH = 8
_COMPACT_KEY_PATTERN = re.compile(r"^[0-9a-f]{8}$")
# The legacy dashed key ("AKSH-XXXX-XXXX-XXXX-XXXX", 80 bits) stays valid so
# every key issued before v2.6.0 keeps working with no client change.
_LEGACY_KEY_PATTERN = _KEY_PATTERN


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
        # Session-expiry window: the /auth/refresh endpoint accepts a token
        # whose access exp has passed as long as this claim is still in the
        # future, so a browser restart does not force a new password login.
        "sexp": int((now + timedelta(days=max(settings.refresh_window_days, 0))).timestamp()),
        "iss": "akash-auth",
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def create_reseller_token(subject: str) -> str:
    """Reseller session token.

    Same signing key and expiry as an admin token, plus a ``role`` claim.
    That claim is the boundary: ``require_reseller`` demands it and
    ``require_admin`` implicitly rejects it (the subject is a reseller id,
    which never resolves to an Admin row either way).
    """
    now = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "role": "reseller",
        "jti": secrets.token_urlsafe(18),
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
        "sexp": int((now + timedelta(days=max(settings.refresh_window_days, 0))).timestamp()),
        "iss": "akash-auth",
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_access_token_full(token: str, *, allow_expired: bool = False) -> dict | None:
    """Validate an access token and return every claim, or None if invalid.

    ``allow_expired=True`` skips only the ``exp`` check: it is used by the
    refresh endpoint, which still verifies the signature, the issuer, the
    ``sexp`` session window and the jti revocation list itself.
    """
    try:
        payload: dict = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=["HS256"],
            issuer="akash-auth",
            options={"verify_exp": not allow_expired},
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
    """Compact license key: 8 lowercase hex characters (e.g. ea8dab6a)."""
    return secrets.token_hex(COMPACT_KEY_LENGTH // 2)


def generate_reseller_password() -> str:
    """Auto-minted reseller password: 16 URL-safe chars (~95 bits)."""
    return secrets.token_urlsafe(10)


def generate_reseller_login_key() -> str:
    """Auto-minted reseller login key: RSL-XXXXXX-XXXXXX-XXXXXX."""
    return (
        f"RSL-{secrets.token_hex(3).upper()}"
        f"-{secrets.token_hex(3).upper()}"
        f"-{secrets.token_hex(3).upper()}"
    )


def normalize_reseller_login_key(key: str) -> str:
    return (key or "").strip().upper()


def hash_reseller_login_key(key: str) -> str:
    """Deterministic keyed HMAC-SHA256 for O(1) reseller login key lookup."""
    normalized = normalize_reseller_login_key(key)
    return hmac.new(
        settings.jwt_secret.encode("utf-8"),
        f"reseller-key:{normalized}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def reseller_key_preview(key: str) -> str:
    normalized = normalize_reseller_login_key(key)
    if len(normalized) <= 12:
        return normalized
    return f"{normalized[:8]}...{normalized[-4:]}"


def is_compact_key(key_string: str) -> bool:
    """True when the value is a compact 8-char hex key (case-insensitive)."""
    return bool(_COMPACT_KEY_PATTERN.fullmatch((key_string or "").strip().lower()))


def is_valid_key_format(key_string: str) -> bool:
    """Accepts the compact format and the legacy dashed format."""
    value = (key_string or "").strip()
    if _COMPACT_KEY_PATTERN.fullmatch(value.lower()):
        return True
    return bool(_LEGACY_KEY_PATTERN.fullmatch(value))


def normalize_key_string(key_string: str) -> str:
    """Canonical storage form: compact keys lowercase, legacy keys uppercase.

    Storing one canonical spelling keeps the unique index usable and makes a
    case-insensitive lookup a cheap second indexed probe instead of a scan.
    """
    value = (key_string or "").strip()
    if _COMPACT_KEY_PATTERN.fullmatch(value.lower()):
        return value.lower()
    return value.upper()


def is_valid_app_id_format(app_id: str) -> bool:
    return bool(_APP_ID_PATTERN.fullmatch(app_id))


def generate_session_token() -> str:
    return secrets.token_urlsafe(32)


# ---------------------------------------------------------------------------
# Login challenge: server-signed, single-use proof that the client talked to
# THIS server moments ago. A replayed login capture dies (nonce is spent), an
# offline-forged login dies (no master key -> no valid HMAC), and an expired
# challenge dies (TTL). The signature covers challenge + expiry so neither
# half can be swapped.
# ---------------------------------------------------------------------------

_CHALLENGE_TTL_SEC = 120


def sign_login_challenge(challenge: str, expires_at: int) -> str:
    key = settings.app_secret_master_key.encode("utf-8")
    message = f"{challenge}|{expires_at}".encode("utf-8")
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def verify_login_challenge(
    challenge: str | None,
    expires_at: int | None,
    signature: str | None,
) -> bool:
    if not challenge or not signature or expires_at is None:
        return False
    if expires_at < int(time.time()):
        return False
    expected = sign_login_challenge(challenge, expires_at)
    return hmac.compare_digest(expected, signature.strip().lower())


def new_login_challenge() -> tuple[str, int, str]:
    challenge = secrets.token_hex(16)
    expires_at = int(time.time()) + _CHALLENGE_TTL_SEC
    return challenge, expires_at, sign_login_challenge(challenge, expires_at)


# ---------------------------------------------------------------------------
# Admin second factor: TOTP (RFC 6238) with the seed encrypted at rest.
# ---------------------------------------------------------------------------

_TOTP_DIGITS = 6
_TOTP_PERIOD = 30


def generate_totp_secret() -> str:
    """20 random bytes in RFC 4648 base32 without padding - the standard seed."""
    return base64.b32encode(os.urandom(20)).decode("ascii").rstrip("=")


def _totp_hotp(secret: str, counter: int) -> str:
    padding = "=" * ((8 - len(secret) % 8) % 8)
    key = base64.b32decode(secret.upper() + padding, casefold=True)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(code % (10**_TOTP_DIGITS)).zfill(_TOTP_DIGITS)


def totp_code(secret: str, timestamp: float | None = None) -> str:
    """Current TOTP code for a base32 seed (used by tests and the CLI)."""
    now = time.time() if timestamp is None else timestamp
    return _totp_hotp(secret, int(now) // _TOTP_PERIOD)


def verify_totp(secret: str, code: str, window: int = 1) -> bool:
    """Constant-time TOTP check that tolerates +/- one 30-second step."""
    if not secret:
        return False
    candidate = (code or "").strip().replace(" ", "")
    if len(candidate) != _TOTP_DIGITS or not candidate.isdigit():
        return False
    counter = int(time.time()) // _TOTP_PERIOD
    for drift in range(-window, window + 1):
        if hmac.compare_digest(_totp_hotp(secret, counter + drift), candidate):
            return True
    return False


def totp_provisioning_uri(secret: str, email: str, issuer: str = "AKASH AUTH") -> str:
    """otpauth:// URI for Google Authenticator, Authy, 2FAS, and friends."""
    label = quote(f"{issuer}:{email}", safe="")
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer, safe='')}"
        f"&algorithm=SHA1&digits={_TOTP_DIGITS}&period={_TOTP_PERIOD}"
    )


def _wrap_key() -> bytes:
    """Dedicated wrapping key for admin secrets, derived from the master key."""
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=b"akash-auth/admin-2fa-wrap",
    ).derive(settings.app_secret_master_key.encode("utf-8"))


def encrypt_secret(plaintext: str) -> str:
    """AES-GCM encrypt a secret for storage; the DB never holds the raw seed."""
    nonce = os.urandom(12)
    blob = AESGCM(_wrap_key()).encrypt(nonce, plaintext.encode("utf-8"), None)
    return base64.urlsafe_b64encode(nonce + blob).decode("ascii")


def decrypt_secret(ciphertext: str) -> str:
    """Reverse encrypt_secret(). Raises ValueError when the blob is tampered."""
    raw = base64.urlsafe_b64decode(ciphertext.encode("ascii"))
    if len(raw) < 29:
        raise ValueError("encrypted secret is truncated")
    nonce, blob = raw[:12], raw[12:]
    return AESGCM(_wrap_key()).decrypt(nonce, blob, None).decode("utf-8")


def random_string(length: int = 32) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))
