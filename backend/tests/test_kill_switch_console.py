"""Two-line console rule.

The owner's requirement is exact: the CMD/console may print only two things —
`new version updated` for a version bump and `application deleted` for a deleted
application. Every other rejection reason belongs inside the app window.

These tests execute the generated Python gate for real (the console rule is
behaviour, not a comment) and assert on the generated C++/C# text, which cannot
be executed here.
"""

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
    namespace["os"] = _StubOS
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
    assert "MessageBoxA(nullptr, akash_gate::describe(gate.reason)" in source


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
    assert "MessageBox.Show(KillSwitch.Describe(reason)" in gate

    wiring = _snippet("MainForm.cs", "csharp")
    assert "KillSwitch.Print(gate.Reason);" in wiring
    assert "MessageBox.Show(KillSwitch.Describe(gate.Reason)" in wiring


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
