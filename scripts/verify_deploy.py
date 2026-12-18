"""Verify that the live deployment is actually serving the pushed build.

Usage:
    python scripts/verify_deploy.py

Railway rolls a failed deployment back to the previous image without an
obvious error, so "pushed the fix" and "the fix is live" are different
facts. This script checks the live facts:

  * GET /api/health reports the expected build marker (version)
  * GET /api/auth/challenge exists and returns a signed challenge
  * the API sends the hardening headers
  * the Netlify site serves the same version string

Exit code 0 means the live deployment matches the repository.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

# Defaults point at the current production deployment. Override with
# AKASH_API_URL / AKASH_SITE_URL to verify a new stack before cut-over.
API_URL = os.environ.get(
    "AKASH_API_URL", "https://akash-auth-api-production.up.railway.app"
).rstrip("/")
SITE_URL = os.environ.get("AKASH_SITE_URL", "https://akash-auth.netlify.app").rstrip("/")
REPO_DIR = Path(__file__).resolve().parents[1]
SITE_VERSION_FILE = REPO_DIR / "frontend" / "src" / "lib" / "site-version.ts"

failures: list[str] = []


def check(label: str, ok: bool, detail: str) -> None:
    print(f"{'PASS' if ok else 'FAIL'} {label}: {detail}")
    if not ok:
        failures.append(label)


def fetch(url: str, timeout: int = 20) -> tuple[int, dict[str, str], str]:
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, {k.lower(): v for k, v in res.headers.items()}, res.read().decode(
                "utf-8", "replace"
            )
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read().decode(
            "utf-8", "replace"
        )
    except Exception as exc:
        return 0, {}, str(exc)


def expected_version() -> str:
    source = SITE_VERSION_FILE.read_text(encoding="utf-8")
    match = re.search(r'SITE_VERSION\s*=\s*"([^"]+)"', source)
    if not match:
        raise SystemExit(f"SITE_VERSION not found in {SITE_VERSION_FILE}")
    return match.group(1)


def main() -> int:
    version = expected_version()
    print(f"expected version: {version}\n")

    status, headers, body = fetch(f"{API_URL}/api/health")
    live_version = ""
    if status == 200:
        try:
            live_version = json.loads(body).get("version", "")
        except json.JSONDecodeError:
            live_version = "?"
    check(
        "api health version",
        status == 200 and live_version == version,
        f"status={status} version={live_version or '-'}",
    )
    check(
        "api hardening headers",
        headers.get("x-content-type-options") == "nosniff"
        and headers.get("x-frame-options") == "DENY",
        f"nosniff={headers.get('x-content-type-options')} frame={headers.get('x-frame-options')}",
    )

    status, _, body = fetch(f"{API_URL}/api/auth/challenge")
    challenge_ok = False
    if status == 200:
        try:
            data = json.loads(body)
            challenge_ok = (
                isinstance(data.get("challenge"), str)
                and isinstance(data.get("expires_at"), int)
                and isinstance(data.get("challenge_sig"), str)
                and len(data["challenge_sig"]) == 64
            )
        except json.JSONDecodeError:
            challenge_ok = False
    check("login challenge endpoint", status == 200 and challenge_ok, f"status={status}")

    status, _, body = fetch(f"{SITE_URL}/")
    check(
        "site serves version",
        status == 200 and version in body,
        f"status={status} version_in_html={version in body}",
    )

    # The protected builder content must never be in the public bundle.
    status, _, site_body = fetch(f"{SITE_URL}/")
    if status == 200:
        leaked = [
            phrase
            for phrase in (
                "AKASH_PAGE_BUILDER_V1",
                "Definition of done",
                "akash_main_gate",
                "akashMainGate",
                "Non-negotiable rules",
            )
            if phrase in site_body
        ]
        check(
            "protected builder content absent from site html",
            not leaked,
            f"leaked={leaked}" if leaked else "clean",
        )

    # The builder endpoint itself must refuse unauthenticated callers.
    status, _, _ = fetch(f"{API_URL}/api/admin/page-builder/targets")
    check(
        "builder endpoint is admin-only",
        status == 401,
        f"status={status}",
    )

    print("\nDEPLOY VERIFIED" if not failures else f"\nFAILURES: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
