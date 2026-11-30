"""AKASH AUTH Python client.

Server-side reference implementation of akash-auth/v1.
Install: pip install httpx
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import httpx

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
    license_key_id: str
    device_id: str
    expires_at: str

    @classmethod
    def from_response(cls, payload: dict[str, Any]) -> "AuthResult":
        return cls(
            session_token=str(payload["session_token"]),
            application_id=str(payload["application_id"]),
            license_key_id=str(payload["license_key_id"]),
            device_id=str(payload["device_id"]),
            expires_at=str(payload["expires_at"]),
        )


class AkashAuthClient:
    def __init__(
        self,
        api_url: str,
        app_id: str,
        app_secret: str | None = None,
        timeout: float = 10.0,
    ) -> None:
        self.api_url = api_url.rstrip("/")
        self.app_id = app_id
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

    def _credential_fields(self) -> dict[str, str | None]:
        return {"app_id": self.app_id, "app_secret": self.app_secret}

    def verify_application(self) -> dict[str, Any]:
        return self._post("/api/sdk/apps/verify", self._credential_fields())

    def verify_license(
        self,
        key_string: str,
        device_id: str,
        platform: str = "python",
        app_version: str = "1.0.0",
    ) -> dict[str, Any]:
        payload = {
            **self._credential_fields(),
            "key_string": key_string,
            "device_id": device_id,
            "platform": platform,
            "app_version": app_version,
        }
        result = self._post("/api/sdk/licenses/verify", payload)
        if not result.get("valid"):
            raise AkashAuthError(str(result.get("reason")), 403)
        return result

    def license_status(self, key_string: str) -> dict[str, Any]:
        payload = {**self._credential_fields(), "key_string": key_string}
        return self._post("/api/sdk/licenses/status", payload)

    def authenticate(
        self,
        key_string: str,
        username: str,
        device_id: str,
        platform: str = "python",
        app_version: str = "1.0.0",
    ) -> AuthResult:
        payload = {
            **self._credential_fields(),
            "key_string": key_string,
            "username": username,
            "device_id": device_id,
            "platform": platform,
            "app_version": app_version,
        }
        result = self._post("/api/sdk/auth/login", payload)
        if result.get("reason") != "AUTH_OK":
            raise AkashAuthError(str(result.get("reason")), 403)
        return AuthResult.from_response(result)

    def validate_session(self, session_token: str) -> dict[str, Any]:
        result = self._post("/api/sdk/auth/validate", {"session_token": session_token})
        if not result.get("valid"):
            raise AkashAuthError(str(result.get("reason")), 403)
        return result

    def validate_device(self, session_token: str, device_id: str) -> dict[str, Any]:
        result = self._post(
            "/api/sdk/devices/validate",
            {"session_token": session_token, "device_id": device_id},
        )
        if not result.get("valid"):
            raise AkashAuthError(str(result.get("reason")), 403)
        return result


def main() -> None:
    client = AkashAuthClient(
        api_url=os.getenv("AKASH_API_URL", "http://localhost:8000"),
        app_id=os.environ["AKASH_APP_ID"],
        app_secret=os.getenv("AKASH_APP_SECRET"),
    )
    key = os.environ["AKASH_LICENSE_KEY"]
    device = os.getenv("AKASH_DEVICE_ID", "python-device-001")

    client.verify_application()
    client.verify_license(key, device)
    auth = client.authenticate(key, "user@example.com", device)
    client.validate_session(auth.session_token)
    client.validate_device(auth.session_token, device)
    print(f"Authenticated application {auth.application_id}")


if __name__ == "__main__":
    main()
