"""Two-line console rule.

The owner's requirement is exact: the CMD/console may print only two things —
`new version updated` for a version bump and `application deleted` for a deleted
application. Every other rejection reason belongs inside the app window.

For those same two reasons the client also opens a real CMD notice window that
prints the banner plus both version numbers and closes itself after 4 seconds, so
a blocked launch explains itself. These tests execute the generated Python gate
for real (both rules are behaviour, not a comment) and assert on the generated
C++/C# text, which cannot be executed here.
"""

import sys
from pathlib import Path

import pytest

from app.page_builder import build_snippets

REPO_DIR = Path(__file__).resolve().parents[2]
CSHARP_SDK = REPO_DIR / "sdk-examples" / "csharp" / "AkashAuthClient.cs"

API_URL = "https://api.example.test"
APP_ID = "app_test"
VERSION = "1.0.0"
PUB_KEY = "ab" * 32

# The only two strings ever allowed to reach the console.
CONSOLE_LINES = {"new version updated", "application deleted"}

BANNER_REASONS = {
    "OUTDATED_VERSION": "new version updated",
    "VERSION_REQUIRED": "new version updated",
    "APP_NOT_FOUND": "application deleted",
    "INVALID_APP": "application deleted",
}

WINDOW_ONLY_REASONS = [
    "APP_DISABLED",
    "APP_SECRET_INVALID",
    "KEY_PAUSED",
    "KEY_INACTIVE",
    "KEY_BANNED",
    "KEY_EXPIRED",
    "KEY_DELETED",
    "KEY_NOW_INVALID",
    "INVALID_KEY",
    "DEVICE_BANNED",
    "DEVICE_MISMATCH",
    "SESSION_REVOKED",
    "SESSION_EXPIRED",
    "INVALID_SERVER_SIGNATURE",
]


def _snippet(filename: str, target: str) -> str:
    for item in build_snippets(target, api_url=API_URL, app_id=APP_ID, version=VERSION, pub_key=PUB_KEY):
        if item["filename"] == filename:
            return item["content"]
    raise AssertionError(f"{filename} not generated for {target}")


class _StubOS:
    """The real gate hard-exits with os._exit(1) - sys.exit() would only kill the
    scanner thread. Under pytest a real os._exit would kill the worker, so the
    executed namespace gets this swap that raises instead."""

    @staticmethod
    def _exit(code: int) -> None:
        raise SystemExit(code)

    # show_cmd() reads this for the AKASH_CMD_POPUP opt-out.
    environ: dict[str, str] = {}


class _StubSubprocess:
    """Records the notice window the gate would open, without touching a desktop."""

    CREATE_NEW_CONSOLE = 0x00000010

    def __init__(self) -> None:
        self.calls: list[tuple[list[str], dict]] = []

    def Popen(self, argv, **kwargs) -> None:  # noqa: N802 - mirrors subprocess.Popen
        self.calls.append((list(argv), kwargs))
        return None


class _StubSys:
    """Claims to be Windows so the CMD notice path is exercised on every host."""

    platform = "win32"
    stdout = sys.stdout
    stderr = sys.stderr


def _load_python_gate() -> dict:
    """Exec the generated gate module up to the network call."""
    source = _snippet("akash_main_gate.py", "python")
    body = source[: source.index("def unlock_main_page")]
    # The SDK import is irrelevant for the console rule and is not importable here.
    body = "\n".join(
        line for line in body.splitlines() if not line.startswith("from akash_auth_client")
    )
    namespace: dict = {}
    exec(compile(body, "akash_main_gate.py", "exec"), namespace)  # noqa: S102 - generated code we own
    stub = _StubSubprocess()
    namespace["os"] = _StubOS
    namespace["subprocess"] = stub
    namespace["sys"] = _StubSys
    namespace["spawn_calls"] = stub.calls
    return namespace


# ---------------------------------------------------------------------------
# Generated Python gate - executed
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("reason,expected", sorted(BANNER_REASONS.items()))
def test_python_gate_prints_only_the_operator_line(capsys, reason: str, expected: str) -> None:
    gate = _load_python_gate()
    with pytest.raises(SystemExit) as raised:
        gate["_kill_switch"](reason)
    assert raised.value.code == 1
    assert capsys.readouterr().out.strip() == expected


@pytest.mark.parametrize("reason", WINDOW_ONLY_REASONS)
def test_python_gate_stays_silent_for_window_reasons(capsys, reason: str) -> None:
    gate = _load_python_gate()
    with pytest.raises(SystemExit):
        gate["_kill_switch"](reason)
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""
    # the window still gets a human-readable line
    assert gate["window_text"](reason) not in ("", reason)
    assert gate["window_text"](reason) not in CONSOLE_LINES


def test_python_gate_console_surface_is_two_lines(capsys) -> None:
    gate = _load_python_gate()
    printed: list[str] = []
    for reason in [*BANNER_REASONS, *WINDOW_ONLY_REASONS, "SOMETHING_NEW"]:
        try:
            gate["_kill_switch"](reason)
        except SystemExit:
            pass
        printed.append(capsys.readouterr().out.strip())
    assert {line for line in printed if line} == CONSOLE_LINES


def test_python_gate_kills_the_process_not_just_the_thread() -> None:
    """os._exit, never sys.exit: the scanner callback runs in a worker thread."""
    source = _snippet("akash_main_gate.py", "python")
    kill = source[source.index("def _kill_switch"): source.index("def unlock_main_page")]
    code = kill.split('"""')[-1]  # drop the docstring, which explains the difference
    assert "os._exit(1)" in code
    assert "sys.exit" not in code
    assert "import os" in source[: source.index("def window_text")]


# ---------------------------------------------------------------------------
# CMD notice window - opens on the two banner reasons, closes itself after 4s
# ---------------------------------------------------------------------------


def test_python_gate_notice_window_holds_four_seconds_then_closes() -> None:
    gate = _load_python_gate()
    assert gate["CMD_HOLD_SECONDS"] == 4
    script = gate["cmd_script"]("OUTDATED_VERSION", "2.0.0")
    assert script is not None, "a refused build has to explain itself"
    assert script.startswith("title AKASH AUTH")
    assert "new version updated" in script
    assert "Current Version : 1.0.0" in script
    assert "Server Version  : 2.0.0" in script
    assert "Panel is updating" in script
    assert "timeout /t 4 /nobreak >nul" in script, "the window must close itself"
    assert script.endswith("exit")


def test_python_gate_notice_window_runs_detached_so_the_exe_dies_at_once() -> None:
    """cmd.exe is a child with its own console: the refused process never waits."""
    gate = _load_python_gate()
    with pytest.raises(SystemExit):
        gate["_kill_switch"]("OUTDATED_VERSION")
    assert len(gate["spawn_calls"]) == 1
    argv, kwargs = gate["spawn_calls"][0]
    assert argv[:2] == ["cmd.exe", "/c"]
    assert "new version updated" in argv[2]
    assert kwargs["creationflags"] == _StubSubprocess.CREATE_NEW_CONSOLE


@pytest.mark.parametrize("reason", WINDOW_ONLY_REASONS)
def test_python_gate_never_opens_a_cmd_window_for_a_window_reason(capsys, reason: str) -> None:
    gate = _load_python_gate()
    assert gate["cmd_script"](reason, "2.0.0") is None
    with pytest.raises(SystemExit):
        gate["_kill_switch"](reason)
    assert gate["spawn_calls"] == []
    captured = capsys.readouterr()
    assert captured.out == ""


def test_python_gate_deleted_app_notice_carries_only_its_own_banner() -> None:
    gate = _load_python_gate()
    script = gate["cmd_script"]("APP_NOT_FOUND", "")
    assert script is not None
    assert "application deleted" in script
    for token in ("paused", "banned", "revoked", "expired"):
        assert token not in script


def test_notice_window_strips_cmd_metacharacters_from_a_version() -> None:
    """The version string comes from a server field: it may never add commands."""
    gate = _load_python_gate()
    script = gate["cmd_script"]("OUTDATED_VERSION", "2.0.0 & del C:\\*")
    assert "& del" not in script
    assert "*" not in script
    assert script.count("&") == script.count(" & "), "only the joiners may survive"


def test_notice_window_stays_off_for_headless_runs() -> None:
    """AKASH_CMD_POPUP=0 keeps CI and the gate selftest off the desktop."""
    gate = _load_python_gate()
    _StubOS.environ["AKASH_CMD_POPUP"] = "0"
    try:
        gate["show_cmd"]("OUTDATED_VERSION", "2.0.0")
    finally:
        _StubOS.environ.pop("AKASH_CMD_POPUP", None)
    assert gate["spawn_calls"] == []


def test_python_gate_remembers_the_required_version_for_the_notice() -> None:
    gate = _load_python_gate()
    gate["remember_server_version"]({"required_version": "3.1.4"})
    assert "Server Version  : 3.1.4" in gate["cmd_script"]("VERSION_REQUIRED", "")


# ---------------------------------------------------------------------------
# Generated C++ gate - static text
# ---------------------------------------------------------------------------


def test_cpp_gate_cmd_line_is_limited_to_two_banners() -> None:
    source = _snippet("akash_main_gate.h", "cpp")
    assert "inline std::string cmd_line(const std::string& reason)" in source
    assert 'return "new version updated";' in source
    assert 'return "application deleted";' in source
    assert "return std::string();" in source  # everything else prints nothing

    body = source[source.index("inline std::string cmd_line"): source.index("inline void print_cmd")]
    literals = [token for token in ('"paused"', '"inactive"', '"key deleted"', '"blacklisted') if token in body]
    assert literals == [], f"window-only text leaked into cmd_line: {literals}"

    # the operator line is the only console write, and it goes through print_cmd
    assert "std::printf" in source[source.index("inline void print_cmd"):]
    assert 'printf("AKASH AUTH' not in source


def test_cpp_gate_routes_window_reasons_to_the_message_box() -> None:
    source = _snippet("akash_main_gate.h", "cpp")
    scanner = source[source.index("startMainPageScanner"):]
    assert "print_cmd(reason);" in scanner
    assert "MessageBoxA(nullptr, text.c_str()" in scanner
    assert "describe(reason)" in source
    assert "APP_NOT_FOUND" in source[source.index("inline bool fatal"): source.index("inline std::string reason_of")]


def test_cpp_entry_point_prints_through_the_gate() -> None:
    source = _snippet("main_entry.cpp", "cpp")
    assert "akash_gate::print_cmd(gate.reason);" in source
    assert "akash_gate::show_cmd(gate.reason);" in source
    assert "MessageBoxA(nullptr, akash_gate::describe(gate.reason)" in source


def test_cpp_gate_opens_a_self_closing_notice_window() -> None:
    source = _snippet("akash_main_gate.h", "cpp")
    assert "inline constexpr int cmd_hold_seconds = 4;" in source
    assert "inline std::string cmd_script(const std::string& reason" in source
    assert '" & timeout /t " + hold + " /nobreak >nul"' in source
    assert "CREATE_NEW_CONSOLE" in source
    assert "Panel is updating" in source
    assert 'if (banner.empty()) return std::string();' in source
    # both choke points route through the gate
    scanner = source[source.index("startMainPageScanner"):]
    assert "show_cmd(reason);" in scanner
    assert "window-only" in source  # the rule is written down where it is enforced


def test_cpp_gate_survives_the_sdk_exception() -> None:
    """verifyApplication()/authenticate() throw on a rejection; without the catch
    the reason never reaches print_cmd and "application deleted" is unprintable."""
    source = _snippet("akash_main_gate.h", "cpp")
    unlock = source[source.index("inline GateResult unlock("): source.index("}  // namespace akash_gate")]
    assert "} catch (const akash::AuthError& error) {" in unlock
    assert "out.reason = error.reason;" in unlock


def test_generated_csharp_gate_survives_the_sdk_exception() -> None:
    gate = _snippet("AkashMainGate.cs", "csharp")
    assert "catch (AuthException ex)" in gate
    assert "return new GateResult(false, ex.Reason" in gate
    # both calls are guarded - verify + authenticate
    assert gate.count("catch (AuthException ex)") >= 2


def test_python_gate_survives_the_sdk_exception() -> None:
    source = _snippet("akash_main_gate.py", "python")
    unlock = source[source.index("def unlock_main_page") :]
    assert "except AkashAuthError as exc:" in unlock
    assert unlock.count("print_cmd(exc.reason)") == 2


# ---------------------------------------------------------------------------
# Generated C# snippets + shipped C# SDK
# ---------------------------------------------------------------------------


def test_generated_csharp_gate_uses_the_kill_switch() -> None:
    gate = _snippet("AkashMainGate.cs", "csharp")
    assert "KillSwitch.Print(reason);" in gate
    assert "KillSwitch.ShowCmd(reason, AppVersion, ServerVersion);" in gate
    assert 'public const string AppVersion = "1.0.0";' in gate
    assert "MessageBox.Show(KillSwitch.Describe(reason)" in gate

    wiring = _snippet("MainForm.cs", "csharp")
    assert "KillSwitch.Print(gate.Reason);" in wiring
    assert "KillSwitch.ShowCmd(gate.Reason, AkashMainGate.AppVersion, AkashMainGate.ServerVersion);" in wiring
    assert "MessageBox.Show(KillSwitch.Describe(gate.Reason)" in wiring


def test_csharp_kill_switch_opens_a_self_closing_notice_window() -> None:
    source = CSHARP_SDK.read_text(encoding="utf-8")
    body = source[source.index("public static string CmdScript("):
                  source.index("public sealed class AuthException")]
    assert "public const int CmdHoldSeconds = 4;" in source
    assert "ConsoleBanner(reason)" in body, "only the two banners may open a window"
    assert '"paused"' not in body
    assert "timeout /t " in body
    assert "OperatingSystem.IsWindows()" in body
    assert "AKASH_CMD_POPUP" in body


def test_csharp_kill_switch_prints_only_two_lines() -> None:
    source = CSHARP_SDK.read_text(encoding="utf-8")
    print_body = source[source.index("public static void Print(string reason)"):
                        source.index("public sealed class AuthException")]
    assert 'Console.Error.WriteLine("AKASH AUTH: "' not in print_body
    assert "ConsoleBanner(reason)" in print_body
    assert print_body.count("Console.WriteLine") == 1

    banner = source[source.index("public static string ConsoleBanner(string reason)"):
                    source.index("public static bool HasConsoleBanner")]
    assert '"APP_NOT_FOUND" or "INVALID_APP" => APP_DELETED_BANNER' in banner
    assert '"KEY_PAUSED"' not in banner
    assert '"SESSION_REVOKED"' not in banner

    assert 'public const string APP_DELETED_BANNER = "application deleted";' in source
    assert '"APP_NOT_FOUND" => APP_DELETED_BANNER' in source

    fatal = source[source.index("public static bool IsFatal(string reason)"):
                   source.index("/// <summary>\n    /// Writes the operator line")]
    assert '"APP_NOT_FOUND" or "INVALID_APP" or "APP_DISABLED" => true' in fatal
