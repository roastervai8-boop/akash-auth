"""Read-only probe: is the shipped panel actually serving the CMD notice card?

    backend\\.venv\\Scripts\\python.exe scripts\\panel_notice_check.py

Prints the live site version marker and the chunk that carries the
"CMD Notice Window on Version Change" card.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import httpx

REPO = Path(__file__).resolve().parents[1]


def site_url() -> str:
    """The panel origin, taken from scripts/deploy.env like the deploy scripts do."""
    env = REPO / "scripts" / "deploy.env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("NETLIFY_SITE_URL") and "=" in line:
                return line.split("=", 1)[1].strip().strip('"').rstrip("/")
    return os.environ.get("NETLIFY_SITE_URL", "https://akash-auth.netlify.app").rstrip("/")


SITE = site_url()
NEEDLE = "CMD Notice Window on Version Change"
FAILURES: list[str] = []


def say(message: str) -> None:
    print(f"[panel-check] {message}", flush=True)


def check(ok: bool, label: str, detail: str = "") -> None:
    say(f"{'ok  ' if ok else 'FAIL'} {label}{(' - ' + detail) if detail else ''}")
    if not ok:
        FAILURES.append(label)


def finish() -> int:
    if FAILURES:
        say(f"FAILED - {len(FAILURES)} problem(s): {', '.join(FAILURES)}")
        return 1
    say("PASSED - the live panel serves the CMD notice card")
    return 0


def main() -> int:
    print(f"[panel-check] site {SITE}")
    # The dashboard is code-split, so its chunk is not referenced by the login
    # HTML. Take the hashed names from the build that was just deployed and ask
    # the live origin for exactly those files - that proves the deploy, not the build.
    local = sorted((REPO / "deploy-static" / "_next" / "static" / "chunks").glob("*.js"))
    names = [p.name for p in local if NEEDLE.encode() in p.read_bytes()]
    print(f"[panel-check] local chunks with the card: {names or 'none'}")
    if not names:
        say("FAIL the built panel does not carry the card")
        return 1

    with httpx.Client(timeout=60.0, follow_redirects=True) as http:
        html = http.get(f"{SITE}/").text
        print(f"[panel-check] live version markers: {re.findall(r'2\.\d+\.\d+', html)[:3]}")
        for name in names:
            path = f"{SITE}/_next/static/chunks/{name}"
            response = http.get(path)
            body = response.text
            check(
                response.status_code == 200 and NEEDLE in body,
                f"live serves the card from {name}",
                f"http {response.status_code}",
            )
            check("cmd_window_seconds" in body, "card reads the seconds field")
            # the notice wording itself comes from the API (cmd_window_text), the
            # bundle only carries the explanation around it
            check("closes itself" in body, "card explains the self-close")
            check("Version bump blocks the EXE" in body, "card carries the hard-kill copy")
        return finish()


if __name__ == "__main__":
    sys.exit(main())
