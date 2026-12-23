"""End-to-end proof for the AKASH AUTH main-page gate (throwaway harness).

Runs the *generated* Python gate from ``app/page_builder.py`` - byte for byte,
the same text the panel serves - against a real uvicorn process and a real
database, driven only through the panel's own admin endpoints.

It answers the one question the unit tests cannot: does the gate really refuse
to open the main page, does the CMD really carry only the two operator lines,
and does a running EXE really die when the admin pauses a key or bumps the
version.

Usage (needs the backend venv for httpx / cryptography / sqlalchemy):

    backend\\.venv\\Scripts\\python.exe scripts\\gate_selftest.py

Set AKASH_SELFTEST_KEEP=1 to keep the temp workdir for inspection.
Set AKASH_CMD_POPUP=1 to also watch the self-closing CMD notice window on this
desktop; it is off here by default, and scripts\\cmd_window_check.py covers it.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BACKEND = REPO / "backend"
SDK_PY = REPO / "sdk-examples" / "python" / "akash_auth_client.py"

CLIENT_VERSION = "1.0.0"          # the version baked into the client build
DEVICE_ID = "SELFTEST-HWID-0001"
USERNAME = "selftest@akash.local"
ADMIN_EMAIL = "selftest@akash.local"
ADMIN_PASSWORD = "Selftest!Passw0rd-9"

# The only two lines the CMD may ever carry.
VERSION_LINE = "new version updated"
DELETED_LINE = "application deleted"
ALLOWED_LINES = {VERSION_LINE, DELETED_LINE}
# Window-only text: if any of these reaches stdout the rule is broken.
WINDOW_ONLY_MARKERS = (
    "paused", "inactive", "blacklisted", "banned", "key expired", "key deleted",
    "invalid key", "device mismatch", "session revoked", "session expired",
    "application closed", "signature", "AKASH AUTH:",
)

WORK = Path(tempfile.mkdtemp(prefix="akash-gate-selftest-"))
DB_PATH = WORK / "selftest.db"
EVENTS = WORK / "events.jsonl"
CLIENT_DIR = WORK / "client"
PY = Path(sys.executable)

# Must be set before app.config is imported: the selftest runs on its own DB.
os.environ["ENVIRONMENT"] = "development"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{DB_PATH.as_posix()}"
os.environ["JWT_SECRET"] = "gate-selftest-jwt-secret-0123456789-abcdef"
os.environ["APP_SECRET_MASTER_KEY"] = "gate-selftest-master-0123456789-abcdef"
os.environ["RATE_LIMIT_PER_MINUTE"] = "100000"
os.environ["ADMIN_EMAIL"] = ""
os.environ["ADMIN_PASSWORD"] = ""

sys.path.insert(0, str(BACKEND))

import httpx  # noqa: E402

from app.config import settings  # noqa: E402
from app.db import Base, get_session_factory, init_engine  # noqa: E402
from app.models import Admin  # noqa: E402
from app.page_builder import build_snippets  # noqa: E402
from app.security import hash_password  # noqa: E402


# ---------------------------------------------------------------------------
# infrastructure
# ---------------------------------------------------------------------------


def log(message: str) -> None:
    print(f"[selftest] {message}", flush=True)


def venv_python() -> Path:
    for candidate in (
        BACKEND / ".venv" / "Scripts" / "python.exe",
        BACKEND / ".venv" / "bin" / "python",
    ):
        if candidate.exists():
            return candidate
    return Path(sys.executable)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def seed_admin() -> None:
    """Fresh schema + one admin. Everything else goes through the panel API."""
    engine = init_engine(settings.database_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with get_session_factory()() as db:
        db.add(Admin(email=ADMIN_EMAIL, password_hash=hash_password(ADMIN_PASSWORD), is_active=True))
        await db.commit()
    await engine.dispose()


def start_server(port: int) -> subprocess.Popen:
    env = dict(os.environ)
    proc = subprocess.Popen(
        [str(PY), "-m", "uvicorn", "app.main:app",
         "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=str(BACKEND), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    base = f"http://127.0.0.1:{port}"
    for _ in range(80):
        if proc.poll() is not None:
            out = proc.stdout.read() if proc.stdout else ""
            raise RuntimeError(f"uvicorn exited early:\n{out}")
        try:
            if httpx.get(f"{base}/api/health", timeout=2.0).status_code == 200:
                return proc
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    proc.kill()
    raise RuntimeError("uvicorn did not become healthy in 20s")


# ---------------------------------------------------------------------------
# panel-side control surface (the only way the owner changes anything)
# ---------------------------------------------------------------------------


class Panel:
    def __init__(self, base: str) -> None:
        self.base = base
        self.http = httpx.Client(base_url=base, timeout=15.0)
        self.token = ""

    def login(self) -> None:
        challenge = self.http.get("/api/auth/challenge").json()
        response = self.http.post(
            "/api/auth/login",
            json={
                "email": ADMIN_EMAIL,
                "password": ADMIN_PASSWORD,
                "challenge": challenge["challenge"],
                "challenge_expires_at": challenge["expires_at"],
                "challenge_sig": challenge["challenge_sig"],
            },
        )
        assert response.status_code == 200, response.text
        self.token = response.json()["access_token"]

    def patch(self, path: str, body: dict) -> httpx.Response:
        return self.http.request("PATCH", path, json=body,
                                 headers={"Authorization": f"Bearer {self.token}"})

    def put(self, path: str, body: dict) -> httpx.Response:
        return self.http.put(path, json=body, headers={"Authorization": f"Bearer {self.token}"})

    def set_version(self, app_id: str, version: str) -> None:
        result = self.patch(f"/api/admin/applications/{app_id}", {"version": version})
        assert result.status_code == 200, result.text
        log(f"panel: {app_id} version -> {version}")

    def set_key_status(self, key_id: str, status: str) -> None:
        result = self.patch(f"/api/admin/keys/{key_id}", {"status": status})
        assert result.status_code == 200, result.text
        log(f"panel: key {key_id} status -> {status}")

    def delete_application(self, app_id: str) -> None:
        result = self.http.delete(f"/api/admin/applications/{app_id}",
                                  headers={"Authorization": f"Bearer {self.token}"})
        assert result.status_code == 200, result.text
        log(f"panel: application {app_id} deleted")


def create_app_and_key(panel: Panel) -> tuple[str, str, str]:
    created = panel.http.post(
        "/api/admin/applications",
        json={
            "name": "Gate Selftest",
            "version": CLIENT_VERSION,
            "enforce_version": True,
            "old_version_allowed": False,
            "heartbeat_interval_sec": 5,
        },
        headers={"Authorization": f"Bearer {panel.token}"},
    )
    assert created.status_code == 201, created.text
    app = created.json()
    app_id = app["app_id"]

    # Server-gated config: the main page is useless without MAIN_CONFIG.
    var = panel.put(f"/api/admin/applications/{app_id}/variables/MAIN_CONFIG",
                    {"value": "render=allowed", "is_secret": True})
    assert var.status_code == 200, var.text

    key = panel.http.post(
        "/api/admin/keys",
        json={"application_id": app["id"], "label": "selftest", "duration": "lifetime",
              "device_limit": 5},
        headers={"Authorization": f"Bearer {panel.token}"},
    )
    assert key.status_code == 201, key.text
    return app_id, key.json()["id"], key.json()["key_string"]


def signing_public_key(base: str, app_id: str) -> str:
    """Read the pub key the same way the panel's page-builder hands it over."""
    response = httpx.post(
        f"{base}/api/sdk/apps/verify",
        json={"app_id": app_id, "app_version": CLIENT_VERSION},
        timeout=15.0,
    )
    assert response.status_code == 200, response.text
    key = response.json().get("signing_public_key") or ""
    assert len(key) == 64, f"unexpected signing key: {key!r}"
    return key


# ---------------------------------------------------------------------------
# the client build: generated gate + generated SDK, driven headlessly
# ---------------------------------------------------------------------------


HARNESS = '''# throwaway stand-in for the real main page. Writes an event log instead of
# painting pixels; prints NOTHING to stdout, so whatever the process puts on
# the console comes from the generated gate alone.
import json
import os
import sys
import time

from akash_auth_client import AkashAuthError
from akash_main_gate import unlock_main_page, window_text

EVENTS = os.environ["AKASH_EVENT_LOG"]
HOLD = float(os.environ.get("AKASH_HOLD_SECONDS", "2"))


def record(**fields) -> None:
    with open(EVENTS, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(fields) + "\\n")
        handle.flush()


record(event="process_start", pid=os.getpid())
try:
    gate = unlock_main_page(
        license_key=os.environ["AKASH_LICENSE_KEY"],
        username=os.environ["AKASH_USERNAME"],
        device_id=os.environ["AKASH_DEVICE_ID"],
    )
except AkashAuthError as exc:
    record(event="gate_refused", reason=exc.reason)
    sys.exit(3)

record(event="window_open", secret_config=gate.get("secret_config", ""))
deadline = time.time() + HOLD
while time.time() < deadline:
    time.sleep(0.1)
record(event="window_closed_cleanly")
sys.exit(0)
'''


def write_client(base: str, app_id: str, pub_key: str) -> None:
    CLIENT_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy(SDK_PY, CLIENT_DIR / "akash_auth_client.py")
    snippets = build_snippets("python", api_url=base, app_id=app_id,
                              version=CLIENT_VERSION, pub_key=pub_key)
    gate = next(item for item in snippets if item["filename"] == "akash_main_gate.py")
    (CLIENT_DIR / "akash_main_gate.py").write_text(gate["content"], encoding="utf-8")
    (CLIENT_DIR / "selftest_app.py").write_text(HARNESS, encoding="utf-8")
    log(f"client build written from page_builder: {gate['filename']} ({len(gate['content'])} bytes)")


def run_client(hold_seconds: float) -> tuple[subprocess.Popen, list[dict]]:
    """Start the fake EXE. Caller waits for it and reads the event log."""
    before = EVENTS.stat().st_size if EVENTS.exists() else 0
    env = dict(os.environ)
    env.update({
        "AKASH_EVENT_LOG": str(EVENTS),
        "AKASH_HOLD_SECONDS": str(hold_seconds),
        "PYTHONUNBUFFERED": "1",
    })
    # The CMD notice is a desktop window. The selftest only reads stdout, so keep
    # the popups off unless someone explicitly asks to watch them.
    env.setdefault("AKASH_CMD_POPUP", "0")
    proc = subprocess.Popen(
        [str(PY), "selftest_app.py"], cwd=str(CLIENT_DIR), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    proc._akash_events_offset = before  # type: ignore[attr-defined]
    return proc


def finish(proc: subprocess.Popen, timeout: float = 45.0) -> dict:
    """Collect stdout + the event lines this run appended."""
    offset = getattr(proc, "_akash_events_offset", 0)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, err = proc.communicate()
    events: list[dict] = []
    if EVENTS.exists():
        with open(EVENTS, "r", encoding="utf-8") as handle:
            handle.seek(offset)
            events = [json.loads(line) for line in handle if line.strip()]
    return {
        "code": proc.returncode,
        "stdout": out or "",
        "stderr": err or "",
        "events": events,
        "cmd_lines": [line.strip() for line in (out or "").splitlines() if line.strip()],
    }


def waited(proc: subprocess.Popen, seconds: float) -> bool:
    """True if the process is still alive after the wait."""
    time.sleep(seconds)
    return proc.poll() is None


# ---------------------------------------------------------------------------
# assertions shared by every scenario
# ---------------------------------------------------------------------------


def check_console(run: dict, expected: list[str], label: str) -> list[str]:
    failures: list[str] = []
    if run["cmd_lines"] != expected:
        failures.append(f"{label}: CMD printed {run['cmd_lines']!r}, expected {expected!r}")
    # the payload is exactly the operator lines, one per line - no blank padding
    payload = run["stdout"].replace("\r\n", "\n").strip("\n")
    if payload != "\n".join(expected):
        failures.append(f"{label}: console payload {payload!r}, expected {(chr(10).join(expected))!r}")
    leaked = [marker for marker in WINDOW_ONLY_MARKERS
              if marker in run["stdout"] or marker in run["stderr"]]
    if leaked:
        failures.append(f"{label}: window-only text reached the console: {leaked}")
    return failures


def window_opened(run: dict) -> bool:
    return any(event.get("event") == "window_open" for event in run["events"])


def refused_reason(run: dict) -> str | None:
    for event in run["events"]:
        if event.get("event") == "gate_refused":
            return str(event.get("reason"))
    return None


# ---------------------------------------------------------------------------
# scenarios
# ---------------------------------------------------------------------------


def scenario_login_ok(panel: Panel) -> list[str]:
    log("--- 1. clean login: gate first, then the window ---")
    proc = run_client(hold_seconds=1.0)
    run = finish(proc)
    failures = check_console(run, [], "login_ok")
    if not window_opened(run):
        failures.append(f"login_ok: window never opened ({run['events']}, stderr={run['stderr'][:400]})")
    if run["code"] != 0:
        failures.append(f"login_ok: exit {run['code']}, expected 0")
    opened = next((e for e in run["events"] if e.get("event") == "window_open"), {})
    if opened.get("secret_config") != "render=allowed":
        failures.append(f"login_ok: MAIN_CONFIG did not reach the window: {opened!r}")
    order = [event.get("event") for event in run["events"]]
    if order[:2] != ["process_start", "window_open"]:
        failures.append(f"login_ok: unexpected event order {order}")
    log(f"    exit={run['code']} events={order} cmd={run['cmd_lines']!r}")
    return failures


def scenario_version_bump_blocks_login(panel: Panel, app_id: str) -> list[str]:
    log("--- 2. version bump: 'new version updated', window never opens ---")
    panel.set_version(app_id, "2.0.0")
    try:
        proc = run_client(hold_seconds=2.0)
        run = finish(proc)
        failures = check_console(run, [VERSION_LINE], "version_bump")
        if window_opened(run):
            failures.append("version_bump: the main page opened on a refused login")
        if refused_reason(run) != "OUTDATED_VERSION":
            failures.append(f"version_bump: gate reason {refused_reason(run)!r}, expected OUTDATED_VERSION")
        if run["code"] == 0:
            failures.append("version_bump: process exited 0 on a refused login")
        log(f"    exit={run['code']} reason={refused_reason(run)} cmd={run['cmd_lines']!r}")
        return failures
    finally:
        panel.set_version(app_id, CLIENT_VERSION)


def scenario_paused_key_kills_running_app(panel: Panel, key_id: str) -> list[str]:
    log("--- 3. pause a live key: EXE dies, console stays silent ---")
    proc = run_client(hold_seconds=25.0)
    if not waited(proc, 2.0):
        run = finish(proc, timeout=5.0)
        return [f"paused_key: client died before the window opened ({run['events']}, {run['stderr'][:400]})"]
    panel.set_key_status(key_id, "paused")
    run = finish(proc, timeout=45.0)
    failures = check_console(run, [], "paused_key")
    if not window_opened(run):
        failures.append("paused_key: window did not open before the pause")
    if run["code"] == 0 or run["code"] is None:
        failures.append(f"paused_key: process survived the pause (exit {run['code']})")
    log(f"    exit={run['code']} events={[e.get('event') for e in run['events']]} cmd={run['cmd_lines']!r}")
    panel.set_key_status(key_id, "active")
    return failures


def scenario_version_bump_kills_running_app(panel: Panel, app_id: str) -> list[str]:
    log("--- 4. version bump while running: 'new version updated' + death ---")
    proc = run_client(hold_seconds=25.0)
    if not waited(proc, 2.0):
        run = finish(proc, timeout=5.0)
        return [f"running_bump: client died before the window opened ({run['events']}, {run['stderr'][:400]})"]
    panel.set_version(app_id, "9.9.9")
    run = finish(proc, timeout=45.0)
    failures = check_console(run, [VERSION_LINE], "running_bump")
    if run["code"] == 0 or run["code"] is None:
        failures.append(f"running_bump: old build kept running (exit {run['code']})")
    if any(event.get("event") == "window_closed_cleanly" for event in run["events"]):
        failures.append("running_bump: the window closed itself; the kill-switch must end the process")
    log(f"    exit={run['code']} cmd={run['cmd_lines']!r}")
    panel.set_version(app_id, CLIENT_VERSION)
    return failures


def scenario_app_deleted(panel: Panel, app_id: str) -> list[str]:
    log("--- 5. application deleted: 'application deleted', no login page ---")
    panel.delete_application(app_id)
    proc = run_client(hold_seconds=2.0)
    run = finish(proc)
    failures = check_console(run, [DELETED_LINE], "app_deleted")
    if window_opened(run):
        failures.append("app_deleted: the main page opened for a deleted application")
    if refused_reason(run) not in ("APP_NOT_FOUND", "INVALID_APP"):
        failures.append(f"app_deleted: gate reason {refused_reason(run)!r}")
    log(f"    exit={run['code']} reason={refused_reason(run)} cmd={run['cmd_lines']!r}")
    return failures


# ---------------------------------------------------------------------------


def main() -> int:
    global PY
    PY = venv_python()
    log(f"python: {PY}")
    log(f"workdir: {WORK}")
    asyncio.run(seed_admin())
    log("schema + admin seeded")

    port = free_port()
    server = start_server(port)
    base = f"http://127.0.0.1:{port}"
    log(f"api up: {base} (api version {httpx.get(base + '/api/health').json().get('version')})")

    results: list[tuple[str, list[str]]] = []
    try:
        panel = Panel(base)
        panel.login()
        app_id, key_id, key_string = create_app_and_key(panel)
        log(f"panel created {app_id} with key {key_string}")

        pub_key = signing_public_key(base, app_id)
        write_client(base, app_id, pub_key)
        os.environ.update({
            "AKASH_LICENSE_KEY": key_string,
            "AKASH_USERNAME": USERNAME,
            "AKASH_DEVICE_ID": DEVICE_ID,
        })

        results.append(("login before window", scenario_login_ok(panel)))
        results.append(("version bump blocks login", scenario_version_bump_blocks_login(panel, app_id)))
        results.append(("paused key kills EXE", scenario_paused_key_kills_running_app(panel, key_id)))
        results.append(("version bump kills EXE", scenario_version_bump_kills_running_app(panel, app_id)))
        results.append(("deleted application", scenario_app_deleted(panel, app_id)))
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
        if os.environ.get("AKASH_SELFTEST_KEEP") == "1":
            log(f"workdir kept: {WORK}")
        else:
            shutil.rmtree(WORK, ignore_errors=True)

    failed = False
    print()
    for label, failures in results:
        print(f"  {'FAIL' if failures else 'ok  '}  {label}")
        for line in failures:
            failed = True
            print(f"        - {line}")
    print()
    if failed:
        log("SELFTEST FAILED")
        return 1
    log(f"SELFTEST PASSED - {len(results)} gate scenarios verified end to end")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
