"""AKASH AUTH Python client (VPS-grade security reference).

Implements:
- App + version verification
- Login with random client_nonce and Ed25519 signature verification
- Server-gated runtime variables (cannot open main page without server session)
- Continuous main-page heartbeat scanner (stops app if version changes or session/key revoked)

Install: pip install httpx cryptography
"""

from __future__ import annotations

import os
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

SUCCESS_REASONS = {"OK", "AUTH_OK"}


class AkashAuthError(Exception):
    def __init__(self, reason: str, status_code: int = 0) -> None:
        super().__init__(f"AKASH AUTH failed: {reason}")
        self.reason = reason
        self.status_code = status_code


@dataclass(frozen=True)
class AuthResult:
    session_token: str
    application_id: str
    app_id: str
    license_key_id: str
    device_id: str
    app_version: str
    heartbeat_interval_sec: int
    expires_at: str
    variables: dict[str, str]
    loader_link: str = ""

    @classmethod
    def from_response(cls, payload: dict[str, Any]) -> "AuthResult":
        return cls(
            session_token=str(payload["session_token"]),
            application_id=str(payload["application_id"]),
            app_id=str(payload.get("app_id", "")),
            license_key_id=str(payload["license_key_id"]),
            device_id=str(payload["device_id"]),
            app_version=str(payload.get("app_version", "")),
            heartbeat_interval_sec=int(payload.get("heartbeat_interval_sec", 30)),
            expires_at=str(payload["expires_at"]),
            variables=dict(payload.get("variables") or {}),
            loader_link=str(payload.get("loader_link") or ""),
        )


def verify_ed25519_proof(
    signing_public_key_hex: str,
    *,
    app_id: str,
    app_version: str,
    session_token: str,
    device_id: str,
    nonce: str,
    server_time: int,
    status: str,
    signature_hex: str,
    max_clock_skew_sec: int = 300,
) -> bool:
    if not signing_public_key_hex or not signature_hex:
        return False
    if abs(int(time.time()) - int(server_time)) > max_clock_skew_sec:
        return False
    message = f"{app_id}|{app_version}|{session_token}|{device_id}|{nonce}|{server_time}|{status}"
    try:
        pub = Ed25519PublicKey.from_public_bytes(bytes.fromhex(signing_public_key_hex))
        pub.verify(bytes.fromhex(signature_hex), message.encode("utf-8"))
        return True
    except (ValueError, InvalidSignature):
        return False


class AkashAuthClient:
    def __init__(
        self,
        api_url: str,
        app_id: str,
        app_version: str = "1.0.0",
        signing_public_key: str = "",
        app_secret: str | None = None,
        timeout: float = 10.0,
    ) -> None:
        self.api_url = api_url.rstrip("/")
        self.app_id = app_id
        self.app_version = app_version
        self.signing_public_key = signing_public_key
        self.app_secret = app_secret
        self.timeout = timeout

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        with httpx.Client(base_url=self.api_url, timeout=self.timeout) as client:
            response = client.post(path, json=payload)
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text
            raise AkashAuthError(str(detail), response.status_code)
        result = response.json()
        reason = str(result.get("reason", ""))
        if reason and reason not in SUCCESS_REASONS and "valid" not in result:
            raise AkashAuthError(reason, response.status_code)
        return result

    def _credential_fields(self) -> dict[str, Any]:
        fields: dict[str, Any] = {"app_id": self.app_id}
        if self.app_secret:
            fields["app_secret"] = self.app_secret
        return fields

    def _verify_proof(self, payload: dict[str, Any], *, expected_nonce: str, session_token: str, device_id: str, status: str) -> None:
        if payload.get("app_version") != self.app_version:
            raise AkashAuthError("OUTDATED_VERSION", 403)
        if payload.get("nonce") != expected_nonce:
            raise AkashAuthError("NONCE_MISMATCH", 403)
        if self.signing_public_key:
            ok = verify_ed25519_proof(
                self.signing_public_key,
                app_id=self.app_id,
                app_version=str(payload.get("app_version", "")),
                session_token=session_token,
                device_id=device_id,
                nonce=expected_nonce,
                server_time=int(payload.get("server_time", 0)),
                status=status,
                signature_hex=str(payload.get("signature", "")),
            )
            if not ok:
                raise AkashAuthError("INVALID_SERVER_SIGNATURE", 403)

    def verify_application(self) -> dict[str, Any]:
        payload = {**self._credential_fields(), "app_version": self.app_version}
        result = self._post("/api/sdk/apps/verify", payload)
        if not result.get("valid"):
            raise AkashAuthError(str(result.get("reason")), 403)
        return result

    def authenticate(
        self,
        key_string: str,
        username: str,
        device_id: str,
        platform: str = "python",
    ) -> AuthResult:
        nonce = secrets.token_hex(16)
        payload = {
            **self._credential_fields(),
            "key_string": key_string,
            "username": username,
            "device_id": device_id,
            "platform": platform,
            "app_version": self.app_version,
            "client_nonce": nonce,
        }
        result = self._post("/api/sdk/auth/login", payload)
        if result.get("reason") != "AUTH_OK":
            raise AkashAuthError(str(result.get("reason")), 403)
        self._verify_proof(
            result,
            expected_nonce=nonce,
            session_token=str(result["session_token"]),
            device_id=device_id,
            status="AUTH_OK",
        )
        return AuthResult.from_response(result)

    def heartbeat(self, session_token: str, device_id: str) -> dict[str, Any]:
        """Run a single main-page verification scan."""
        nonce = secrets.token_hex(16)
        payload = {
            **self._credential_fields(),
            "session_token": session_token,
            "device_id": device_id,
            "app_version": self.app_version,
            "client_nonce": nonce,
        }
        result = self._post("/api/sdk/auth/heartbeat", payload)
        if not result.get("valid"):
            raise AkashAuthError(str(result.get("reason", "HEARTBEAT_FAILED")), 403)
        self._verify_proof(
            result,
            expected_nonce=nonce,
            session_token=session_token,
            device_id=device_id,
            status="OK",
        )
        return result

    def start_main_page_scanner(
        self,
        auth: AuthResult,
        on_failure: Callable[[str], None],
    ) -> threading.Event:
        """Continuous background scanner for the main page. Calls on_failure(reason) and stops if tampered/outdated."""
        stop_event = threading.Event()
        interval = max(5, auth.heartbeat_interval_sec)

        def _loop() -> None:
            while not stop_event.wait(interval):
                try:
                    self.heartbeat(auth.session_token, auth.device_id)
                except Exception as exc:
                    reason = getattr(exc, "reason", str(exc))
                    on_failure(reason)
                    break

        thread = threading.Thread(target=_loop, daemon=True, name="akash-auth-scanner")
        thread.start()
        return stop_event


def main() -> None:
    client = AkashAuthClient(
        api_url=os.getenv("AKASH_API_URL", "http://localhost:8000"),
        app_id=os.environ["AKASH_APP_ID"],
        app_version=os.getenv("AKASH_APP_VERSION", "1.0.0"),
        signing_public_key=os.getenv("AKASH_SIGNING_PUBLIC_KEY", ""),
    )
    key = os.environ["AKASH_LICENSE_KEY"]
    device = os.getenv("AKASH_DEVICE_ID", "python-device-001")

    client.verify_application()
    auth = client.authenticate(key, "user@example.com", device)
    # Main page only opens after auth succeeds and server variables are received:
    print(f"Main page unlocked for v{auth.app_version}, vars={list(auth.variables.keys())}")
    stop = client.start_main_page_scanner(
        auth,
        on_failure=lambda reason: os._exit(1),
    )
    try:
        client.heartbeat(auth.session_token, auth.device_id)
        print("Initial main-page scan passed.")
    finally:
        stop.set()


if __name__ == "__main__":
    main()
