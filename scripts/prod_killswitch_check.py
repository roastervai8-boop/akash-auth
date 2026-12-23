"""Production kill-switch check (throwaway, self-cleaning).

Runs the handoff section-7 checklist against the live deployment, which is the
only place these can be proven:

0. the credentials endpoint publishes the CMD notice policy: a version bump is a
   hard block, the notice window holds 4 seconds, and its text carries nothing but
   the two operator banners.
1. Alembic ``0008_key_paused_status`` really applied on Render's Postgres - the
   ``paused`` value must be accepted by the column and survive a round trip.
2. pause / inactive / ban / key delete each refuse an SDK login.
3. pausing an active key kills its live session on the next heartbeat, and a
   resume lets it back in.
4. HWID reset frees the key for a new device and kills the old session.
5. a version bump kills a running old build; ``old_version_allowed`` survives it.
6. disabling the application answers APP_DISABLED, deleting it answers APP_NOT_FOUND.

It creates one throwaway application plus its keys and deletes them at the end,
so it leaves no row behind. Credentials come from AKASH_ADMIN_EMAIL /
AKASH_ADMIN_PASSWORD; with nothing set it falls back to the admin that
``bootstrap_admin.py`` already bakes into every deploy, so no secret is written
into this file.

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
HWID_A = "PROD-CHECK-HWID-A"
HWID_B = "PROD-CHECK-HWID-B"
# A device binds to the first key that logs in on an application, so every
# throwaway key needs its own device id or the next key would be refused for
# the wrong reason (DEVICE_BOUND_TO_OTHER_KEY).
DEVICE_BUMP = "PROD-CHECK-DEVICE-BUMP"
DEVICE_GRACE = "PROD-CHECK-DEVICE-GRACE"
DEVICE_APP = "PROD-CHECK-DEVICE-APP"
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


def _answered(response: httpx.Response) -> dict:
    """Normalise an SDK reply into what the EXE actually hears.

    A success is HTTP 200 with a signed ``reason``; a refusal is HTTP 403 with
    ``{"detail": "KEY_PAUSED"}`` - which is exactly what the SDK raises as
    ``AuthError(reason)``. Reading only ``reason`` would have made a correctly
    refused login look like an unanswered one.
    """
    try:
        body = response.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    body["_status"] = response.status_code
    body["_reason"] = str(body.get("reason") or body.get("detail") or "")
    return body


def sdk_login(http: httpx.Client, app_id: str, key_string: str, *, device: str = DEVICE_ID) -> dict:
    response = http.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key_string,
            "username": USERNAME,
            "device_id": device,
            "platform": "python",
            "app_version": CLIENT_VERSION,
            "client_nonce": os.urandom(16).hex(),
        },
    )
    return _answered(response)


def heartbeat(
    http: httpx.Client, app_id: str, session: dict, *, device: str | None = None
) -> dict:
    response = http.post(
        "/api/sdk/auth/heartbeat",
        json={
            "app_id": app_id,
            "session_token": session["session_token"],
            "device_id": device or session.get("device_id") or DEVICE_ID,
            "app_version": CLIENT_VERSION,
            "client_nonce": os.urandom(16).hex(),
        },
    )
    return _answered(response)


def describe(reply: dict) -> str:
    return f"http {reply.get('_status')} reason={reply.get('_reason') or '-'}"


def new_key(
    http: httpx.Client, application_id: str, label: str, *, device_limit: int = 3
) -> dict:
    """Mint one throwaway key. Every key made here dies with the application."""
    created = http.post(
        "/api/admin/keys",
        json={"application_id": application_id, "label": label,
              "duration": "lifetime", "device_limit": device_limit},
        headers=ADMIN,
    )
    assert created.status_code == 201, created.text
    return created.json()


def patch_key(http: httpx.Client, key_id: str, status_value: str) -> httpx.Response:
    return http.patch(f"/api/admin/keys/{key_id}", json={"status": status_value}, headers=ADMIN)


def patch_app(http: httpx.Client, app_id: str, **fields) -> httpx.Response:
    return http.patch(f"/api/admin/applications/{app_id}", json=fields, headers=ADMIN)


def ok(response: httpx.Response, label: str) -> None:
    check(response.status_code == 200, label, f"http {response.status_code}")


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
            # --- 0. the CMD notice policy the panel publishes for this app ----
            creds = http.get(f"/api/admin/applications/{app_id}/credentials", headers=ADMIN)
            ok(creds, "credentials endpoint answers")
            if creds.status_code == 200:
                notice = creds.json()
                check(notice["hard_kill_on_version_bump"] is True,
                      "version bump is published as a hard block",
                      str(notice["hard_kill_on_version_bump"]))
                check(notice["cmd_window_seconds"] == 4, "CMD notice holds 4 seconds",
                      str(notice["cmd_window_seconds"]))
                text = str(notice["cmd_window_text"])
                check("new version updated" in text and "Panel is updating" in text,
                      "CMD notice text carries the banner and the update line")
                leaked = [token for token in ("paused", "banned", "revoked") if token in text]
                check(not leaked, "CMD notice text leaks no window-only reason",
                      ",".join(leaked))

            # --- 1. migration 0008: the paused value must exist in Postgres ---
            key = new_key(http, application_id, "prod-check-pause")
            key_id, key_string = key["id"], key["key_string"]

            paused = patch_key(http, key_id, "paused")
            ok(paused, "PATCH status=paused accepted")
            if paused.status_code == 200:
                check(paused.json()["status"] == "paused", "paused round-trips through the DB",
                      paused.json()["status"])

            refused = sdk_login(http, app_id, key_string)
            check(refused.get("_reason") == "KEY_PAUSED", "pause blocks login", describe(refused))
            check(not refused.get("session_token"), "paused login carries no session",
                  describe(refused))

            # --- 2. resume works; pausing kills the live session ---
            ok(patch_key(http, key_id, "active"), "PATCH status=active accepted")
            session = sdk_login(http, app_id, key_string)
            check(session.get("_reason") == "AUTH_OK", "resume lets the key log in again",
                  describe(session))
            if session.get("session_token"):
                patch_key(http, key_id, "paused")
                dead = heartbeat(http, app_id, session)
                check(dead.get("valid") is False, "pause kills the running session", describe(dead))
                # pausing revokes the session in the same transaction, so either the
                # key state or the revocation may answer first - both close the EXE.
                check(dead.get("_reason") in ("KEY_PAUSED", "SESSION_REVOKED"),
                      "heartbeat reports the pause", describe(dead))
            patch_key(http, key_id, "active")

            # --- 3. deactivate, ban and delete each block login ---
            for status_value, expected in (("inactive", "KEY_INACTIVE"), ("banned", "KEY_BANNED")):
                patch_key(http, key_id, status_value)
                blocked = sdk_login(http, app_id, key_string)
                check(blocked.get("_reason") == expected, f"{status_value} blocks login",
                      describe(blocked))
            ok(http.delete(f"/api/admin/keys/{key_id}", headers=ADMIN), "DELETE key accepted")
            gone = sdk_login(http, app_id, key_string)
            check(gone.get("_reason") == "INVALID_KEY", "deleted key blocks login", describe(gone))

            # --- 4. HWID reset frees the key, the old session dies ---
            moved = new_key(http, application_id, "prod-check-hwid", device_limit=1)
            first = sdk_login(http, app_id, moved["key_string"], device=HWID_A)
            check(first.get("_reason") == "AUTH_OK", "first device binds the key", describe(first))
            bound = sdk_login(http, app_id, moved["key_string"], device=HWID_B)
            check(bound.get("_reason") != "AUTH_OK", "second device is refused before the reset",
                  describe(bound))
            ok(http.post(f"/api/admin/keys/{moved['id']}/reset-hwid", headers=ADMIN),
               "POST reset-hwid accepted")
            second = sdk_login(http, app_id, moved["key_string"], device=HWID_B)
            check(second.get("_reason") == "AUTH_OK", "new device logs in after the reset",
                  describe(second))
            if first.get("session_token"):
                old = heartbeat(http, app_id, first, device=HWID_A)
                check(old.get("valid") is False, "reset kills the old session", describe(old))

            # --- 5. hard version bump kills a running old build ---
            doomed = new_key(http, application_id, "prod-check-bump")
            running = sdk_login(http, app_id, doomed["key_string"], device=DEVICE_BUMP)
            check(running.get("_reason") == "AUTH_OK", "old build is live before the bump",
                  describe(running))
            ok(patch_app(http, app_id, version="9.9.9-selftest"), "version bump accepted")
            if running.get("session_token"):
                stale = heartbeat(http, app_id, running)
                check(stale.get("_reason") == "OUTDATED_VERSION",
                      "version bump kills the running EXE", describe(stale))
                check(stale.get("valid") is False and not stale.get("variables"),
                      "killed EXE gets no variables", str(stale.get("variables")))

            # --- 6. grace mode spares an EXE that is already running ---
            # The order matters: a bump in hard-kill mode revokes live sessions, so
            # grace has to be switched on before the next bump.
            ok(patch_app(http, app_id, version=CLIENT_VERSION, old_version_allowed=True),
               "grace mode accepted")
            surviving = new_key(http, application_id, "prod-check-grace")
            alive = sdk_login(http, app_id, surviving["key_string"], device=DEVICE_GRACE)
            check(alive.get("_reason") == "AUTH_OK", "grace mode logs the matching build in",
                  describe(alive))
            ok(patch_app(http, app_id, version="8.8.8-selftest"), "bump accepted in grace mode")
            if alive.get("session_token"):
                still = heartbeat(http, app_id, alive)
                check(still.get("valid") is True, "grace mode keeps the running EXE alive",
                      describe(still))
            # Grace only covers sessions that were already running: a fresh old-build
            # login still needs the current version. Stricter, documented in the
            # manifest version_policy, so it is asserted rather than relaxed.
            late = sdk_login(http, app_id, surviving["key_string"], device=DEVICE_GRACE)
            check(late.get("_reason") == "OUTDATED_VERSION",
                  "grace mode refuses a new old-build login", describe(late))
            ok(patch_app(http, app_id, old_version_allowed=False, version=CLIENT_VERSION),
               "strict version mode restored")
            if alive.get("session_token"):
                ended = heartbeat(http, app_id, alive)
                check(ended.get("valid") is False, "turning grace off kills the EXE again",
                      describe(ended))

            # --- 7. application disable, re-enable, delete ---
            survivor = new_key(http, application_id, "prod-check-app")
            ok(patch_app(http, app_id, is_active=False), "PATCH is_active=false accepted")
            disabled = sdk_login(http, app_id, survivor["key_string"], device=DEVICE_APP)
            check(disabled.get("_reason") == "APP_DISABLED", "disabled app blocks login",
                  describe(disabled))
            check(not disabled.get("variables"), "disabled app sends no variables",
                  str(disabled.get("variables")))
            ok(patch_app(http, app_id, is_active=True), "PATCH is_active=true accepted")
            back = sdk_login(http, app_id, survivor["key_string"], device=DEVICE_APP)
            check(back.get("_reason") == "AUTH_OK", "re-enabled app serves login again",
                  describe(back))
            ok(http.delete(f"/api/admin/applications/{app_id}", headers=ADMIN),
               "throwaway application deleted")
            erased = sdk_login(http, app_id, survivor["key_string"], device=DEVICE_APP)
            check(erased.get("_reason") == "APP_NOT_FOUND", "deleted app blocks login",
                  describe(erased))
        finally:
            # Idempotent cleanup: the delete above normally already ran, and a
            # crash mid-check must never leave a throwaway app on production.
            http.delete(f"/api/admin/applications/{app_id}", headers=ADMIN)

    say(f"done in {time.time() - started:.1f}s")
    print()
    if FAILURES:
        print(f"[prod-check] FAILED {len(FAILURES)}: {', '.join(FAILURES)}")
        return 1
    print("[prod-check] PASSED - migration 0008 live, every section-7 kill-switch "
          "behaviour verified on production")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
