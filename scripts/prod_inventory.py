"""Read-only production inventory: what a reset-data purge would remove.

    backend\\.venv\\Scripts\\python.exe scripts\\prod_inventory.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))

import httpx  # noqa: E402
from bootstrap_admin import BAKED_ADMIN_EMAIL, BAKED_ADMIN_PASSWORD  # noqa: E402

API = os.environ.get("AKASH_API_URL", "https://akash-auth-api.onrender.com").rstrip("/")
EMAIL = os.environ.get("AKASH_ADMIN_EMAIL", BAKED_ADMIN_EMAIL)
PASSWORD = os.environ.get("AKASH_ADMIN_PASSWORD", BAKED_ADMIN_PASSWORD)


def main() -> int:
    with httpx.Client(base_url=API, timeout=90.0) as http:
        challenge = http.get("/api/auth/challenge").json()
        token = http.post(
            "/api/auth/login",
            json={
                "email": EMAIL,
                "password": PASSWORD,
                "challenge": challenge["challenge"],
                "challenge_expires_at": challenge["expires_at"],
                "challenge_sig": challenge["challenge_sig"],
            },
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        apps = http.get("/api/admin/applications", headers=headers).json()
        print(f"applications: {len(apps)}")
        for app in apps:
            print(f"  {app['app_id']}  {app['name']!r}  v{app['version']}  "
                  f"keys={app['key_count']} active={app['active_key_count']} "
                  f"sessions={app['active_session_count']} devices={app['device_count']} "
                  f"active_flag={app['is_active']} created={app['created_at']}")

        keys = http.get("/api/admin/keys", headers=headers).json()
        rows = keys if isinstance(keys, list) else []
        print(f"keys listed: {len(rows)}")
        for row in rows[:10]:
            # key_string is returned in cleartext by the API; never echo it here.
            print(f"  label={row.get('label')!r} status={row['status']} "
                  f"app={row.get('application_name') or row.get('app_id')}")
        resellers = http.get("/api/admin/resellers", headers=headers).json()
        r = resellers if isinstance(resellers, list) else []
        print(f"resellers: {len(r)}")
        for row in r[:10]:
            print(f"  {row.get('username')} app={row.get('app_id') or row.get('application_id')}")

        # Provenance: who created what, and when. Needed before any purge, so a row
        # the owner still relies on is never deleted by mistake.
        audit = http.get("/api/admin/audit-logs", headers=headers).json()
        rows = audit if isinstance(audit, list) else []
        print(f"admin audit rows: {len(rows)}")
        for row in rows[:15]:
            print(f"  {row['created_at']}  {row['action']}  {row.get('target_id')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
