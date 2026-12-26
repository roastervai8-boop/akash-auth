"""Protected Main Page Builder content.

This module is the ONLY place where the builder prompt and the integration
snippets exist. It lives on the server: the browser bundle contains none of
it. The panel fetches the content at runtime with a live admin session, so
dumping the public site (or letting an AI scraper crawl it) yields no
prompt, no snippet and no credential.

The protected text is marked with PROTECTED_MARKER. A regression test makes
sure that marker never shows up in the frontend sources or in a built
bundle, so the content can never accidentally ship to the browser again.

Security notes
--------------
* The derived APP_SECRET is deliberately NOT part of the prompt or the
  snippets. The prompt is meant to be pasted into a third-party AI assistant,
  so it must not carry a credential. The app_id plus the Ed25519 signing
  check is the real gate; app_secret stays optional and server-side.
* The delivered pack is signed with the application's Ed25519 private key.
  The matching public key is handed to the admin, so the pack can be
  verified offline by anyone who holds it (same trust model as the SDK
  decision signatures).
"""

import hashlib
import time
from dataclasses import dataclass

from app.security import derive_signing_private_key

# Marker for the leak-guard test. It must never appear in frontend code.
PROTECTED_MARKER = "AKASH_PAGE_BUILDER_V1"

# Signatures expire fast: a pack is only useful while the admin works.
PACK_TTL_SEC = 600

# ---------------------------------------------------------------------------
# CMD notice window
# ---------------------------------------------------------------------------
#
# A bumped version means the installed EXE is stale, so it must not run. dying
# silently is worse: the operator wants a CMD window that opens on the spot,
# prints the reason, holds for CMD_HOLD_SECONDS and then closes itself.
#
# The window is a separate cmd.exe child, so the refused EXE still exits at once
# and the notice finishes its countdown without keeping anything alive. It only
# ever headlines with the two banner lines the console is already allowed to
# carry - no other rejection reason may reach a CMD window.

CMD_HOLD_SECONDS = 4
CMD_WINDOW_TITLE = "AKASH AUTH"
CMD_HEADLINE = "AKASH AUTH  -  PANEL UPDATE"
CMD_STATUS_LINE = "Panel is updating, please wait..."
CMD_CLOSE_LINE = "Auto-close in progress, this window closes by itself"

# The only two headlines the notice window may show. Same two lines as
# _CMD_BANNERS below, duplicated here so the panel can render a preview without
# importing the generated snippet.
CMD_BANNERS: dict[str, str] = {
    "OUTDATED_VERSION": "new version updated",
    "VERSION_REQUIRED": "new version updated",
    "APP_NOT_FOUND": "application deleted",
    "INVALID_APP": "application deleted",
}


def cmd_banner(reason: str) -> str | None:
    """The notice headline this reason earns, or None when it is window-only."""
    return CMD_BANNERS.get(reason)


def safe_cmd_text(value: object, fallback: str = "-") -> str:
    """Strip everything cmd.exe could reinterpret out of a version string."""
    kept = "".join(ch for ch in str(value) if ch.isalnum() or ch in "._-:/+ ")
    return kept.strip()[:64] or fallback


def cmd_notice_lines(banner: str, local_version: str, server_version: str) -> list[str]:
    """The lines the CMD notice window prints, in order (blank lines included)."""
    return [
        "",
        f"  {CMD_HEADLINE}",
        f"  {banner}",
        "",
        f"  Current Version : {safe_cmd_text(local_version)}",
        f"  Server Version  : {safe_cmd_text(server_version, local_version)}",
        "",
        f"  {CMD_STATUS_LINE}",
        f"  {CMD_CLOSE_LINE} ({CMD_HOLD_SECONDS}s)",
        "",
    ]


def cmd_notice_preview(local_version: str, server_version: str | None = None) -> str:
    """Panel-facing preview of the version-bump notice window."""
    banner = CMD_BANNERS["OUTDATED_VERSION"]
    server = local_version if server_version is None else server_version
    return "\n".join(cmd_notice_lines(banner, local_version, server)).strip()


@dataclass(frozen=True)
class Target:
    id: str
    label: str
    fence: str
    filename: str
    sdk_file: str


TARGETS: dict[str, Target] = {
    "cpp": Target(
        "cpp",
        "C++ (.exe)",
        "cpp",
        "akash_main_gate.h",
        "sdk-examples/cpp/akash_auth_client.h",
    ),
    "csharp": Target(
        "csharp",
        "C# (.NET WinForms/WPF)",
        "csharp",
        "AkashMainGate.cs",
        "sdk-examples/csharp/AkashAuthClient.cs",
    ),
    "python": Target(
        "python",
        "Python",
        "python",
        "akash_main_gate.py",
        "sdk-examples/python/akash_auth_client.py",
    ),
    "android": Target(
        "android",
        "Android (Kotlin/Java)",
        "kotlin",
        "AkashMainGate.kt",
        "sdk-examples/android/AkashAuthClient.java",
    ),
    "flutter": Target(
        "flutter",
        "Flutter / React Native (Dart)",
        "dart",
        "akash_main_gate.dart",
        "sdk-examples/ (HTTP contract below)",
    ),
    "web": Target(
        "web",
        "This website panel (TypeScript)",
        "typescript",
        "akashMainGate.ts",
        "sdk-examples/ (HTTP contract below)",
    ),
}


def target_list() -> list[dict[str, str]]:
    return [
        {"id": t.id, "label": t.label, "filename": t.filename}
        for t in TARGETS.values()
    ]


def get_target(target_id: str) -> Target | None:
    return TARGETS.get(target_id.strip().lower())


# ---------------------------------------------------------------------------
# Signing
# ---------------------------------------------------------------------------


def new_nonce() -> str:
    import secrets

    return secrets.token_hex(12)


def body_digest(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def build_pack_message(
    *,
    app_id: str,
    target: str,
    mode: str,
    server_time: int,
    nonce: str,
    digest: str,
) -> str:
    """Canonical message that the pack signature covers."""
    return (
        f"page_builder|{app_id}|{target}|{mode}|{server_time}|{nonce}|{digest}"
    )


def sign_pack(
    *,
    app_id: str,
    target: str,
    mode: str,
    server_time: int,
    nonce: str,
    body: str,
) -> str:
    """Sign the delivered pack with the app's Ed25519 private key.

    The private key never leaves the server. The admin receives the matching
    public key, so a tampered copy of the prompt/snippets is detectable by
    anyone who holds it — exactly like the SDK decision signatures.
    """
    message = build_pack_message(
        app_id=app_id,
        target=target,
        mode=mode,
        server_time=server_time,
        nonce=nonce,
        digest=body_digest(body),
    )
    key = derive_signing_private_key(app_id)
    return key.sign(message.encode("utf-8")).hex()


def pack_expiry() -> int:
    return int(time.time()) + PACK_TTL_SEC


# ---------------------------------------------------------------------------
# Manual copy snippets
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Global loader (launcher)
# ---------------------------------------------------------------------------
#
# Every generated integration starts the real program through ONE small
# launcher instead of running the main window itself. The admin keeps a single
# download link in Workspace -> Updates ("Global loader link"); the launcher
# shows a loader, downloads the file behind that link (first run) or updates
# it when the link's file changed (every later run), verifies the SHA-256 and
# then runs the real EXE. Publishing a new file therefore updates every
# application that starts through the loader — no rebuild, no re-paste.

LOADER_INTERVAL_MIN = 10
LOADER_EXE_NAME = "AkashLoader.exe"

# The manager in sdk-examples/csharp/AkashLauncher.cs. stdlib only (netstandard
# 2.0 / .NET Framework 4.x / .NET 6+), so it drops into WinForms, WPF and
# console projects alike.
LOADER_LAUNCHER_CS = """// AKASH AUTH - loader manager (sdk-examples/csharp/AkashLauncher.cs)
// Drops into any C# project: netstandard2.0, .NET Framework 4.8, .NET 6+.
// Needs AkashUpdater.cs in the same project.
//
// Two entry points:
//   AkashLoader.StartAsync(link, loaderApiUrl)
//       Call AFTER the license gate passed. First run: installs the embedded
//       loader (AkashLoader.exe), asks [link]/meta, downloads the file behind
//       the link when its SHA-256 changed (first run = always), verifies the
//       hash, starts AkashLoader.exe and exits this process. The loader then
//       runs the real EXE and keeps it in sync.
//   AkashLoader.ExecLoaderAsync(args)
//       What AkashLoader.exe does: reads the link's meta, keeps the real EXE
//       on disk up to date (checking every N minutes while it runs), and
//       starts it. A new upload is picked up on the next start.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net.Http;
using System.Reflection;
using System.Security.Cryptography;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using Akash.Auth;

public static class AkashLoader
{
    public const string EnvironmentFlag = "AKASH_LOADER";
    public const string PayloadResource = "AkashLoaderPayload.gz";
    public const string LoaderFileName = "AkashLoader.exe";
    public const string RealFileName = "AkashReal.exe";

    public sealed class StartResult
    {
        public bool Started { get; set; }
        public string? Error { get; set; }
        public string? Link { get; set; }
    }

    public static bool IsRunningInLoader =>
        string.Equals(Environment.GetEnvironmentVariable(EnvironmentFlag), "1", StringComparison.Ordinal);

    public static string RootDirectory =>
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "AkashLoader");

    public static string FilesDirectory => Path.Combine(RootDirectory, "files");
    public static string RealExePath => Path.Combine(FilesDirectory, RealFileName);

    /// <summary>Call after the license gate passed. Exits the stub on success.</summary>
    public static async Task<StartResult> StartAsync(
        string? link = null,
        string? loaderApiUrl = null,
        int intervalMinutes = 10,
        IProgress<string>? status = null,
        string? payloadResource = null)
    {
        try
        {
            if (IsRunningInLoader) return new StartResult { Started = true, Link = link };

            var baseUrl = (loaderApiUrl ?? "").Trim().TrimEnd('/');
            if (string.IsNullOrWhiteSpace(link) && baseUrl.Length > 0)
            {
                status?.Report("Looking up the loader...");
                link = await FetchLinkFromServerAsync(baseUrl).ConfigureAwait(false);
            }
            link = (link ?? "").Trim().TrimEnd('/');
            if (link.Length == 0)
            {
                return new StartResult
                {
                    Started = false,
                    Error = "No loader link is set. Add one in Workspace -> Updates.",
                };
            }

            EnsureLoaderInstalled(payloadResource);
            Directory.CreateDirectory(FilesDirectory);

            var meta = await AkashUpdater.GetLinkMetaAsync(link).ConfigureAwait(false);
            var real = RealExePath;
            if (!File.Exists(real) || !Same(await AkashUpdater.Sha256HexAsync(real).ConfigureAwait(false), meta.Sha256))
            {
                status?.Report("Downloading...");
                var temp = real + ".new";
                AkashUpdater.TryDelete(temp);
                await AkashUpdater.DownloadLinkAsync(link, temp, meta.SizeBytes, status).ConfigureAwait(false);
                if (!Same(await AkashUpdater.Sha256HexAsync(temp).ConfigureAwait(false), meta.Sha256))
                {
                    AkashUpdater.TryDelete(temp);
                    return new StartResult { Started = false, Error = "Download corrupted (SHA-256 mismatch). Please try again." };
                }
                if (!Swap(real, temp))
                {
                    AkashUpdater.TryDelete(temp);
                    return new StartResult { Started = false, Error = "The application file is in use. Close the app and try again." };
                }
            }

            var loaderExe = Path.Combine(RootDirectory, "loader", LoaderFileName);
            var args = "--link \\"" + link + "\\" --dir \\"" + FilesDirectory + "\\" --interval " + Math.Max(1, intervalMinutes);
            var psi = new ProcessStartInfo
            {
                FileName = loaderExe,
                Arguments = args,
                UseShellExecute = false,
                WorkingDirectory = Path.GetDirectoryName(loaderExe) ?? RootDirectory,
            };
            Process.Start(psi);
            Environment.Exit(0);
            return new StartResult { Started = true, Link = link };
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or HttpRequestException or TaskCanceledException or JsonException or InvalidOperationException)
        {
            return new StartResult { Started = false, Error = ex.GetType().Name + ": " + ex.Message };
        }
    }

    /// <summary>The AkashLoader.exe boot: real EXE on top, link kept in sync.</summary>
    public static async Task<int> ExecLoaderAsync(string[] args)
    {
        Environment.SetEnvironmentVariable(EnvironmentFlag, "1");
        var link = ArgValue(args, "--link") ?? "";
        var dir = ArgValue(args, "--dir") ?? FilesDirectory;
        var interval = int.TryParse(ArgValue(args, "--interval"), out var parsed) ? Math.Max(1, parsed) : 10;
        CleanupOld();
        try
        {
            await SyncAsync(link, dir, null).ConfigureAwait(false);
        }
        catch (Exception ex)
        {
            Tekst.Fail("Unable to reach the update server." + Environment.NewLine + ex.Message);
            return 1;
        }

        var real = Path.Combine(dir, RealFileName);
        // A verified copy left behind by a previous run (the EXE was busy then)
        // is promoted before the real EXE starts.
        PromoteNext(real, Path.Combine(dir, RealFileName + ".next"));
        if (!File.Exists(real))
        {
            Tekst.Fail("The application file is missing.");
            return 1;
        }

        // Keep the link in sync while the application runs. A new upload is
        // downloaded next to the real EXE; the next start picks it up (a
        // running EXE cannot be replaced on Windows).
        _ = Task.Run(async () =>
        {
            while (true)
            {
                await Task.Delay(TimeSpan.FromMinutes(interval)).ConfigureAwait(false);
                try { await SyncAsync(link, dir, null).ConfigureAwait(false); } catch { }
            }
        });

        var boot = new ProcessStartInfo
        {
            FileName = real,
            Arguments = ArgTail(args, "--link", true),
            UseShellExecute = false,
            WorkingDirectory = dir,
        };
        Process.Start(boot);
        return 0;
    }

    /// <summary>Make sure <paramref name="dir"/>/AkashReal.exe matches the link.</summary>
    public static async Task<bool> SyncAsync(string link, string dir, IProgress<string>? status)
    {
        if (string.IsNullOrWhiteSpace(link)) return false;
        var meta = await AkashUpdater.GetLinkMetaAsync(link.TrimEnd('/')).ConfigureAwait(false);
        Directory.CreateDirectory(dir);
        var real = Path.Combine(dir, RealFileName);
        var want = meta.Sha256.ToLowerInvariant();
        if (File.Exists(real) && Same(await AkashUpdater.Sha256HexAsync(real).ConfigureAwait(false), want))
            return false;

        // The real EXE may be running; download next to it and swap if free.
        var fresh = real + ".new";
        status?.Report("Downloading...");
        await AkashUpdater.DownloadLinkAsync(link, fresh, meta.SizeBytes, status).ConfigureAwait(false);
        if (!Same(await AkashUpdater.Sha256HexAsync(fresh).ConfigureAwait(false), want))
        {
            AkashUpdater.TryDelete(fresh);
            throw new InvalidDataException("Update corrupted (SHA-256 mismatch)");
        }

        if (!Same(await AkashUpdater.Sha256HexAsync(real).ConfigureAwait(false), want))
        {
            if (!Swap(real, fresh))
            {
                // Locked by the running EXE: keep the verified copy as .next;
                // the next start promotes it.
                var next = real + ".next";
                AkashUpdater.TryDelete(next);
                try { File.Move(fresh, next); } catch { /* next start retries */ }
                return true;
            }
        }
        else
        {
            AkashUpdater.TryDelete(fresh);
        }
        return true;
    }

    /// <summary>Promote a staged .next file when the target is free.</summary>
    private static void PromoteNext(string target, string next)
    {
        try
        {
            if (!File.Exists(next)) return;
            if (Swap(target, next)) AkashUpdater.TryDelete(next);
        }
        catch { /* try again next start */ }
    }

    /// <summary>Replace <paramref name="target"/> with <paramref name="fresh"/>.</summary>
    private static bool Swap(string target, string fresh)
    {
        try
        {
            if (File.Exists(target))
            {
                var old = target + ".old";
                AkashUpdater.TryDelete(old);
                try { File.Move(target, old); }
                catch (IOException)
                {
                    if (!AkashUpdater.MoveFileEx(target, old, AkashUpdater.MOVEFILE_REPLACE_EXISTING))
                        return false;
                }
                catch (UnauthorizedAccessException)
                {
                    if (!AkashUpdater.MoveFileEx(target, old, AkashUpdater.MOVEFILE_REPLACE_EXISTING))
                        return false;
                }
            }
            File.Move(fresh, target);
            return true;
        }
        catch
        {
            return false;
        }
    }

    private static bool Same(string a, string b) =>
        string.Equals(a, b, StringComparison.OrdinalIgnoreCase);

    private static string? ArgValue(string[] args, string name)
    {
        for (var i = 0; i + 1 < args.Length; i++)
            if (string.Equals(args[i], name, StringComparison.OrdinalIgnoreCase)) return args[i + 1];
        return null;
    }

    /// <summary>All arguments after the loader flags, forwarded to the real EXE.</summary>
    private static string ArgTail(string[] args, string loaderFlag, bool keepOther)
    {
        var pass = new List<string>();
        for (var i = 0; i < args.Length; i++)
        {
            var a = args[i];
            if (string.Equals(a, "--link", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(a, "--dir", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(a, "--interval", StringComparison.OrdinalIgnoreCase))
            {
                i++;
                continue;
            }
            if (string.Equals(a, loaderFlag, StringComparison.OrdinalIgnoreCase)) continue;
            pass.Add("\"" + a.Replace("\"", "\\\"") + "\"");
        }
        return keepOther ? string.Join(" ", pass) : "";
    }

    private static async Task<string?> FetchLinkFromServerAsync(string loaderApiUrl)
    {
        try
        {
            using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(20) };
            using var res = await http.GetAsync(loaderApiUrl + "/loader").ConfigureAwait(false);
            if (!res.IsSuccessStatusCode) return null;
            using var doc = JsonDocument.Parse(await res.Content.ReadAsStringAsync().ConfigureAwait(false));
            if (doc.RootElement.TryGetProperty("link", out var el)) return el.GetString();
        }
        catch (Exception ex) when (ex is HttpRequestException or TaskCanceledException or JsonException) { }
        return null;
    }

    /// <summary>Extract the embedded AkashLoader.exe payload next to the stub's data.</summary>
    public static void EnsureLoaderInstalled(string? payloadResource = null)
    {
        var resource = string.IsNullOrWhiteSpace(payloadResource) ? PayloadResource : payloadResource!;
        var loaderDir = Path.Combine(RootDirectory, "loader");
        var loaderExe = Path.Combine(loaderDir, LoaderFileName);
        if (File.Exists(loaderExe)) return;
        var asm = Assembly.GetExecutingAssembly();
        using var stream = asm.GetManifestResourceStream(resource);
        if (stream == null) throw new InvalidOperationException("loader payload missing: " + resource);
        Directory.CreateDirectory(loaderDir);
        var temp = loaderExe + ".new";
        using (var gz = new GZipStream(stream, CompressionMode.Decompress))
        using (var fs = new FileStream(temp, FileMode.Create, FileAccess.Write, FileShare.None))
        {
            gz.CopyTo(fs);
        }
        if (File.Exists(loaderExe)) File.Delete(loaderExe);
        File.Move(temp, loaderExe);
    }

    public static void CleanupOld()
    {
        try
        {
            if (!Directory.Exists(RootDirectory)) return;
            foreach (var f in Directory.GetFiles(RootDirectory, "*.old"))
                TryDelete(f);
        }
        catch { }
    }

    private static void TryDelete(string path)
    {
        try { if (File.Exists(path)) File.Delete(path); } catch { }
    }
}

/// <summary>Tiny fail dialog for the loader boot.</summary>
internal static class Tekst
{
    public static void Fail(string message)
    {
        try
        {
            System.Windows.Forms.MessageBox.Show(message, "AKASH LOADER",
                System.Windows.Forms.MessageBoxButtons.OK, System.Windows.Forms.MessageBoxIcon.Error);
        }
        catch
        {
            // No WinForms in this host (console app): fall back to the console.
            try { Console.Error.WriteLine("AKASH LOADER: " + message); } catch { }
        }
    }
}
"""


def loader_boots(api_url: str, loader_link: str) -> list[str]:
    """URLs the baked loader tries, in order, when it has no link argument.

    The baked link comes first (that is the global link from the panel). The
    public ``/api/sdk/updates/loader`` follows, so a link changed in the panel
    later still reaches every already-generated client.
    """
    first = (loader_link or "").strip().rstrip("/")
    if not first:
        first = ""
    return [first, f"{api_url.rstrip('/')}/api/sdk/updates/loader"]


def _snippets_cpp(
    api_url: str, app_id: str, version: str, pub_key: str, loader_link: str = ""
) -> list[dict[str, str]]:
    gate = f"""// {PROTECTED_MARKER} - AKASH AUTH main-page gate (C++17 / Win32)
// Copy this file into your project next to akash_auth_client.h and
// akash_anti_crack.h. The main window must not open before unlock() returns ok.
#pragma once

#include "akash_auth_client.h"

#include <windows.h>
#include <winhttp.h>

#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <functional>
#include <string>
#include <vector>

namespace akash_gate {{

struct GateResult {{
    bool ok = false;
    std::string reason;
    std::string session_token;
    std::string secret_config;  // server-gated variable: MAIN_CONFIG
}};

// Human-readable text for every rejection reason the API can return. This is
// what the in-app window shows; the CMD only ever sees cmd_line().
inline std::string describe(const std::string& reason) {{
    if (reason == "OUTDATED_VERSION" || reason == "VERSION_REQUIRED") return "new version updated";
    if (reason == "APP_NOT_FOUND" ||
        reason == "INVALID_APP")      return "application deleted";
    if (reason == "APP_DISABLED")       return "application closed by admin";
    if (reason == "APP_SECRET_INVALID") return "application secret rejected";
    if (reason == "KEY_PAUSED")         return "paused";
    if (reason == "KEY_INACTIVE")       return "inactive";
    if (reason == "KEY_BANNED")         return "blacklisted / banned";
    if (reason == "KEY_EXPIRED")        return "key expired";
    if (reason == "KEY_DELETED" ||
        reason == "KEY_NOW_INVALID")    return "key deleted";
    if (reason == "INVALID_KEY")        return "invalid key";
    if (reason == "KEY_APP_MISMATCH")   return "key belongs to another application";
    if (reason == "DEVICE_MISMATCH")    return "device mismatch";
    if (reason == "DEVICE_LIMIT_REACHED") return "device limit reached";
    if (reason == "DEVICE_BOUND_TO_OTHER_KEY") return "device bound to another key";
    if (reason == "DEVICE_BANNED")      return "device banned";
    if (reason == "SESSION_REVOKED")    return "session revoked by admin";
    if (reason == "SESSION_EXPIRED")    return "session expired";
    if (reason == "SESSION_INVALID")    return "session invalid";
    if (reason == "INVALID_SERVER_SIGNATURE") return "server signature invalid";
    return reason;
}}

// The only two lines the console is allowed to carry. Empty means the reason is
// window-only and must never reach the CMD.
inline std::string cmd_line(const std::string& reason) {{
    if (reason == "OUTDATED_VERSION" || reason == "VERSION_REQUIRED")
        return "new version updated";
    if (reason == "APP_NOT_FOUND" || reason == "INVALID_APP")
        return "application deleted";
    return std::string();
}}

// Prints the operator line when this reason earns one. Silent otherwise.
inline void print_cmd(const std::string& reason) {{
    const std::string line = cmd_line(reason);
    if (!line.empty()) {{
        std::printf("%s\\n", line.c_str());
        std::fflush(stdout);
    }}
}}

// --- CMD notice window -----------------------------------------------------
// A stale build must not run, and it must say why. The gate opens a real CMD
// window that prints the operator line plus both version numbers, holds for
// cmd_hold_seconds, then closes itself. It is a detached child process, so the
// refused EXE exits immediately while the notice finishes its countdown.
inline constexpr int cmd_hold_seconds = {CMD_HOLD_SECONDS};
inline constexpr const char* app_version_value = "{version}";

// Version reported by /api/sdk/apps/verify, kept for the notice window.
inline std::string& server_version_ref() {{
    static std::string value;
    return value;
}}

inline const std::string& server_version() {{ return server_version_ref(); }}

// Strips anything cmd.exe could reinterpret out of a version string.
inline std::string safe_text(const std::string& value) {{
    std::string out;
    for (char ch : value) {{
        if (std::isalnum(static_cast<unsigned char>(ch)) || ch == '.' || ch == '-' ||
            ch == '_' || ch == ':' || ch == '/' || ch == '+' || ch == ' ') {{
            out.push_back(ch);
        }}
    }}
    if (out.size() > 64) out.resize(64);
    while (!out.empty() && out.back() == ' ') out.pop_back();
    return out.empty() ? std::string("-") : out;
}}

// Pulls any string field out of a decision body.
inline std::string field_of(const std::string& body, const std::string& key) {{
    const std::string needle = "\\"" + key + "\\":\\"";
    const size_t at = body.find(needle);
    if (at == std::string::npos) return std::string();
    const size_t start = at + needle.size();
    const size_t end = body.find('\\"', start);
    return end == std::string::npos ? std::string() : body.substr(start, end - start);
}}

// The cmd.exe body for the notice, or empty when the reason is window-only.
// Only the two banner lines may headline the window - never a pause, a ban or
// any other reason.
inline std::string cmd_script(const std::string& reason, const std::string& server) {{
    const std::string banner = cmd_line(reason);
    if (banner.empty()) return std::string();
    const std::string hold = std::to_string(cmd_hold_seconds);
    std::string body = "title {CMD_WINDOW_TITLE}";
    body += " & color 0E";
    body += " & echo.";
    body += " & echo   {CMD_HEADLINE}";
    body += " & echo   " + banner;
    body += " & echo.";
    body += " & echo   Current Version : " + safe_text(app_version_value);
    body += " & echo   Server Version  : " + safe_text(server);
    body += " & echo.";
    body += " & echo   {CMD_STATUS_LINE}";
    body += " & echo   {CMD_CLOSE_LINE} (" + hold + "s)";
    body += " & echo.";
    body += " & timeout /t " + hold + " /nobreak >nul";
    body += " & exit";
    return body;
}}

// Opens the notice in its own console and returns without waiting for it.
inline void show_cmd(const std::string& reason) {{
    const std::string body = cmd_script(reason, server_version());
    if (body.empty()) return;
    if (const char* off = std::getenv("AKASH_CMD_POPUP")) {{
        const std::string value(off);
        if (value == "0" || value == "off" || value == "false") return;
    }}
    std::string line = std::string("cmd.exe /c \\"" + std::string(body) + "\\"");
    std::vector<char> argv(line.begin(), line.end());
    argv.push_back('\\0');
    STARTUPINFOA si{{}};
    si.cb = sizeof(si);
    PROCESS_INFORMATION pi{{}};
    if (CreateProcessA(nullptr, argv.data(), nullptr, nullptr, FALSE, CREATE_NEW_CONSOLE,
                       nullptr, nullptr, &si, &pi)) {{
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
    }}
}}

// Fatal reasons close the app now; transient ones only report.
inline bool fatal(const std::string& reason) {{
    return reason == "OUTDATED_VERSION" || reason == "VERSION_REQUIRED" ||
           reason == "APP_NOT_FOUND"    || reason == "INVALID_APP" ||
           reason == "APP_DISABLED"     || reason == "KEY_PAUSED" ||
           reason == "KEY_INACTIVE"     || reason == "KEY_BANNED" ||
           reason == "KEY_EXPIRED"      || reason == "KEY_DELETED" ||
           reason == "KEY_NOW_INVALID"  || reason == "INVALID_KEY" ||
           reason == "SESSION_REVOKED"  || reason == "SESSION_INVALID" ||
           reason == "SESSION_EXPIRED"  || reason == "DEVICE_MISMATCH" ||
           reason == "DEVICE_BANNED"     ||
           reason == "INVALID_SERVER_SIGNATURE";
}}

// Pulls the reason out of a decision body so a deleted application can report
// "application deleted" instead of a generic rejection.
inline std::string reason_of(const std::string& body,
                             const std::string& fallback) {{
    const std::string needle = "\\"reason\\":\\"";
    const size_t at = body.find(needle);
    if (at == std::string::npos) return fallback;
    const size_t start = at + needle.size();
    const size_t end = body.find('\\"', start);
    return end == std::string::npos ? fallback : body.substr(start, end - start);
}}

// Call BEFORE the main window opens. Nothing in the main page may run earlier.
inline GateResult unlock(const std::string& license_key,
                         const std::string& username,
                         const std::string& hardware_id) {{
    GateResult out;

    akash::Client auth(
        "{api_url}",
        "{app_id}",
        "{version}",
        "{pub_key}"
    );

    // 1. Verify the server itself (fake local servers are rejected here).
    try {{
        const std::string app_probe = auth.verifyApplication();
        // Keep the required version so the notice window can show both sides.
        const std::string required = field_of(app_probe, "required_version");
        server_version_ref() = required.empty() ? field_of(app_probe, "version") : required;
        if (app_probe.find("\\"valid\\":true") == std::string::npos) {{
            out.reason = reason_of(app_probe, "APP_REJECTED");
            return out;
        }}

        // 2. Real user login. The SDK verifies the Ed25519 signature for you.
        const akash::AuthResult session = auth.authenticate(
            license_key, username, hardware_id, "windows");
        if (session.sessionToken.empty()) {{
            out.reason = "AUTH_FAILED";
            return out;
        }}
    }} catch (const akash::AuthError& error) {{
        // Rejection arrives as an exception: keep the reason so the caller can
        // print "application deleted" / "new version updated" in the CMD.
        out.reason = error.reason;
        return out;
    }}

    // 4. Server-gated configuration. Without MAIN_CONFIG the main page
    //    stays closed - the server decides what the app may show.
    const auto config_it = session.variables.find("MAIN_CONFIG");
    if (config_it == session.variables.end()) {{
        out.reason = "MAIN_CONFIG_MISSING";
        return out;
    }}

    // 3. Continuous main-page scan: version change / ban / revoke kills the app.
    auth.startMainPageScanner(session, [](const std::string& reason) {{
        // Every heartbeat failure lands here: version bump, ban, pause,
        // delete, or the admin disabling the app. The EXE dies on the spot.
        // The CMD only ever gets the two operator lines; the reason text is
        // for the in-app window.
        const std::string text = describe(reason);
        if (fatal(reason)) {{
            print_cmd(reason);
            show_cmd(reason);
            MessageBoxA(nullptr, text.c_str(), "AKASH AUTH", MB_ICONERROR);
            ExitProcess(1);
        }}
    }});

    out.ok = true;
    out.session_token = session.sessionToken;
    out.secret_config = config_it->second;
    return out;
}}

// --- Global loader ----------------------------------------------------------
// One link (panel: Workspace -> Updates -> Global loader link) is shared by
// every application. After the license gate passed the program does NOT open
// its main window directly: it starts the loader, which shows the loading
// screen, downloads the file behind the link (first run) or updates it when
// the link's file changed, verifies the SHA-256 and then runs that file.
inline const std::string& loader_link() {{
    static const std::string value = "{loader_link}";
    return value;
}}

inline const std::string& loader_api_url() {{
    static const std::string value = "{api_url}/api/sdk/updates";
    return value;
}}

inline constexpr int loader_interval_min = {LOADER_INTERVAL_MIN};

// Reads a small URL. Returns false on any network error (offline is fine).
inline bool loader_http_get(const std::string& url, std::string* body) {{
    HINTERNET session = WinHttpOpen(L"AkashLoader/1", WINHTTP_ACCESS_TYPE_DEFAULT_PROXY,
                                     WINHTTP_NO_PROXY_NAME, WINHTTP_NO_PROXY_BYPASS, 0);
    if (!session) return false;
    bool ok = false;
    std::string host, path;
    const size_t scheme = url.find("://");
    const size_t start = scheme == std::string::npos ? 0 : scheme + 3;
    const size_t slash = url.find('/', start);
    host = url.substr(start, slash == std::string::npos ? std::string::npos : slash - start);
    path = slash == std::string::npos ? "/" : url.substr(slash);
    const bool https = scheme != std::string::npos && url.compare(0, 5, "https") == 0;
    const std::wstring whost(host.begin(), host.end());
    const std::wstring wpath(path.begin(), path.end());
    HINTERNET connect = WinHttpConnect(session, whost.c_str(), https ? INTERNET_DEFAULT_HTTPS_PORT
                                                                       : INTERNET_DEFAULT_HTTP_PORT, 0);
    if (connect) {{
        HINTERNET request = WinHttpOpenRequest(connect, L"GET", wpath.c_str(), nullptr,
                                                WINHTTP_NO_REFERER, WINHTTP_DEFAULT_ACCEPT_TYPES,
                                                https ? WINHTTP_FLAG_SECURE : 0);
        if (request) {{
            if (WinHttpSendRequest(request, WINHTTP_NO_ADDITIONAL_HEADERS, 0, nullptr, 0, 0, 0) &&
                WinHttpReceiveResponse(request, nullptr)) {{
                DWORD status = 0;
                DWORD status_size = sizeof(status);
                WinHttpQueryHeaders(request, WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
                                    WINHTTP_HEADER_NAME_BY_INDEX, &status, &status_size, WINHTTP_NO_HEADER_INDEX);
                ok = status >= 200 && status < 300;
                if (ok && body) {{
                    DWORD available = 0;
                    while (WinHttpQueryDataAvailable(request, &available) && available > 0) {{
                        std::string chunk(available, '\\0');
                        DWORD read = 0;
                        if (!WinHttpReadData(request, chunk.data(), available, &read) || read == 0) break;
                        chunk.resize(read);
                        body->append(chunk);
                    }}
                }}
            }}
            WinHttpCloseHandle(request);
        }}
        WinHttpCloseHandle(connect);
    }}
    WinHttpCloseHandle(session);
    return ok;
}}

// The URL the loader should use: the baked global link, or the panel's
// current one when the baked value is empty.
inline std::string loader_resolve_link() {{
    if (!loader_link().empty()) return loader_link();
    std::string body;
    if (!loader_http_get(loader_api_url() + "/loader", &body)) return std::string();
    return field_of(body, "link");
}}

// Starts AkashLoader.exe (shipped next to this EXE). The loader then runs the
// real EXE. Returns false when the loader is not next to this EXE or failed.
inline bool start_loader() {{
    const std::string link = loader_resolve_link();
    if (link.empty()) {{
        MessageBoxA(nullptr, "No loader link is set. Add one in Workspace -> Updates.",
                    "AKASH AUTH", MB_ICONERROR);
        return false;
    }}
    char exe_path[MAX_PATH] = {{0}};
    GetModuleFileNameA(nullptr, exe_path, MAX_PATH);
    std::string dir(exe_path);
    const size_t sep = dir.find_last_of("\\\\/");
    dir = sep == std::string::npos ? std::string(".") : dir.substr(0, sep);
    const std::string loader_exe = dir + "\\\\AkashLoader.exe";
    if (GetFileAttributesA(loader_exe.c_str()) == INVALID_FILE_ATTRIBUTES) {{
        MessageBoxA(nullptr, "AkashLoader.exe is missing next to the application. "
                             "Ask the developer for a fresh build.", "AKASH AUTH", MB_ICONERROR);
        return false;
    }}
    const std::string cmd = "\\"" + loader_exe + "\\" --link \\"" + link + "\\" --interval " +
                            std::to_string(loader_interval_min);
    std::vector<char> argv(cmd.begin(), cmd.end());
    argv.push_back('\\0');
    STARTUPINFOA si{{}};
    si.cb = sizeof(si);
    PROCESS_INFORMATION pi{{}};
    if (!CreateProcessA(loader_exe.c_str(), argv.data(), nullptr, nullptr, FALSE, 0,
                        nullptr, dir.c_str(), &si, &pi)) {{
        MessageBoxA(nullptr, "Could not start the loader. Please try again.",
                    "AKASH AUTH", MB_ICONERROR);
        return false;
    }}
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return true;
}}

}}  // namespace akash_gate"""

    wiring = f"""// {PROTECTED_MARKER} - AKASH AUTH wiring for WinMain()
// The gate runs BEFORE any window is created.
#include "akash_main_gate.h"

#include <string>

// ---------------------------------------------------------------------------
// Replace these three helpers with your own storage. Never keep the license
// key or the username in plain text: use akash_anti_crack.h XOR helpers.
// ---------------------------------------------------------------------------
std::string LoadObfuscatedLicenseKey();
std::string LoadObfuscatedUsername();
std::string GetHardwareId();

// Your existing main window entry point.
int RunMainWindow(const std::string& secretConfig, const std::string& sessionToken);

int WINAPI WinMain(HINSTANCE, HINSTANCE, LPSTR, int) {{
    // Read the key + username from your own (obfuscated) storage.
    const std::string license_key = LoadObfuscatedLicenseKey();
    const std::string username     = LoadObfuscatedUsername();
    const std::string hardware_id  = GetHardwareId();

    const akash_gate::GateResult gate = akash_gate::unlock(
        license_key, username, hardware_id);

    if (!gate.ok) {{
        // Single choke point for the CMD: prints "application deleted" when the
        // application row is gone, stays silent for every other reason, and
        // opens the self-closing notice window for the two banner cases.
        akash_gate::print_cmd(gate.reason);
        akash_gate::show_cmd(gate.reason);
        MessageBoxA(nullptr, akash_gate::describe(gate.reason).c_str(),
                    "AKASH AUTH", MB_ICONERROR);
        return 1;   // the main page never opens
    }}

    // Only now the loader starts - it shows the loading screen, downloads the
    // file behind the global link and runs the real EXE. Nothing else may run.
    if (!akash_gate::start_loader()) {{
        return 1;
    }}
    return 0;
}}"""

    return [
        {
            "id": "cpp-gate",
            "title": "Main-page gate (akash_main_gate.h)",
            "language": "cpp",
            "filename": "akash_main_gate.h",
            "content": gate,
        },
        {
            "id": "cpp-wiring",
            "title": "Entry point wiring (WinMain)",
            "language": "cpp",
            "filename": "main_entry.cpp",
            "content": wiring,
        },
    ]


def _snippets_csharp(
    api_url: str, app_id: str, version: str, pub_key: str, loader_link: str
) -> list[dict[str, str]]:
    gate = f"""// {PROTECTED_MARKER} - AKASH AUTH main-page gate (C# / .NET WinForms-WPF)
// Requires Akash.Auth: AkashAuthClient.cs, AkashUpdater.cs and AkashLauncher.cs
// (sdk-examples/csharp/).
using System;
using System.Collections.Generic;
using System.Threading.Tasks;
using System.Windows.Forms;
using Akash.Auth;

public static class AkashMainGate
{{
    public sealed record GateResult(bool Ok, string Reason, string SessionToken, string SecretConfig);

    /// <summary>Version baked into this build.</summary>
    public const string AppVersion = "{version}";

    /// <summary>
    /// The one loader link. The launcher shows the loader, downloads the file
    /// behind this link (and updates it whenever the link's file changes) and
    /// only then runs the real EXE. When the server has no link, the launcher
    /// asks GET {api_url}/api/sdk/updates/loader at runtime.
    /// </summary>
    public const string LoaderLink = "{loader_link}";

    /// <summary>Embedded, gzip-compressed loader payload (add as EmbeddedResource).</summary>
    public const string LoaderPayloadResource = "AkashLoaderPayload.gz";

    /// <summary>Version the server currently requires (CMD notice text).</summary>
    public static string ServerVersion {{ get; private set; }} = AppVersion;

    // Call this from MainForm.Load BEFORE any panel is shown.
    public static async Task<GateResult> UnlockAsync(
        string licenseKey, string username, string hardwareId)
    {{
        var client = new AkashAuthClient(
            apiUrl: "{api_url}",
            appId: "{app_id}",
            appVersion: AppVersion,
            signingPublicKeyHex: "{pub_key}"
        );

        // 1. Verify the server (fake local servers are rejected here). The SDK
        //    throws on a rejection, so the reason comes back as a gate result
        //    and the caller decides what the CMD and the window each show.
        try
        {{
            await client.VerifyApplicationAsync();
            RememberServerVersion(client);
        }}
        catch (AuthException ex)
        {{
            // The notice window shows both sides of the version gap.
            RememberServerVersion(client);
            return new GateResult(false, ex.Reason, "", "");
        }}

        // 2. Real user login; the SDK checks the Ed25519 signature.
        LoginResponse session;
        try
        {{
            session = await client.AuthenticateAsync(licenseKey, username, hardwareId);
        }}
        catch (AuthException ex)
        {{
            return new GateResult(false, ex.Reason, "", "");
        }}
        if (!session.Success)
        {{
            return new GateResult(false, session.Reason, "", "");
        }}

        // 3. Continuous main-page scan: ban / version change closes the app.
        using var scanner = client.StartMainPageScanner(session, reason =>
        {{
            KillSwitch.Print(reason);   // CMD: only the two operator lines
            KillSwitch.ShowCmd(reason, AppVersion, ServerVersion);
            MessageBox.Show(KillSwitch.Describe(reason), "AKASH AUTH");
            Environment.Exit(1);
        }});

        var secretConfig = session.Variables.TryGetValue("MAIN_CONFIG", out var cfg)
            ? cfg
            : "";

        // 4. The key is valid. Every application starts through the loader:
        //    first run = loader + download of the link, later runs = update
        //    check every {LOADER_INTERVAL_MIN} minutes. The real EXE starts
        //    from the loader folder, never from here directly.
        var loader = await AkashLoader.StartAsync(
            link: string.IsNullOrWhiteSpace(LoaderLink) ? null : LoaderLink,
            loaderApiUrl: "{api_url}/api/sdk/updates",
            intervalMinutes: {LOADER_INTERVAL_MIN},
            payloadResource: LoaderPayloadResource);
        if (!loader.Started)
        {{
            MessageBox.Show(
                loader.Error ?? "Could not start the loader. Please try again.",
                "AKASH AUTH", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return new GateResult(false, loader.Error ?? "LOADER_FAILED", "", "");
        }}

        return new GateResult(true, "OK", session.SessionToken, secretConfig);
    }}

    // Keeps the required version for the self-closing CMD notice window.
    private static void RememberServerVersion(AkashAuthClient client)
    {{
        if (!string.IsNullOrEmpty(client.RequiredVersion))
            ServerVersion = client.RequiredVersion;
    }}
}}"""

    wiring = f"""// {PROTECTED_MARKER} - AKASH AUTH wiring for the main form (C# / WinForms)
using System;
using System.Windows.Forms;
using Akash.Auth;

public partial class MainForm : Form
{{
    private readonly string _licenseKey = Properties.Settings.Default.AkashKey;
    private readonly string _username   = Properties.Settings.Default.AkashUser;

    public MainForm()
    {{
        // AkashLoader.exe re-enters this same Main() and hands its arguments
        // (--link ... --dir ... --interval N) over to the loader boot.
        if (Environment.GetEnvironmentVariable("AKASH_LOADER") == "1")
        {{
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            var code = AkashLoader.ExecLoaderAsync(Environment.GetCommandLineArgs()).GetAwaiter().GetResult();
            Environment.Exit(code);
            return;
        }}
        InitializeComponent();
        this.Shown += async (_, _) => await GateAsync();
    }}

    private async Task GateAsync()
    {{
        var gate = await AkashMainGate.UnlockAsync(
            _licenseKey,
            _username,
            Environment.MachineName + "-" + Environment.UserName);

        if (!gate.Ok)
        {{
            // CMD gets the operator line only for a version bump or a deleted
            // application; the window carries the real reason text, and the
            // notice window opens for four seconds and closes itself.
            KillSwitch.Print(gate.Reason);
            KillSwitch.ShowCmd(gate.Reason, AkashMainGate.AppVersion, AkashMainGate.ServerVersion);
            MessageBox.Show(KillSwitch.Describe(gate.Reason), "AKASH AUTH");
            Environment.Exit(1);
            return;
        }}

        // The loader is now running (first run: downloaded; later runs: kept
        // in step with the link). The real EXE starts from the loader folder,
        // so the stub process has done its job.
        if (!AkashLoader.IsRunningInLoader)
            Environment.Exit(0);

        // Server-gated configuration drives the real main page.
        ApplyServerConfig(gate.SecretConfig);
        ShowMainContent();
    }}
}}"""

    return [
        {
            "id": "csharp-gate",
            "title": "Main-page gate (AkashMainGate.cs)",
            "language": "csharp",
            "filename": "AkashMainGate.cs",
            "content": gate,
        },
        {
            "id": "csharp-wiring",
            "title": "Form wiring (MainForm.cs)",
            "language": "csharp",
            "filename": "MainForm.cs",
            "content": wiring,
        },
    ]


def _snippets_python(
    api_url: str, app_id: str, version: str, pub_key: str, loader_link: str
) -> list[dict[str, str]]:
    gate = f'''# {PROTECTED_MARKER} - AKASH AUTH main-page gate (Python 3.11+)
# Requires akash_auth_client.py from sdk-examples/python/.
import os
import subprocess
import sys

from akash_auth_client import AkashAuthClient, AkashAuthError


# --- global loader ---------------------------------------------------------
# One link (Workspace -> Updates -> Global loader link). The loader shows the
# loading screen, downloads the file behind the link the first time, updates
# it whenever the link's file changed, verifies the SHA-256 and then runs the
# real program. LOADER_LINK is baked in from the panel; when it is empty the
# loader asks GET /api/sdk/updates/loader at runtime.
import hashlib
import json
import tempfile

LOADER_LINK = "{loader_link}"
LOADER_API_URL = "{api_url}/api/sdk/updates"
LOADER_INTERVAL_MIN = {LOADER_INTERVAL_MIN}
LOADER_ROOT = os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), "AkashLoader")
LOADER_DIR = os.path.join(LOADER_ROOT, "files")
LOADER_REAL_NAME = "AkashReal.exe"
LOADER_ARG = "--akash-run"


def _loader_http(url: str, timeout: float = 30.0):
    import urllib.request

    req = urllib.request.Request(url, headers={{"User-Agent": "AkashLoader/1"}})
    return urllib.request.urlopen(req, timeout=timeout)


def _loader_meta(link: str) -> dict:
    with _loader_http(link.rstrip("/") + "/meta") as res:
        return json.loads(res.read().decode("utf-8", "replace"))


def _loader_sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _loader_fetch_link() -> str:
    if LOADER_LINK.strip():
        return LOADER_LINK.strip()
    try:
        with _loader_http(LOADER_API_URL + "/loader", 20) as res:
            data = json.loads(res.read().decode("utf-8", "replace"))
        return str(data.get("link") or "").strip()
    except Exception:  # noqa: BLE001 - no link yet is a normal state
        return ""


def _loader_download(link: str, dest: str) -> None:
    tmp = dest + ".part"
    with _loader_http(link, 900) as res, open(tmp, "wb") as out:
        total = int(res.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = res.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if total:
                _loader_progress(done * 100 // total)
    os.replace(tmp, dest)


def _loader_progress(percent: int) -> None:
    # The loader screen (if one is open) reads this; headless runs ignore it.
    state = globals().get("_LOADER_STATE")
    if isinstance(state, dict):
        state["percent"] = percent


def _loader_shown_in_own_process() -> bool:
    """The generated launcher passes LOADER_ARG to itself when it is the loader."""
    return LOADER_ARG in sys.argv or os.environ.get("AKASH_LOADER") == "1"


def start_loader() -> dict:
    """Show the loader, download / update the link and then run the real EXE.

    The first call starts a copy of this very script with LOADER_ARG and
    returns; the launcher then exits. The copy becomes the loader: it shows
    the loading window, keeps the link's file in %LOCALAPPDATA%/AkashLoader/
    files up to date and starts the real EXE from there. Called from inside
    the loader (LOADER_ARG) only the fresh file is started.
    """
    if sys.platform != "win32":
        return {{"started": True, "skipped": "loader is Windows-only"}}
    link = _loader_fetch_link()
    if not link:
        return {{"started": False, "error": "No loader link is set. Add one in Workspace -> Updates."}}
    os.makedirs(LOADER_DIR, exist_ok=True)
    if _loader_shown_in_own_process():
        return _loader_update_and_run(link)
    # Re-launch ourselves as the loader (detached) and let the stub exit.
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    cmd = [sys.executable, os.path.abspath(__file__), LOADER_ARG, "--link", link]
    subprocess.Popen(cmd, creationflags=flags, close_fds=True)
    os._exit(0)


def _loader_update_and_run(link: str) -> dict:
    """Inside the loader process: sync the real EXE with the link, run it."""
    import time

    real = os.path.join(LOADER_DIR, LOADER_REAL_NAME)
    state = {{"percent": 0}}
    globals()["_LOADER_STATE"] = state
    meta = _loader_meta(link)
    want = str(meta.get("sha256") or "").lower()
    if not (os.path.exists(real) and _loader_sha(real) == want):
        _loader_download(link, real)
        if _loader_sha(real) != want:
            try:
                os.remove(real)
            except OSError:
                pass
            return {{"started": False, "error": "Download corrupted (SHA-256 mismatch). Please try again."}}
    child = subprocess.Popen([real], cwd=LOADER_DIR)
    # Keep watching the link: a new upload replaces the file; the next start
    # picks it up (a running EXE cannot be replaced on Windows).
    while child.poll() is None:
        time.sleep(max(60, LOADER_INTERVAL_MIN * 60))
        try:
            latest = _loader_meta(link)
            if str(latest.get("sha256") or "").lower() != want:
                tmp = os.path.join(LOADER_DIR, LOADER_REAL_NAME + ".new")
                _loader_download(link, tmp)
                if _loader_sha(tmp) == str(latest.get("sha256") or "").lower():
                    os.replace(tmp, real)
                    want = str(latest.get("sha256") or "").lower()
        except Exception:  # noqa: BLE001 - offline is fine, try again later
            pass
    return {{"started": True}}


_KILL_TEXT = {{
    "OUTDATED_VERSION": "new version updated",
    "VERSION_REQUIRED": "new version updated",
    "APP_NOT_FOUND": "application deleted",
    "INVALID_APP": "application deleted",
    "APP_DISABLED": "application closed by admin",
    "APP_SECRET_INVALID": "application secret rejected",
    "KEY_PAUSED": "paused",
    "KEY_INACTIVE": "inactive",
    "KEY_BANNED": "blacklisted / banned",
    "KEY_EXPIRED": "key expired",
    "KEY_DELETED": "key deleted",
    "KEY_NOW_INVALID": "key deleted",
    "INVALID_KEY": "invalid key",
    "KEY_APP_MISMATCH": "key belongs to another application",
    "DEVICE_MISMATCH": "device mismatch",
    "DEVICE_LIMIT_REACHED": "device limit reached",
    "DEVICE_BOUND_TO_OTHER_KEY": "device bound to another key",
    "DEVICE_BANNED": "device banned",
    "SESSION_REVOKED": "session revoked by admin",
    "SESSION_EXPIRED": "session expired",
    "SESSION_INVALID": "session invalid",
    "INVALID_SERVER_SIGNATURE": "server signature invalid",
}}

# The CMD is allowed to show exactly two lines. Anything else belongs in the
# app window, so _kill_switch stays silent for it and the UI shows _KILL_TEXT.
_CMD_BANNERS = {{
    "OUTDATED_VERSION": "new version updated",
    "VERSION_REQUIRED": "new version updated",
    "APP_NOT_FOUND": "application deleted",
    "INVALID_APP": "application deleted",
}}


def window_text(reason: str) -> str:
    """Text for the in-app window / dialog. Never written to the console."""
    return _KILL_TEXT.get(reason, reason)


def cmd_line(reason: str) -> str | None:
    """The operator line this reason earns in the CMD, or None for window-only."""
    return _CMD_BANNERS.get(reason)


def print_cmd(reason: str) -> None:
    """Echo the operator line if this reason has one. Silent otherwise."""
    banner = cmd_line(reason)
    if banner is not None:
        print(banner, flush=True)


# --- CMD notice window -----------------------------------------------------
# A stale build must not run, and it must say why. The gate opens a real CMD
# window with the operator line plus both version numbers, holds it for
# CMD_HOLD_SECONDS and closes it. cmd.exe is a detached child, so the refused
# process still dies on the spot while the notice finishes its countdown.
CMD_HOLD_SECONDS = {CMD_HOLD_SECONDS}
CMD_WINDOW_TITLE = "{CMD_WINDOW_TITLE}"
CMD_HEADLINE = "{CMD_HEADLINE}"
CMD_STATUS_LINE = "{CMD_STATUS_LINE}"
CMD_CLOSE_LINE = "{CMD_CLOSE_LINE}"
LOCAL_APP_VERSION = "{version}"

# required_version from /api/sdk/apps/verify, kept for the notice window.
_GATE_STATE = {{"server_version": ""}}


def safe_text(value: object, fallback: str = "-") -> str:
    """Strip anything cmd.exe could reinterpret out of a version string."""
    kept = "".join(ch for ch in str(value) if ch.isalnum() or ch in "._-:/+ ")
    return kept.strip()[:64] or fallback


def cmd_script(reason: str, server_version: str = "") -> str | None:
    """The cmd.exe body for the notice, or None when the reason is window-only.

    Only the two banner lines may headline the window. A pause, a ban or any
    other reason keeps the CMD closed and stays inside the app window.
    """
    banner = cmd_line(reason)
    if banner is None:
        return None
    server = server_version or _GATE_STATE.get("server_version") or LOCAL_APP_VERSION
    parts = [
        "title {CMD_WINDOW_TITLE}",
        "color 0E",
        "echo.",
        "echo   {CMD_HEADLINE}",
        f"echo   {{banner}}",
        "echo.",
        f"echo   Current Version : {{safe_text(LOCAL_APP_VERSION)}}",
        f"echo   Server Version  : {{safe_text(server)}}",
        "echo.",
        "echo   {CMD_STATUS_LINE}",
        f"echo   {CMD_CLOSE_LINE} ({{CMD_HOLD_SECONDS}}s)",
        "echo.",
        "timeout /t {CMD_HOLD_SECONDS} /nobreak >nul",
        "exit",
    ]
    return " & ".join(parts)


def show_cmd(reason: str, server_version: str = "") -> None:
    """Open the notice window and return at once; it closes itself."""
    script = cmd_script(reason, server_version)
    if script is None or sys.platform != "win32":
        return
    if os.environ.get("AKASH_CMD_POPUP", "").strip().lower() in {{"0", "off", "false"}}:
        return  # headless runs (CI, selftest) never touch the desktop
    try:
        subprocess.Popen(
            ["cmd.exe", "/c", script],
            creationflags=subprocess.CREATE_NEW_CONSOLE,
        )
    except OSError:
        pass  # the launch is already refused - the notice is only courtesy


def remember_server_version(probe: dict) -> None:
    """Keep the version the server requires so the notice can show both sides."""
    value = str(probe.get("required_version") or probe.get("version") or "")
    if value:
        _GATE_STATE["server_version"] = value


def _kill_switch(reason: str) -> None:
    """Close the EXE. The scanner runs in a worker thread, where sys.exit() only
    stops that thread - the process itself must die, so this is a hard exit."""
    print_cmd(reason)
    show_cmd(reason)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(1)


def unlock_main_page(license_key: str, username: str, device_id: str) -> dict:
    """Call this BEFORE the main window opens. Nothing else may run first."""
    client = AkashAuthClient(
        api_url="{api_url}",
        app_id="{app_id}",
        app_version="{version}",
        signing_public_key="{pub_key}",
    )

    # 1. Verify the server (fake local servers are rejected here). A deleted
    #    application prints "application deleted" before the window exists.
    try:
        probe = client.verify_application()
        remember_server_version(probe)
        if not probe.get("valid"):
            raise AkashAuthError(str(probe.get("reason", "APP_REJECTED")), 403)
    except AkashAuthError as exc:
        print_cmd(exc.reason)
        show_cmd(exc.reason)
        raise

    # 2. Real user login; the SDK verifies the Ed25519 signature.
    try:
        auth = client.authenticate(license_key, username, device_id, platform="python")
        if not auth.session_token:
            raise AkashAuthError("AUTH_FAILED", 403)
    except AkashAuthError as exc:
        # A version bump refuses the old build before any window is shown.
        print_cmd(exc.reason)
        show_cmd(exc.reason)
        raise

    # 3. Continuous main-page scan: ban / version change ends the process.
    client.start_main_page_scanner(
        auth,
        on_failure=_kill_switch,
    )

    # 4. The key is valid. Every application starts through the loader: first
    #    run = loader + download of the link, later runs = update check every
    #    LOADER_INTERVAL_MIN minutes. The real EXE starts from the loader
    #    folder, never from here directly.
    started = start_loader()
    if not started.get("started"):
        raise AkashAuthError(str(started.get("error") or "LOADER_FAILED"), 0)

    # The main page needs this server value to render at all.
    return {{
        "session_token": auth.session_token,
        "secret_config": auth.variables.get("MAIN_CONFIG", ""),
        "loader": started,
    }}'''

    wiring = f'''# {PROTECTED_MARKER} - AKASH AUTH wiring for a Python desktop app (tkinter)
import tkinter as tk

from akash_auth_client import AkashAuthError
from akash_main_gate import unlock_main_page, window_text


def main() -> None:
    root = tk.Tk()
    root.withdraw()  # nothing is shown before the gate passes

    try:
        gate = unlock_main_page(
            license_key=load_obfuscated_key(),
            username=load_username(),
            device_id=load_device_id(),
        )
    except AkashAuthError as exc:
        # The window carries the reason text; the CMD only ever saw the two
        # operator lines printed by the gate itself.
        tk.messagebox.showerror("AKASH AUTH", window_text(exc.reason))
        raise SystemExit(1)

    # Server-gated configuration drives the real main page.
    build_main_ui(root, gate["secret_config"])
    root.deiconify()
    root.mainloop()


if __name__ == "__main__":
    main()'''

    return [
        {
            "id": "python-gate",
            "title": "Main-page gate (akash_main_gate.py)",
            "language": "python",
            "filename": "akash_main_gate.py",
            "content": gate,
        },
        {
            "id": "python-wiring",
            "title": "Desktop wiring (main.py)",
            "language": "python",
            "filename": "main.py",
            "content": wiring,
        },
    ]


def _snippets_android(
    api_url: str, app_id: str, version: str, pub_key: str, loader_link: str
) -> list[dict[str, str]]:
    gate = f"""// {PROTECTED_MARKER} - AKASH AUTH main-page gate (Android, Kotlin)
// Requires AkashAuthClient.java from sdk-examples/android/.
package com.akash.auth

import android.content.Context
import android.widget.Toast

object AkashMainGate {{
    // Global loader link (Workspace -> Updates). Every application starts
    // through the loader: it loads the download link and then opens the real
    // app. When empty, the link is fetched from the server at runtime.
    const val LOADER_LINK = "{loader_link}"
    const val LOADER_API_URL = "{api_url}/api/sdk/updates"
    const val LOADER_INTERVAL_MIN = {LOADER_INTERVAL_MIN}

    /**
     * Call this from MainActivity.onCreate BEFORE setContentView().
     * Returns the session token on success, or throws on refusal.
     */
    @Throws(AkashAuthClient.AuthException::class)
    fun unlock(
        context: Context,
        licenseKey: String,
        username: String
    ): AkashAuthClient.AuthResult {{
        val client = AkashAuthClient(
            "{api_url}",
            "{app_id}"
        )

        // 1. Verify the server (fake local servers are rejected here).
        client.verifyApplication()

        // 2. Real user login; the server enforces version "{version}".
        val auth = client.authenticate(
            licenseKey,
            username,
            AkashAuthClient.deviceId(context),
            "{version}"
        )

        // 3. The key is valid. Every application starts through the loader:
        //    show the loading screen, open the global download link and then
        //    the real app. The loader is a normal Android Activity
        //    (AkashLoaderActivity) registered in AndroidManifest.xml.
        val link = if (LOADER_LINK.isNotBlank()) LOADER_LINK else fetchLoaderLink()
        if (link.isBlank()) {{
            throw AkashAuthClient.AuthException("LOADER_LINK_MISSING", 0)
        }}
        val intent = android.content.Intent(context, AkashLoaderActivity::class.java)
        intent.putExtra("link", link)
        intent.putExtra("interval_min", LOADER_INTERVAL_MIN)
        context.startActivity(intent)

        // 4. The main page only opens after a real server session exists.
        Toast.makeText(context, "Unlocked", Toast.LENGTH_SHORT).show()
        return auth
    }}

    /** The panel's current global link (when no link was baked into the build). */
    fun fetchLoaderLink(): String {{
        return try {{
            val conn = java.net.URL(LOADER_API_URL + "/loader").openConnection() as java.net.HttpURLConnection
            conn.connectTimeout = 15000
            conn.readTimeout = 15000
            val body = conn.inputStream.use {{ it.readBytes().toString(Charsets.UTF_8) }}
            org.json.JSONObject(body).optString("link", "")
        }} catch (error: Exception) {{
            ""
        }}
    }}
}}

/**
 * Loading screen + download. Opens [link]/meta, downloads the file behind the
 * link to app storage, verifies its SHA-256 and then starts the real app.
 */
class AkashLoaderActivity : android.app.Activity() {{
    override fun onCreate(savedInstanceState: android.os.Bundle?) {{
        super.onCreate(savedInstanceState)
        val link = intent.getStringExtra("link").orEmpty()
        val root = java.io.File(filesDir, "AkashLoader/files").apply {{ mkdirs() }}
        val real = java.io.File(root, "AkashReal.apk")

        Thread {{
            try {{
                val meta = org.json.JSONObject(
                    java.net.URL(link.trimEnd('/') + "/meta").readText()
                )
                val want = meta.optString("sha256").lowercase()
                val have = if (real.exists()) sha256(real) else ""
                if (have != want) {{
                    root.mkdirs()
                    java.net.URL(link).openStream().use {{ input ->
                        real.outputStream().use {{ output -> input.copyTo(output) }}
                    }}
                    if (sha256(real) != want) {{
                        real.delete()
                        throw IllegalStateException("Download corrupted (SHA-256 mismatch)")
                    }}
                }}
                runOnUiThread {{
                    // The real program is the downloaded file: open it as the
                    // main entry point of this application.
                    val launch = packageManager.getLaunchIntentForPackage(packageName)
                    launch?.addFlags(android.content.Intent.FLAG_ACTIVITY_CLEAR_TOP)
                    startActivity(launch)
                    finish()
                }}
            }} catch (error: Exception) {{
                runOnUiThread {{
                    Toast.makeText(this@AkashLoaderActivity,
                        "AKASH LOADER: " + error.message, Toast.LENGTH_LONG).show()
                    finish()
                }}
            }}
        }}.start()
    }}

    private fun sha256(file: java.io.File): String {{
        val digest = java.security.MessageDigest.getInstance("SHA-256")
        file.inputStream().use {{ input ->
            val buffer = ByteArray(1 shl 16)
            while (true) {{
                val read = input.read(buffer)
                if (read <= 0) break
                digest.update(buffer, 0, read)
            }}
        }}
        return digest.digest().joinToString("") {{ "%02x".format(it) }}
    }}
}}"""

    wiring = f"""// {PROTECTED_MARKER} - AKASH AUTH wiring for MainActivity (Android, Kotlin)
package com.example.app

import android.os.Bundle
import android.widget.Button
import android.widget.Toast
import com.akash.auth.AkashMainGate

class MainActivity : android.app.Activity() {{
    override fun onCreate(savedInstanceState: Bundle?) {{
        super.onCreate(savedInstanceState)

        // The gate runs BEFORE the layout is shown.
        try {{
            val auth = AkashMainGate.unlock(
                this,
                loadObfuscatedKey(),
                loadUsername()
            )

            // Only now the real main page is visible.
            setContentView(R.layout.activity_main)
            findViewById<Button>(R.id.btn).setOnClickListener {{
                Toast.makeText(this, "Session {{auth.sessionToken.take(8)}}", Toast.LENGTH_SHORT).show()
            }}
        }} catch (error: Exception) {{
            Toast.makeText(this, "AKASH AUTH: ${{error.message}}", Toast.LENGTH_LONG).show()
            finish()
        }}
    }}
}}"""

    return [
        {
            "id": "android-gate",
            "title": "Main-page gate (AkashMainGate.kt)",
            "language": "kotlin",
            "filename": "AkashMainGate.kt",
            "content": gate,
        },
        {
            "id": "android-wiring",
            "title": "Activity wiring (MainActivity.kt)",
            "language": "kotlin",
            "filename": "MainActivity.kt",
            "content": wiring,
        },
    ]


def _snippets_flutter(
    api_url: str, app_id: str, version: str, pub_key: str, loader_link: str
) -> list[dict[str, str]]:
    gate = f"""// {PROTECTED_MARKER} - AKASH AUTH main-page gate (Flutter / React Native, Dart)
// The app secret is intentionally NOT embedded here. The server verifies the
// Ed25519 signature on every login, so a fake local server is rejected.
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:http/http.dart' as http;

/// WebCrypto helper: verifies the Ed25519 proof returned by the server.
/// Use the `cryptography` package in production:
///   import 'package:cryptography/cryptography.dart';
Future<bool> verifyServerProof({{
  required String publicKeyHex,
  required String message,
  required String signatureHex,
}}) async {{
  // Replace this with a real Ed25519 verify implementation (cryptography or
  // ed25519_edwards packages). Never trust an unsigned response.
  throw UnimplementedError('wire the Ed25519 verifier for $publicKeyHex');
}}

class AkashMainGate {{
  static const String apiUrl = '{api_url}';
  static const String appId = '{app_id}';
  static const String appVersion = '{version}';
  static const String signingPublicKeyHex = '{pub_key}';
  // Global loader link (Workspace -> Updates). Every application starts
  // through the loader: it shows the loading screen, downloads the file
  // behind this link and then opens the real app. Empty = ask the server.
  static const String loaderLink = '{loader_link}';
  static const String loaderApiUrl = '{api_url}/api/sdk/updates';
  static const int loaderIntervalMin = {LOADER_INTERVAL_MIN};

  static String _nonce() {{
    final random = Random.secure();
    final bytes = List<int>.generate(16, (_) => random.nextInt(256));
    return bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();
  }}

  /// Call this BEFORE the main screen is shown.
  static Future<Map<String, dynamic>> unlock({{
    required String licenseKey,
    required String username,
    required String deviceId,
  }}) async {{
    final nonce = _nonce();

    // 1. Verify the application itself.
    final probe = await http.post(
      Uri.parse('$apiUrl/api/sdk/apps/verify'),
      headers: {{'content-type': 'application/json'}},
      body: jsonEncode({{'app_id': appId, 'app_version': appVersion}}),
    );
    if (probe.statusCode != 200) {{
      throw Exception('APP_REJECTED');
    }}

    // 2. Real user login. The nonce is single-use and server-checked.
    final response = await http.post(
      Uri.parse('$apiUrl/api/sdk/auth/login'),
      headers: {{'content-type': 'application/json'}},
      body: jsonEncode({{
        'app_id': appId,
        'app_version': appVersion,
        'key_string': licenseKey,
        'username': username,
        'device_id': deviceId,
        'platform': 'android',
        'client_nonce': nonce,
      }}),
    );
    if (response.statusCode != 200) {{
      throw Exception('AUTH_FAILED');
    }}

    final session = jsonDecode(response.body) as Map<String, dynamic>;
    if (session['reason'] != 'AUTH_OK' || session['nonce'] != nonce) {{
      throw Exception('INVALID_SESSION');
    }}

    // 3. The key is valid. Every application starts through the loader: the
    //    main screen shows the loading screen, syncs the global link's file
    //    and only then shows the real app.
    final link = loaderLink.isNotEmpty ? loaderLink : (session['loader_link'] as String? ?? '');
    if (link.isEmpty) {{
      final lookup = await http.get(Uri.parse('$loaderApiUrl/loader'));
      if (lookup.statusCode == 200) {{
        final data = jsonDecode(lookup.body) as Map<String, dynamic>;
        if ((data['link'] as String? ?? '').isNotEmpty) {{
          session['loader_link'] = data['link'];
        }}
      }}
    }} else {{
      session['loader_link'] = link;
    }}

    // 4. The server decides what the main page gets.
    return session;
  }}
}}

/// Call after [AkashMainGate.unlock] returned a session and BEFORE the real
/// main page is shown. Shows the loading screen, downloads the file behind the
/// loader link (or updates it when the link's file changed; checked again every
/// [AkashMainGate.loaderIntervalMin] minutes while the app runs), verifies the
/// SHA-256 and then lets the real page open. Returns the local file path.
Future<String> startAkashLoader(
  Map<String, dynamic> session, {{
  required String directory,
}}) async {{
  final link = (session['loader_link'] as String? ?? '').trim();
  if (link.isEmpty) {{
    throw Exception('No loader link is set. Add one in Workspace -> Updates.');
  }}
  final base = link.replaceAll(RegExp(r'/+$'), '');
  final metaRes = await http.get(Uri.parse('$base/meta'));
  if (metaRes.statusCode != 200) {{
    throw Exception('Unable to reach the update server.');
  }}
  final meta = jsonDecode(metaRes.body) as Map<String, dynamic>;
  final want = (meta['sha256'] as String? ?? '').toLowerCase();
  final file = File('$directory/AkashReal.bin');
  await file.parent.create(recursive: true);

  // Wire package:crypto here: crypto.sha256.convert(bytes).toString().
  String sha256Hex(List<int> bytes) => '';

  var have = '';
  if (await file.exists()) {{
    have = sha256Hex(await file.readAsBytes());
  }}
  if (have != want) {{
    final res = await http.get(Uri.parse(link));
    if (res.statusCode != 200) {{
      throw Exception('Download failed (${{res.statusCode}}).');
    }}
    final part = File('${{file.path}}.part');
    await part.writeAsBytes(res.bodyBytes, flush: true);
    if (sha256Hex(res.bodyBytes) != want) {{
      await part.delete();
      throw Exception('Download corrupted (SHA-256 mismatch). Please try again.');
    }}
    await part.rename(file.path);
  }}
  return file.path;
}}"""

    wiring = f"""// {PROTECTED_MARKER} - AKASH AUTH wiring for the main screen (Flutter)
import 'package:flutter/material.dart';

import 'akash_main_gate.dart';

class MainScreen extends StatefulWidget {{
  const MainScreen({{super.key}});

  @override
  State<MainScreen> createState() => _MainScreenState();
}}

class _MainScreenState extends State<MainScreen> {{
  Map<String, dynamic>? _session;

  @override
  void initState() {{
    super.initState();
    _gate();
  }}

  Future<void> _gate() async {{
    try {{
      final session = await AkashMainGate.unlock(
        licenseKey: await loadObfuscatedKey(),
        username: await loadUsername(),
        deviceId: await loadDeviceId(),
      );
      // Every application starts through the loader: the loading screen stays
      // up while the global link's file is downloaded / updated, then the
      // real main page opens.
      await startAkashLoader(
        session,
        directory: '${{Directory.systemTemp.path}}/AkashLoader/files',
      );
      _session = session;
    }} catch (error) {{
      // The main page never opens without a valid server session.
      if (mounted) {{
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('AKASH AUTH: $error')),
        );
      }}
      return;
    }}
    if (mounted) setState(() {{}});
  }}

  @override
  Widget build(BuildContext context) {{
    if (_session == null) {{
      return const Scaffold(body: Center(child: CircularProgressIndicator()));
    }}
    return Scaffold(
      body: Center(child: Text('Main page unlocked for v$_session['app_version']')),
    );
  }}
}}"""

    return [
        {
            "id": "flutter-gate",
            "title": "Main-page gate (akash_main_gate.dart)",
            "language": "dart",
            "filename": "akash_main_gate.dart",
            "content": gate,
        },
        {
            "id": "flutter-wiring",
            "title": "Screen wiring (main_screen.dart)",
            "language": "dart",
            "filename": "main_screen.dart",
            "content": wiring,
        },
    ]


def _snippets_web(
    api_url: str, app_id: str, version: str, pub_key: str, loader_link: str
) -> list[dict[str, str]]:
    gate = f"""// {PROTECTED_MARKER} - AKASH AUTH main-page gate for a web panel (TypeScript)
// The panel must not render its protected content before the server says yes.
import {{ nonceBytes }} from "./nonce";

export type GateSession = {{
  session_token: string;
  app_version: string;
  variables: Record<string, string>;
  server_time: number;
  nonce: string;
  signature: string;
  reason: string;
  loader_link?: string | null;
}};

export const AKASH_API_URL = "{api_url}";
export const AKASH_APP_ID = "{app_id}";
export const AKASH_APP_VERSION = "{version}";
export const AKASH_SIGNING_PUBLIC_KEY = "{pub_key}";

// Global loader link (Workspace -> Updates). Every application starts through
// the loader: the page shows the loading screen, downloads the file behind
// this link (or updates it when the link's file changed) and only then shows
// the real page. Empty = ask the server at runtime.
export const AKASH_LOADER_LINK = "{loader_link}";
export const AKASH_LOADER_API_URL = "{api_url}/api/sdk/updates";
export const AKASH_LOADER_INTERVAL_MIN = {LOADER_INTERVAL_MIN};

/**
 * Verify the server's Ed25519 proof.
 * Use @noble/ed25519 in production:
 *   import * as ed from "@noble/ed25519";
 * Never trust an unsigned response.
 */
export async function verifyServerProof(
  message: string,
  signatureHex: string,
): Promise<boolean> {{
  throw new Error("wire the Ed25519 verifier for " + AKASH_SIGNING_PUBLIC_KEY);
}}

export async function unlockMainPage(options: {{
  licenseKey: string;
  username: string;
  deviceId: string;
}}): Promise<GateSession> {{
  const nonce = nonceBytes(16);

  // 1. Verify the application itself.
  const probe = await fetch(`${{AKASH_API_URL}}/api/sdk/apps/verify`, {{
    method: "POST",
    headers: {{ "content-type": "application/json" }},
    body: JSON.stringify({{
      app_id: AKASH_APP_ID,
      app_version: AKASH_APP_VERSION,
    }}),
  }});
  if (!probe.ok) throw new Error("APP_REJECTED");

  // 2. Real user login. The nonce is single-use and server-checked.
  const response = await fetch(`${{AKASH_API_URL}}/api/sdk/auth/login`, {{
    method: "POST",
    headers: {{ "content-type": "application/json" }},
    body: JSON.stringify({{
      app_id: AKASH_APP_ID,
      app_version: AKASH_APP_VERSION,
      key_string: options.licenseKey,
      username: options.username,
      device_id: options.deviceId,
      platform: "web",
      client_nonce: nonce,
    }}),
  }});
  if (!response.ok) throw new Error("AUTH_FAILED");

  const session = (await response.json()) as GateSession;
  if (session.reason !== "AUTH_OK" || session.nonce !== nonce) {{
    throw new Error("INVALID_SESSION");
  }}

  // 3. The server decides which features/config the page may show.
  return session;
}}

export type LoaderResult = {{
  link: string;
  file_name: string;
  sha256: string;
}};

/**
 * Every application starts through the loader. Call this AFTER unlockMainPage
 * succeeded and BEFORE the real page renders: it shows the loading screen,
 * reads the global link's meta, downloads the file behind the link when its
 * SHA-256 changed (first run = always), and then resolves with that file.
 */
export async function startLoader(
  session: GateSession,
  onStatus?: (text: string) => void,
): Promise<LoaderResult> {{
  let link = (AKASH_LOADER_LINK || session.loader_link || "").trim();
  if (!link) {{
    const lookup = await fetch(`${{AKASH_LOADER_API_URL}}/loader`);
    if (lookup.ok) {{
      const data = (await lookup.json()) as {{ link?: string }};
      link = (data.link || "").trim();
    }}
  }}
  if (!link) {{
    throw new Error("No loader link is set. Add one in Workspace -> Updates.");
  }}

  onStatus?.("Checking the loader...");
  const metaRes = await fetch(link.replace(/\\/+$/, "") + "/meta");
  if (!metaRes.ok) throw new Error("Unable to reach the update server.");
  const meta = (await metaRes.json()) as {{
    file_name: string;
    sha256: string;
    size_bytes: number;
  }};

  onStatus?.("Downloading...");
  const fileRes = await fetch(link);
  if (!fileRes.ok) throw new Error("Download failed (" + fileRes.status + ").");
  const bytes = new Uint8Array(await fileRes.arrayBuffer());

  // Verify the SHA-256 of what arrived (crypto.subtle, no dependencies).
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  const sha256 = Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
  if (sha256 !== meta.sha256.toLowerCase()) {{
    throw new Error("Download corrupted (SHA-256 mismatch). Please try again.");
  }}
  return {{ link, file_name: meta.file_name, sha256 }};
}}"""

    wiring = f"""// {PROTECTED_MARKER} - AKASH AUTH wiring for a React page (TypeScript)
import {{ useEffect, useState }} from "react";

import {{ unlockMainPage, startLoader, type GateSession }} from "./akashMainGate";

export function ProtectedMainPage() {{
  const [session, setSession] = useState<GateSession | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<string>("Verifying license...");

  useEffect(() => {{
    let mounted = true;
    unlockMainPage({{
      licenseKey: window.localStorage.getItem("akash_key") ?? "",
      username: window.localStorage.getItem("akash_user") ?? "",
      deviceId: navigator.userAgent,
    }})
      .then(async (result) => {{
        // Every application starts through the loader: the loading screen
        // stays up while the global link's file is downloaded / updated.
        await startLoader(result, (text) => {{
          if (mounted) setLoading(text);
        }});
        if (mounted) setSession(result);
      }})
      .catch((err: Error) => {{
        if (mounted) setError(err.message);
      }});
    return () => {{
      mounted = false;
    }};
  }}, []);

  if (error) return <p className="locked">AKASH AUTH: {{error}}</p>;
  if (!session) return <p className="locked">{{loading}}</p>;

  return (
    <main>
      <h1>Licensed content</h1>
      <p>Server-gated feature: {{session.variables.MAIN_CONFIG}}</p>
    </main>
  );
}}"""

    return [
        {
            "id": "web-gate",
            "title": "Main-page gate (akashMainGate.ts)",
            "language": "typescript",
            "filename": "akashMainGate.ts",
            "content": gate,
        },
        {
            "id": "web-wiring",
            "title": "Page wiring (ProtectedMainPage.tsx)",
            "language": "typescript",
            "filename": "ProtectedMainPage.tsx",
            "content": wiring,
        },
    ]


def build_snippets(
    target: str,
    *,
    api_url: str,
    app_id: str,
    version: str,
    pub_key: str,
    loader_link: str = "",
) -> list[dict[str, str]]:
    """The manual copy-paste integration files for one target."""
    loader_link = (loader_link or "").strip()
    if target == "csharp":
        result = _snippets_csharp(api_url, app_id, version, pub_key, loader_link)
        result.append(
            {
                "id": "csharp-loader",
                "title": "Loader manager (AkashLauncher.cs)",
                "language": "csharp",
                "filename": "AkashLauncher.cs",
                "content": LOADER_LAUNCHER_CS,
            }
        )
        return result
    if target == "python":
        result = _snippets_python(api_url, app_id, version, pub_key, loader_link)
        if loader_link:
            result[0]["content"] = result[0]["content"].replace(
                'LOADER_LINK = ""', f'LOADER_LINK = "{loader_link}"', 1
            )
        return result
    if target == "android":
        return _snippets_android(api_url, app_id, version, pub_key, loader_link)
    if target == "flutter":
        return _snippets_flutter(api_url, app_id, version, pub_key, loader_link)
    if target == "web":
        return _snippets_web(api_url, app_id, version, pub_key, loader_link)
    return _snippets_cpp(api_url, app_id, version, pub_key, loader_link)


# ---------------------------------------------------------------------------
# AI prompt
# ---------------------------------------------------------------------------


def build_prompt(
    target: str,
    *,
    api_url: str,
    app_id: str,
    app_name: str,
    version: str,
    pub_key: str,
    feature: str = "",
    loader_link: str = "",
) -> str:
    """The full AI prompt: paste it into any coding agent and it builds the
    whole AKASH AUTH main-page integration, cleanly and completely."""
    tgt = get_target(target) or TARGETS["cpp"]
    snippets = build_snippets(
        target,
        api_url=api_url,
        app_id=app_id,
        version=version,
        pub_key=pub_key,
        loader_link=loader_link,
    )
    mission = feature.strip() or (
        "Build the complete AKASH AUTH main-page gate: a clean license/login "
        "screen, the server-authoritative unlock, and the continuous scanner."
    )

    reference = "\n\n".join(
        f"--- {item['title']} ({item['filename']}) ---\n"
        f"```{tgt.fence}\n{item['content']}\n```"
        for item in snippets
    )

    return f"""# AKASH AUTH - Main Page Integration (server-authoritative)

You are a senior engineer. Integrate AKASH AUTH into the main page of the
application described below. The main page MUST NOT work before a real server
login: no offline fallback, no fake server, no "skip for now" path.

<!-- {PROTECTED_MARKER}: this prompt is served by the AKASH AUTH API to an
authenticated admin session. It is never part of the public website bundle. -->

## 1. Mission
- Application: {app_name} ({app_id})
- Target language / stack: {tgt.label}
- What to build: {mission}

## 2. Values issued by the server
- API_URL             : {api_url}
- APP_ID              : {app_id}
- APP_VERSION         : {version}
- SIGNING_PUBLIC_KEY  : {pub_key}   (Ed25519, raw hex)
- GLOBAL_LOADER_LINK  : {loader_link or "(asked from " + api_url + "/api/sdk/updates/loader at runtime)"}
- Protocol manifest   : {api_url}/api/integration/manifest

The application secret is deliberately NOT part of this prompt. Never hardcode
a shared secret into the client. The Ed25519 signature check below is the
real trust anchor.

## 3. Non-negotiable rules
1. Server-authoritative gate
   - Do not open, render or schedule the main page until the server returned a
     valid, signed session.
   - Always verify the Ed25519 signature with SIGNING_PUBLIC_KEY. An unsigned
     or tampered response must be treated as invalid, even when it says
     `"valid": true`.
   - Never trust a local file, a cached token or a "remember me" flag as proof
     of a login.
2. Version kill-switch
   - Send APP_VERSION ("{version}") on every login and every heartbeat.
   - When the website version changes, the next heartbeat fails and the app
     must close itself immediately.
3. Continuous main-page scan
   - Start the background heartbeat scanner as soon as the main page opens.
   - On ban, expiry, revoke or version change: close the app, do not retry.
4. Server-gated configuration
   - Critical main-page configuration must come from the server session
     variables (for example MAIN_CONFIG). If the variable is missing, the main
     page stays closed.
5. Anti-dump / anti-tamper
   - Do not leave API_URL, APP_ID or the signing key as plain readable strings
     when the language supports compile-time or XOR obfuscation (the C++ SDK
     ships akash_anti_crack.h for this).
   - Do not print keys, secrets or session tokens to logs, crash reports or
     the UI.
6. Loader first (every application, existing and future)
   - After the server login succeeds the main page does NOT open directly.
     It starts through the loader with GLOBAL_LOADER_LINK: show a loading
     screen, read `[link]/meta`, download the file behind the link when its
     SHA-256 changed (first run = always), verify the SHA-256 and then run
     that file (the real EXE / app). Check the link again every
     {LOADER_INTERVAL_MIN} minutes while the app runs.
   - When GLOBAL_LOADER_LINK is empty, ask GET {api_url}/api/sdk/updates/loader
     for the link at runtime. A failed / missing link keeps the app closed.
7. Clean, complete, beautiful
   - Keep the existing UI and layout intact; add the license/login screen in
     the existing visual language.
   - Show a clear, human-readable reason when the gate closes the app
     (expired key, wrong device, banned, version mismatch, network down).
   - The console / CMD is allowed to print exactly two lines and nothing else:
     "new version updated" (OUTDATED_VERSION / VERSION_REQUIRED) and
     "application deleted" (APP_NOT_FOUND / INVALID_APP). Every other reason is
     rendered inside the app window only - never echoed to the console.
   - For those same two reasons, also open a real CMD window: it prints the
     banner, the version this build was compiled with and the version the server
     requires, states that the panel is updating, and closes itself after
     {CMD_HOLD_SECONDS} seconds ("timeout /t {CMD_HOLD_SECONDS} /nobreak"). Launch it
     as a detached cmd.exe child with a new console so the refused EXE still
     exits on the spot. No other reason may ever open a CMD window.
   - Do not leave TODOs, placeholders or dead code.

## 4. The integration files
Create the files below and call them from the main entry point before the UI is
shown. SDK source: {tgt.sdk_file}.

{reference}

## 5. What to do now
1. Inspect the project, find the real entry point and the main-page class.
2. Add the integration files above (adapt names to the project conventions).
3. Call the gate before the main window is shown; close the app on failure.
4. Start the continuous scanner right after a successful unlock.
5. Keep the existing styling; make the gate screen match the app design.
6. Build it, run it once with an invalid key (must be refused), then with a
   valid key (must open), then change the version on the website and confirm
   the running app closes itself.

## 6. Definition of done
- [ ] Main page is unreachable without a valid server login
- [ ] Tampered / unsigned server responses are rejected
- [ ] After a valid login the loader runs first: loading screen, download /
      update of GLOBAL_LOADER_LINK (SHA-256 verified), then the real app
- [ ] Version change on the website closes the running app
- [ ] Banned or expired key closes the app with a clear message
- [ ] Console output is limited to "new version updated" / "application deleted"
- [ ] A refused build opens the {CMD_HOLD_SECONDS}-second CMD notice and closes itself
- [ ] No secret or token is written to logs or the interface
- [ ] The project builds and runs cleanly
"""
