"""One-off: delete the leftover 'panel' application on production (owner-approved).

Reuses the login helpers from scripts/prod_killswitch_check.py so no credential
is typed or stored here. Deleted row set: the application, its key, its devices,
its sessions and its variables - the normal admin delete path.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "scripts")]

import httpx  # noqa: E402
import prod_killswitch_check as check  # noqa: E402

APP_ID = "app_fbf5fc2436a7972a7a009ea8"
KEY_STRING = "00000000"  # replaced below with the real key of the app being removed

with httpx.Client(base_url=check.API, timeout=90.0) as http:
    check.login(http)
    before = http.get("/api/admin/applications", headers=check.ADMIN).json()
    print("before:", [(a["app_id"], a["name"], a["key_count"]) for a in before])
    keys_before = http.get(
        "/api/admin/keys", headers=check.ADMIN, params={"application_id": APP_ID}
    ).json()
    if keys_before:
        KEY_STRING = keys_before[0]["key_string"]
    print("key under test:", KEY_STRING[:2] + "***")
    deleted = http.delete(f"/api/admin/applications/{APP_ID}", headers=check.ADMIN)
    print("delete:", deleted.status_code, deleted.text[:200])
    after = http.get("/api/admin/applications", headers=check.ADMIN).json()
    print("after applications:", [(a["app_id"], a["name"]) for a in after])
    keys = http.get("/api/admin/keys", headers=check.ADMIN).json()
    print("after keys:", len(keys))
    resellers = http.get("/api/admin/resellers", headers=check.ADMIN).json()
    print("after resellers:", len(resellers))
    # The old key must no longer authenticate.
    if before:
        probe = http.post(
            "/api/sdk/auth/login",
            json={
                "app_id": APP_ID,
                "key_string": KEY_STRING,
                "device_id": "PURGE-PROBE",
                "platform": "python",
                "app_version": "1.0.0",
                "client_nonce": "purge-probe-nonce",
            },
        )
        print("sdk login on deleted app:", probe.status_code, probe.json().get("detail"))
    health = http.get("/api/health")
    print("health:", health.json())
