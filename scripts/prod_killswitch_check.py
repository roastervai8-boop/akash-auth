"""Production kill-switch check (throwaway, self-cleaning).

Verifies the two things that can only be proven against the live deployment:

1. Alembic ``0008_key_paused_status`` really ran on Render's Postgres - the
   ``paused`` value must be accepted by the column and survive a round trip.
2. The live API really refuses a paused key at login and kills its session on
   the next heartbeat, then lets it back in after a resume.

It creates one throwaway application, deletes it again at the end, and touches
no existing row. Credentials come from AKASH_ADMIN_EMAIL / AKASH_ADMIN_PASSWORD;
with nothing set it falls back to the admin that ``bootstrap_admin.py`` already
bakes into every deploy, so no secret is written into this file.

    backend\\.venv\\Scripts\\python.exe scripts\\prod_killswitch_check.py
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))

import httpx  # noqa: E402
from bootstrap_admin import BAKED_ADMIN_EMAIL, BAKED_ADMIN_PASSWORD  # noqa: E402

API = os.environ.get("AKASH_API_URL", "https://akash-auth-api.onrender.com").rstrip("/")
EMAIL = os.environ.get("AKASH_ADMIN_EMAIL", BAKED_ADMIN_EMAIL)
PASSWORD = os.environ.get("AKASH_ADMIN_PASSWORD", BAKED_ADMIN_PASSWORD)

CLIENT_VERSION = "0.0.0-selftest"
DEVICE_ID = "PROD-CHECK-HWID-0001"
USERNAME = "prod-check@akash.local"

ADMIN = {"Authorization": ""}
FAILURES: list[str] = []


def say(message: str) -> None:
    print(f"[prod-check] {message}", flush=True)


def check(ok: bool, label: str, detail: str = "") -> None:
    say(f"{'ok  ' if ok else 'FAIL'} {label}{(' - ' + detail) if detail else ''}")
    if not ok:
        FAILURES.append(label)


def login(http: httpx.Client) -> None:
    challenge = http.get("/api/auth/challenge").json()
    response = http.post(
        "/api/auth/login",
        json={
            "email": EMAIL,
            "password": PASSWORD,
            "challenge": challenge["challenge"],
            "challenge_expires_at": challenge["expires_at"],
            "challenge_sig": challenge["challenge_sig"],
        },
    )
    if response.status_code != 200:
        raise SystemExit(f"admin login failed: {response.status_code} {response.text[:200]}")
    ADMIN["Authorization"] = f"Bearer {response.json()['access_token']}"


def sdk_login(http: httpx.Client, app_id: str, key_string: str) -> dict:
    response = http.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key_string,
            "username": USERNAME,
            "device_id": DEVICE_ID,
            "platform": "python",
            "app_version": CLIENT_VERSION,
            "client_nonce": os.urandom(16).hex(),
        },
    )
    return response.json()


def heartbeat(http: httpx.Client, app_id: str, session: dict) -> dict:
    response = http.post(
        "/api/sdk/auth/heartbeat",
        json={
            "app_id": app_id,
            "session_token": session["session_token"],
            "device_id": session.get("device_id") or DEVICE_ID,
            "app_version": CLIENT_VERSION,
            "client_nonce": os.urandom(16).hex(),
        },
    )
    return response.json()


def main() -> int:
    started = time.time()
    with httpx.Client(base_url=API, timeout=90.0) as http:
        health = http.get("/api/health")
        say(f"api {API} -> {health.json()}")
        login(http)
        say("panel session opened")

        created = http.post(
            "/api/admin/applications",
            json={
                "name": "PROD CHECK (delete me)",
                "version": CLIENT_VERSION,
                "enforce_version": True,
                "old_version_allowed": False,
                "heartbeat_interval_sec": 5,
            },
            headers=ADMIN,
        )
        assert created.status_code == 201, created.text
        app = created.json()
        app_id, application_id = app["app_id"], app["id"]
        say(f"throwaway application {app_id} created")

        try:
            key = http.post(
                "/api/admin/keys",
                json={"application_id": application_id, "label": "prod-check",
                      "duration": "lifetime", "device_limit": 3},
                headers=ADMIN,
            )
            assert key.status_code == 201, key.text
            row = key.json()
            key_id, key_string = row["id"], row["key_string"]

            # --- migration 0008: the paused value must exist in Postgres ---
            paused = http.patch(f"/api/admin/keys/{key_id}", json={"status": "paused"}, headers=ADMIN)
            check(paused.status_code == 200, "PATCH status=paused accepted", f"http {paused.status_code}")
            if paused.status_code == 200:
                check(paused.json()["status"] == "paused", "paused round-trips through the DB",
                      paused.json()["status"])

            refused = sdk_login(http, app_id, key_string)
            check(refused.get("reason") == "KEY_PAUSED", "paused key refused at login",
                  str(refused.get("reason")))
            check(refused.get("valid") is not True, "paused login carries no session",
                  f"valid={refused.get('valid')}")

            # --- resume, then kill the live session on its next heartbeat ---
            resumed = http.patch(f"/api/admin/keys/{key_id}", json={"status": "active"}, headers=ADMIN)
            check(resumed.status_code == 200, "PATCH status=active accepted", f"http {resumed.status_code}")
            session = sdk_login(http, app_id, key_string)
            check(session.get("reason") == "AUTH_OK", "resumed key logs in again",
                  str(session.get("reason")))

            if session.get("session_token"):
                http.patch(f"/api/admin/keys/{key_id}", json={"status": "paused"}, headers=ADMIN)
                dead = heartbeat(http, app_id, session)
                check(dead.get("valid") is False, "paused key kills the running session",
                      f"valid={dead.get('valid')}")
                # pausing revokes the session in the same transaction, so either the
                # key state or the revocation may answer first - both close the EXE.
                check(dead.get("reason") in ("KEY_PAUSED", "SESSION_REVOKED"),
                      "heartbeat reports the pause", str(dead.get("reason")))

            # --- version bump kills a running old build ---
            http.patch(f"/api/admin/keys/{key_id}", json={"status": "active"}, headers=ADMIN)
            fresh = sdk_login(http, app_id, key_string)
            bump = http.patch(f"/api/admin/applications/{app_id}",
                              json={"version": "9.9.9-selftest"}, headers=ADMIN)
            check(bump.status_code == 200, "version bump accepted", f"http {bump.status_code}")
            after = heartbeat(http, app_id, fresh) if fresh.get("session_token") else {}
            check(after.get("reason") == "OUTDATED_VERSION", "version bump kills the running EXE",
                  str(after.get("reason")))
        finally:
            deleted = http.delete(f"/api/admin/applications/{app_id}", headers=ADMIN)
            check(deleted.status_code == 200, "throwaway application deleted", f"http {deleted.status_code}")

    say(f"done in {time.time() - started:.1f}s")
    print()
    if FAILURES:
        print(f"[prod-check] FAILED {len(FAILURES)}: {', '.join(FAILURES)}")
        return 1
    print("[prod-check] PASSED - migration 0008 live, pause/resume/kill verified on production")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
