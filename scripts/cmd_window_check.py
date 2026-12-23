r"""Prove the CMD notice window for real: cmd.exe, the text, the self-close.

A version bump must stop the EXE from running AND say why. The gate builds a
cmd.exe body that prints the operator line plus both version numbers and then
closes itself. This script runs that exact body on this machine:

1. piped, so the text the window shows can be read back and checked, and
2. in a NEW console with CREATE_NEW_CONSOLE - what a refused EXE actually does -
   timed, to prove the window closes by itself instead of hanging open.

python 3.11 lives at backend\.venv\Scripts\python.exe (the app package needs it).

    & "backend\.venv\Scripts\python.exe" scripts\cmd_window_check.py

Nothing is written to the deployment; the script only runs cmd.exe locally.
"""

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.page_builder import CMD_HOLD_SECONDS, build_snippets  # noqa: E402

API_URL = "https://akash-auth-api.onrender.com"
APP_ID = "app_check"
LOCAL_VERSION = "1.0.0"
SERVER_VERSION = "2.0.0"

# The two reasons the console is allowed to speak about. Everything else must
# stay inside the app window, so no notice window may open for it.
BANNER_REASONS = {
    "OUTDATED_VERSION": "new version updated",
    "APP_NOT_FOUND": "application deleted",
}
SILENT_REASONS = ["KEY_PAUSED", "KEY_BANNED", "SESSION_REVOKED", "APP_DISABLED", "DEVICE_MISMATCH"]

failures: list[str] = []


def say(message: str) -> None:
    print(message, flush=True)


def check(condition: bool, label: str, detail: str = "") -> None:
    say(f"[cmd-check] {'ok  ' if condition else 'FAIL'} {label}" + (f" - {detail}" if detail else ""))
    if not condition:
        failures.append(label)


def load_gate() -> dict:
    """Exec the generated gate module (the SDK import is not needed for the CMD)."""
    snippets = build_snippets(
        "python", api_url=API_URL, app_id=APP_ID, version=LOCAL_VERSION, pub_key="ab" * 32
    )
    source = next(item for item in snippets if item["filename"] == "akash_main_gate.py")["content"]
    body = source[: source.index("def unlock_main_page")]
    body = "\n".join(line for line in body.splitlines() if not line.startswith("from akash_auth_client"))
    namespace: dict = {}
    exec(compile(body, "akash_main_gate.py", "exec"), namespace)  # noqa: S102 - our own generated code
    return namespace


def main() -> int:
    gate = load_gate()

    say(f"[cmd-check] hold = {CMD_HOLD_SECONDS}s, gate = {gate['LOCAL_APP_VERSION']}")

    # 1. window-only reasons must not build a script at all
    for reason in SILENT_REASONS:
        script = gate["cmd_script"](reason, SERVER_VERSION)
        check(script is None, f"{reason} opens no CMD window", repr(script))

    for reason, banner in BANNER_REASONS.items():
        script = gate["cmd_script"](reason, SERVER_VERSION)
        if script is None:
            check(False, f"{reason} builds a notice", "cmd_script returned None")
            continue

        # 2. read back what the window actually prints. The exit code is not
        #    meaningful here: timeout refuses a redirected stdin, which is why the
        #    real check below runs in a fresh console like the refused EXE does.
        run = subprocess.run(
            ["cmd.exe", "/c", script], capture_output=True, text=True, timeout=60
        )
        printed = run.stdout
        for wanted in (banner, "AKASH AUTH  -  PANEL UPDATE", "Panel is updating"):
            check(wanted in printed, f"{reason} window prints {wanted!r}")
        if reason == "OUTDATED_VERSION":
            check(f"Current Version : {LOCAL_VERSION}" in printed, "window shows the installed build")
            check(f"Server Version  : {SERVER_VERSION}" in printed, "window shows the required build")
        for leak in ("paused", "banned", "revoked", "KEY_"):
            check(leak not in printed, f"{reason} window leaks no {leak!r}")

        # 3. the real thing: a new console that closes itself
        start = time.monotonic()
        proc = subprocess.Popen(
            ["cmd.exe", "/c", script], creationflags=subprocess.CREATE_NEW_CONSOLE
        )
        try:
            proc.wait(timeout=CMD_HOLD_SECONDS + 15)
        except subprocess.TimeoutExpired:
            proc.kill()
            check(False, f"{reason} window closes itself", "still open after the hold")
            continue
        elapsed = time.monotonic() - start
        check(proc.returncode == 0, f"{reason} notice window exits cleanly",
              f"rc={proc.returncode}")
        check(
            CMD_HOLD_SECONDS - 1 <= elapsed <= CMD_HOLD_SECONDS + 8,
            f"{reason} window closes itself after {CMD_HOLD_SECONDS}s",
            f"elapsed={elapsed:.1f}s",
        )

    if failures:
        say("[cmd-check] FAILED: " + ", ".join(failures))
        return 1
    say("[cmd-check] PASSED - the CMD notice opens, prints the panel-update text and closes itself")
    return 0


if __name__ == "__main__":
    sys.exit(main())
