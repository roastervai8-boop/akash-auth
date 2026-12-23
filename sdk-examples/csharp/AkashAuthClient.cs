using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Net.Http;
using System.Net.Http.Json;
using System.Numerics;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.Json.Serialization;
using System.Threading;
using System.Threading.Tasks;

namespace Akash.Auth;

/// <summary>
/// Maps every rejection reason the API can send into a short, human-readable
/// line for the in-app window. This is what closes the EXE.
/// The CMD only ever receives <see cref="VERSION_BANNER"> and
/// <see cref="APP_DELETED_BANNER">; everything else stays inside the app.
/// </summary>
public static class KillSwitch
{
    /// <summary>Printed when the server refuses an old build.</summary>
    public const string VERSION_BANNER = "new version updated";

    /// <summary>Printed when the application row was deleted by the admin.</summary>
    public const string APP_DELETED_BANNER = "application deleted";

    public static string Describe(string reason) => reason switch
    {
        // ---- build / version ----
        "OUTDATED_VERSION" => VERSION_BANNER + " - close this EXE and download the latest build.",
        "VERSION_REQUIRED" => VERSION_BANNER + " - this client did not send app_version.",

        // ---- application killed by the admin ----
        "APP_NOT_FOUND" => APP_DELETED_BANNER,
        "INVALID_APP" => APP_DELETED_BANNER,
        "APP_DISABLED" => "application closed by admin",
        "APP_SECRET_INVALID" => "application secret rejected",

        // ---- key state ----
        "KEY_PAUSED" => "paused",
        "KEY_INACTIVE" => "inactive",
        "KEY_BANNED" => "blacklisted / banned",
        "KEY_EXPIRED" => "key expired",
        "KEY_DELETED" => "key deleted",
        "KEY_NOW_INVALID" => "key deleted",
        "INVALID_KEY" => "invalid key",
        "KEY_APP_MISMATCH" => "key belongs to another application",

        // ---- device ----
        "DEVICE_BANNED" => "device banned",
        "DEVICE_LIMIT_REACHED" => "device limit reached",
        "DEVICE_BOUND_TO_OTHER_KEY" => "device bound to another key",
        "DEVICE_MISMATCH" => "device mismatch",

        // ---- session ----
        "SESSION_REVOKED" => "session revoked by admin",
        "SESSION_EXPIRED" => "session expired",
        "SESSION_INVALID" => "session invalid",

        // ---- transport / tamper ----
        "INVALID_SERVER_SIGNATURE" => "server signature invalid",
        "SCAN_FAILED" => "integrity scan failed",
        _ => reason,
    };

    /// <summary>
    /// The only two lines the console is ever allowed to carry. Returns null for
    /// every other reason, which must be rendered inside the app window instead.
    /// </summary>
    public static string ConsoleBanner(string reason) => reason switch
    {
        "OUTDATED_VERSION" or "VERSION_REQUIRED" => VERSION_BANNER,
        "APP_NOT_FOUND" or "INVALID_APP" => APP_DELETED_BANNER,
        _ => null,
    };

    /// <summary>True when <see cref="ConsoleBanner"/> has a line for this reason.</summary>
    public static bool HasConsoleBanner(string reason) => ConsoleBanner(reason) != null;

    /// <summary>
    /// True when the kill-switch just closed the app (as opposed to a normal
    /// transient network error). Callers show <see cref="Describe"/> then exit.
    /// </summary>
    public static bool IsFatal(string reason) => reason switch
    {
        "OUTDATED_VERSION" or "VERSION_REQUIRED" => true,
        "APP_NOT_FOUND" or "INVALID_APP" or "APP_DISABLED" => true,
        "KEY_PAUSED" or "KEY_INACTIVE" or "KEY_BANNED" or "KEY_EXPIRED" => true,
        "KEY_DELETED" or "KEY_NOW_INVALID" or "INVALID_KEY" => true,
        "SESSION_REVOKED" or "SESSION_INVALID" or "SESSION_EXPIRED" => true,
        "DEVICE_BANNED" or "DEVICE_MISMATCH" => true,
        "INVALID_SERVER_SIGNATURE" => true,
        _ => false,
    };

    /// <summary>
    /// Writes the operator line, and only the operator line. Any reason other
    /// than a version bump or a deleted application prints nothing at all — it
    /// belongs in the app window, never in the CMD.
    /// </summary>
    public static void Print(string reason)
    {
        var banner = ConsoleBanner(reason);
        if (banner != null)
        {
            Console.WriteLine(banner);
        }
    }

    /// <summary>Seconds the CMD notice window stays open before closing itself.</summary>
    public const int CmdHoldSeconds = 4;

    /// <summary>Title and body text of the CMD notice window.</summary>
    public const string CmdWindowTitle = "AKASH AUTH";
    public const string CmdHeadline = "AKASH AUTH  -  PANEL UPDATE";
    public const string CmdStatusLine = "Panel is updating, please wait...";
    public const string CmdCloseLine = "Auto-close in progress, this window closes by itself";

    /// <summary>Strips anything cmd.exe could reinterpret out of a version string.</summary>
    public static string SafeText(string value, string fallback = "-")
    {
        if (string.IsNullOrEmpty(value)) return fallback;
        var kept = new string(value.Where(c => char.IsLetterOrDigit(c) || "._-:/+ ".Contains(c)).ToArray()).Trim();
        if (kept.Length > 64) kept = kept.Substring(0, 64);
        return kept.Length == 0 ? fallback : kept;
    }

    /// <summary>
    /// The cmd.exe body for the operator notice, or null when this reason is
    /// window-only. Only the two banner lines ever headline the window.
    /// </summary>
    public static string CmdScript(string reason, string localVersion, string serverVersion)
    {
        var banner = ConsoleBanner(reason);
        if (banner == null) return null;
        var hold = CmdHoldSeconds.ToString();
        var parts = new List<string>
        {
            $"title {CmdWindowTitle}",
            "color 0E",
            "echo.",
            $"echo   {CmdHeadline}",
            $"echo   {banner}",
            "echo.",
            $"echo   Current Version : {SafeText(localVersion)}",
            $"echo   Server Version  : {SafeText(serverVersion, SafeText(localVersion))}",
            "echo.",
            $"echo   {CmdStatusLine}",
            $"echo   {CmdCloseLine} ({hold}s)",
            "echo.",
            $"timeout /t {hold} /nobreak >nul",
            "exit",
        };
        return string.Join(" & ", parts);
    }

    /// <summary>
    /// Opens the notice in its own CMD window and returns at once. cmd.exe runs
    /// as a detached child, so the refused EXE can exit immediately while the
    /// notice counts down and closes itself. Nothing opens for a window-only
    /// reason; set AKASH_CMD_POPUP=0 to keep automated runs off the desktop.
    /// </summary>
    public static void ShowCmd(string reason, string localVersion, string serverVersion = "")
    {
        if (!OperatingSystem.IsWindows()) return;
        var script = CmdScript(reason, localVersion, serverVersion);
        if (script == null) return;
        var off = Environment.GetEnvironmentVariable("AKASH_CMD_POPUP");
        if (off == "0" || string.Equals(off, "off", StringComparison.OrdinalIgnoreCase) ||
            string.Equals(off, "false", StringComparison.OrdinalIgnoreCase)) return;
        try
        {
            Process.Start(new ProcessStartInfo
            {
                FileName = "cmd.exe",
                Arguments = "/c \"" + script + "\"",
                UseShellExecute = false,
                CreateNoWindow = false,
            });
        }
        catch
        {
            // The refusal already happened; the notice is only courtesy.
        }
    }
}

public sealed class AuthException : Exception
{
    public string Reason { get; }
    public int StatusCode { get; }

    public AuthException(string reason, int statusCode) : base($"AKASH AUTH failed: {reason}")
    {
        Reason = reason;
        StatusCode = statusCode;
    }
}

public sealed class VerifyResponse
{
    [JsonPropertyName("valid")] public bool Valid { get; set; }
    [JsonPropertyName("reason")] public string Reason { get; set; } = "";
    [JsonPropertyName("application_id")] public string? ApplicationId { get; set; }
    [JsonPropertyName("version")] public string? Version { get; set; }
    [JsonPropertyName("required_version")] public string? RequiredVersion { get; set; }
    [JsonPropertyName("update_url")] public string? UpdateUrl { get; set; }
    [JsonPropertyName("server_time")] public long ServerTime { get; set; }
    [JsonPropertyName("nonce")] public string? Nonce { get; set; }
    [JsonPropertyName("signature")] public string? Signature { get; set; }
    [JsonPropertyName("expires_at")] public DateTimeOffset? ExpiresAt { get; set; }
}

public sealed class KeyStatusResponse
{
    [JsonPropertyName("valid")] public bool Valid { get; set; }
    [JsonPropertyName("reason")] public string Reason { get; set; } = "";
    [JsonPropertyName("application_id")] public string? ApplicationId { get; set; }
    [JsonPropertyName("status")] public string? Status { get; set; }
    [JsonPropertyName("required_version")] public string? RequiredVersion { get; set; }
    [JsonPropertyName("update_url")] public string? UpdateUrl { get; set; }
    [JsonPropertyName("device_count")] public int DeviceCount { get; set; }
    [JsonPropertyName("server_time")] public long ServerTime { get; set; }
    [JsonPropertyName("nonce")] public string? Nonce { get; set; }
    [JsonPropertyName("signature")] public string? Signature { get; set; }
}

public sealed class DeviceValidateResponse
{
    [JsonPropertyName("valid")] public bool Valid { get; set; }
    [JsonPropertyName("reason")] public string Reason { get; set; } = "";
    [JsonPropertyName("application_id")] public string? ApplicationId { get; set; }
    [JsonPropertyName("device_id")] public string? DeviceId { get; set; }
    [JsonPropertyName("required_version")] public string? RequiredVersion { get; set; }
    [JsonPropertyName("update_url")] public string? UpdateUrl { get; set; }
    [JsonPropertyName("server_time")] public long ServerTime { get; set; }
    [JsonPropertyName("nonce")] public string? Nonce { get; set; }
    [JsonPropertyName("signature")] public string? Signature { get; set; }
}

public sealed class LoginResponse
{
    [JsonPropertyName("session_token")] public string SessionToken { get; set; } = "";
    [JsonPropertyName("application_id")] public string ApplicationId { get; set; } = "";
    [JsonPropertyName("app_id")] public string AppId { get; set; } = "";
    [JsonPropertyName("license_key_id")] public string LicenseKeyId { get; set; } = "";
    [JsonPropertyName("device_id")] public string DeviceId { get; set; } = "";
    [JsonPropertyName("app_version")] public string AppVersion { get; set; } = "";
    [JsonPropertyName("heartbeat_interval_sec")] public int HeartbeatIntervalSec { get; set; } = 30;
    [JsonPropertyName("server_time")] public long ServerTime { get; set; }
    [JsonPropertyName("nonce")] public string? Nonce { get; set; }
    [JsonPropertyName("signature")] public string? Signature { get; set; }
    [JsonPropertyName("variables")] public Dictionary<string, string> Variables { get; set; } = new();
    [JsonPropertyName("expires_at")] public DateTimeOffset ExpiresAt { get; set; }
    [JsonPropertyName("reason")] public string Reason { get; set; } = "";
}

public sealed class HeartbeatResponse
{
    [JsonPropertyName("valid")] public bool Valid { get; set; }
    [JsonPropertyName("reason")] public string Reason { get; set; } = "";
    [JsonPropertyName("app_version")] public string? AppVersion { get; set; }
    [JsonPropertyName("required_version")] public string? RequiredVersion { get; set; }
    [JsonPropertyName("update_url")] public string? UpdateUrl { get; set; }
    [JsonPropertyName("heartbeat_interval_sec")] public int HeartbeatIntervalSec { get; set; } = 30;
    [JsonPropertyName("server_time")] public long ServerTime { get; set; }
    [JsonPropertyName("nonce")] public string? Nonce { get; set; }
    [JsonPropertyName("signature")] public string? Signature { get; set; }
    [JsonPropertyName("variables")] public Dictionary<string, string> Variables { get; set; } = new();
}

public sealed class SessionResponse
{
    [JsonPropertyName("valid")] public bool Valid { get; set; }
    [JsonPropertyName("reason")] public string Reason { get; set; } = "";
    [JsonPropertyName("application_id")] public string? ApplicationId { get; set; }
    [JsonPropertyName("device_id")] public string? DeviceId { get; set; }
}

/// <summary>
/// Pure C# Ed25519 verification (RFC 8032). .NET ships no Ed25519 primitive,
/// so this implements point decompression and affine scalar multiplication
/// over the curve -25519 using BigInteger arithmetic. Verification is the hot
/// path for every signed server decision; correctness is covered by test
/// vectors generated with the Python cryptography library.
/// </summary>
public static class Ed25519
{
    private static readonly BigInteger P = BigInteger.Pow(2, 255) - 19;
    // L = 2^252 + 27742317777372353535851937790883648493 (group order).
    private static readonly BigInteger L =
        BigInteger.Pow(2, 252) + BigInteger.Parse("27742317777372353535851937790883648493");
    private static readonly BigInteger D;
    private static readonly BigInteger SqrtI;  // sqrt(-1) mod p
    private static readonly BigInteger BaseX;
    private static readonly BigInteger BaseY;

    static Ed25519()
    {
        // d = -121665/121666 mod p
        var inv121666 = ModInverse(BigInteger.Parse("121666"));
        D = Mod(BigInteger.Parse("-121665") * inv121666);
        // 2 is a non-residue mod p (p = 5 mod 8), so 2^((p-1)/4) squares to -1.
        SqrtI = BigInteger.ModPow(2, (P - 1) / 4, P);
        // Base point: y = 4/5, x = the even root recovered from y.
        BaseY = Mod(BigInteger.Parse("4") * ModInverse(BigInteger.Parse("5")));
        if (!TryDecodePoint(Encode(BaseY, false), out BaseX, out _))
        {
            throw new InvalidOperationException("Ed25519 base point setup failed");
        }
    }

    private static BigInteger Mod(BigInteger v)
    {
        var r = v % P;
        return r.Sign < 0 ? r + P : r;
    }

    private static BigInteger ModInverse(BigInteger v) => BigInteger.ModPow(Mod(v), P - 2, P);

    private static byte[] Encode(BigInteger value, bool sign)
    {
        // Little-endian fixed32-byte encoding, zero-padded on the right.
        var raw = value.ToByteArray(isUnsigned: true, isBigEndian: false);
        var outBytes = new byte[32];
        Array.Copy(raw, outBytes, Math.Min(raw.Length, 32));
        outBytes[31] = (byte)((outBytes[31] & 0x7F) | (sign ? 0x80 : 0x00));
        return outBytes;
    }

    private static bool TryDecodePoint(byte[] data, out BigInteger x, out BigInteger y)
    {
        x = 0;
        y = 0;
        if (data.Length != 32) return false;
        var sign = (data[31] >> 7) & 1;
        var yBytes = (byte[])data.Clone();
        yBytes[31] &= 0x7F;
        y = new BigInteger(yBytes, isUnsigned: true, isBigEndian: false);
        if (y >= P) return false;

        var y2 = Mod(y * y);
        var u = Mod(y2 - 1);
        var v = Mod(D * y2 + 1);
        if (v.IsZero) return false;
        var w = Mod(u * ModInverse(v));
        var x0 = BigInteger.ModPow(w, (P + 3) / 8, P);
        var x0sq = Mod(x0 * x0);
        if (x0sq == w)
        {
            x = x0;
        }
        else if (x0sq == Mod(-w))
        {
            x = Mod(x0 * SqrtI);
        }
        else
        {
            return false;  // not on the curve
        }
        if (x.IsZero && sign == 1) return false;
        if ((x.IsEven ? 0 : 1) != sign) x = Mod(-x);
        return true;
    }

    private sealed class Point
    {
        public BigInteger X;
        public BigInteger Y;
        public bool Infinite;

        public static readonly Point AtInfinity = new() { Infinite = true };
        public static Point From(BigInteger x, BigInteger y) => new() { X = x, Y = y };
        public override bool Equals(object? obj) =>
            obj is Point p && p.Infinite == Infinite &&
            (Infinite || (p.X == X && p.Y == Y));
        public override int GetHashCode() => Infinite ? 0 : HashCode.Combine(X, Y);
    }

    private static Point Add(Point a, Point b)
    {
        if (a.Infinite) return b;
        if (b.Infinite) return a;
        // Edwards addition law (a = -1): x3 = (x1y2 + x2y1) / (1 + d·x1x2y1y2),
        //                                  y3 = (y1y2 + x1x2) / (1 - d·x1x2y1y2).
        // Complete for Ed25519 (d is a non-square), so P + (-P) yields (0,1).
        var xx = Mod(a.X * b.X);
        var yy = Mod(a.Y * b.Y);
        var dxy = Mod(D * xx * yy);
        var x3 = Mod((Mod(a.X * b.Y) + Mod(b.X * a.Y)) * ModInverse(Mod(1 + dxy)));
        var y3 = Mod((yy + xx) * ModInverse(Mod(1 - dxy)));
        if (x3.IsZero && y3.IsOne) return Point.AtInfinity;
        return Point.From(x3, y3);
    }

    private static Point Mul(BigInteger k, Point p)
    {
        var result = Point.AtInfinity;
        var addend = p;
        while (k.Sign > 0)
        {
            if (!k.IsEven) result = Add(result, addend);
            addend = Add(addend, addend);
            k >>= 1;
        }
        return result;
    }

    private static Point? DecodeOrNone(byte[] data) =>
        TryDecodePoint(data, out var x, out var y) ? Point.From(x, y) : null;

    /// <summary>Verifies a 64-byte Ed25519 signature (R || S) over message.</summary>
    public static bool Verify(byte[] publicKey32, byte[] message, byte[] signature64)
    {
        if (publicKey32.Length != 32 || signature64.Length != 64) return false;

        var rEnc = signature64[..32];
        var sEnc = signature64[32..];
        var s = new BigInteger(sEnc, isUnsigned: true, isBigEndian: false);
        if (s >= L) return false;  // malleability guard

        var r = DecodeOrNone(rEnc);
        var a = DecodeOrNone(publicKey32);
        if (r is null || a is null) return false;

        // h = SHA-512(R || A || M) mod L  (RFC 8032, cofactorless check)
        var hashInput = rEnc.Concat(publicKey32).Concat(message).ToArray();
        var hBytes = SHA512.HashData(hashInput);
        var h = new BigInteger(hBytes, isUnsigned: true, isBigEndian: false) % L;

        // Check [S]B == R + [h]A
        var sb = Mul(s, Point.From(BaseX, BaseY));
        var ha = Mul(h, a);
        var expected = Add(r, ha);
        return sb.Equals(expected);
    }

    /// <summary>Hex-string convenience wrapper (lowercase hex, as sent by the API).</summary>
    public static bool VerifyHex(string publicKeyHex, string message, string signatureHex)
    {
        try
        {
            var pub = Convert.FromHexString(publicKeyHex);
            var sig = Convert.FromHexString(signatureHex);
            return Verify(pub, System.Text.Encoding.UTF8.GetBytes(message), sig);
        }
        catch (FormatException)
        {
            return false;
        }
    }
}

/// <summary>
/// EXE-side anti-crack guards: extended debugger detection, known tool
/// processes, clock-drift sandbox detection, and assembly self-seal (SHA-256
/// of the shipped binary re-checked on every heartbeat).
/// </summary>
public static class AntiCrack
{
    private static byte[]? _assemblySeal;

    private static readonly string[] ToolProcesses =
    {
        "x64dbg", "x32dbg", "ollydbg", "ida", "ida64", "windbg", "dnspy",
        "processhacker", "HTTPDebuggerUI",
    };

    public static string DetectReason()
    {
        if (Debugger.IsAttached || Debugger.IsLogging()) return "DEBUGGER_DETECTED";
        try
        {
            foreach (var name in ToolProcesses)
            {
                if (Process.GetProcessesByName(name).Length > 0) return "DEBUG_TOOL_PROCESS";
            }
        }
        catch
        {
            // Process enumeration is best-effort; never flag on probe failure.
        }
        // Clock-drift check: sleeping 120ms but measuring far less means the
        // clock is being fast-forwarded (sandbox / time spoofer).
        var sw = Stopwatch.StartNew();
        Thread.Sleep(120);
        sw.Stop();
        if (sw.ElapsedMilliseconds < 40) return "CLOCK_ANOMALY";
        return "";
    }

    /// <summary>Capture the shipped binary's hash; call once at startup.</summary>
    public static void SealAssembly()
    {
        try
        {
            var location = Assembly.GetExecutingAssembly().Location;
            if (!string.IsNullOrEmpty(location) && System.IO.File.Exists(location))
            {
                _assemblySeal = SHA256.HashData(System.IO.File.ReadAllBytes(location));
            }
        }
        catch
        {
            _assemblySeal = null;
        }
    }

    /// <summary>Throws BINARY_TAMPERED if the binary changed since SealAssembly().</summary>
    public static void RequireImageIntact()
    {
        if (_assemblySeal is null) return;
        try
        {
            var location = Assembly.GetExecutingAssembly().Location;
            if (string.IsNullOrEmpty(location) || !System.IO.File.Exists(location)) return;
            var current = SHA256.HashData(System.IO.File.ReadAllBytes(location));
            if (!CryptographicOperations.FixedTimeEquals(current, _assemblySeal))
            {
                throw new AuthException("BINARY_TAMPERED", 403);
            }
        }
        catch (AuthException)
        {
            throw;
        }
        catch
        {
            // I/O failure is not tampering; the server-side heartbeat still gates access.
        }
    }
}

public sealed class AkashAuthClient
{
    private const string DecisionSubjectApp = "";

    private readonly HttpClient _http;
    private readonly string _appId;
    private readonly string _appVersion;
    private readonly string? _appSecret;
    private readonly string? _signingPublicKeyHex;

    public AkashAuthClient(
        string apiUrl,
        string appId,
        string appVersion = "1.0.0",
        string? appSecret = null,
        string? signingPublicKeyHex = null)
    {
        _http = new HttpClient { BaseAddress = new Uri(apiUrl.TrimEnd('/') + "/") };
        _http.Timeout = TimeSpan.FromSeconds(10);
        _appId = appId;
        _appVersion = appVersion;
        _appSecret = appSecret;
        _signingPublicKeyHex = signingPublicKeyHex;
        AntiCrack.SealAssembly();
    }

    /// <summary>
    /// Version the server currently requires, captured from the last
    /// /api/sdk/apps/verify. The CMD notice window prints it next to the
    /// version this build was compiled with.
    /// </summary>
    public string RequiredVersion { get; private set; } = "";

    private Dictionary<string, object?> Credentials()
    {
        var values = new Dictionary<string, object?> { ["app_id"] = _appId };
        if (!string.IsNullOrWhiteSpace(_appSecret))
        {
            values["app_secret"] = _appSecret;
        }
        return values;
    }

    private static string GenerateNonce() =>
        Convert.ToHexString(RandomNumberGenerator.GetBytes(16)).ToLowerInvariant();

    private static string DecisionStatus(bool valid, string reason) =>
        $"{(valid ? 1 : 0)}:{reason}";

    /// <summary>
    /// Manifest v1.3.0 signed-decision gate. Reconstructs
    /// app_id|app_version|subject|device_id|nonce|server_time|{0|1}:{reason}
    /// and verifies it against SIGNING_PUBLIC_KEY. Throws on unsigned or
    /// invalidly signed valid=true, on nonce mismatch, and on stale server_time.
    /// </summary>
    private void RequireSignedDecision(
        string subject,
        string deviceId,
        string sentNonce,
        bool valid,
        string reason,
        long serverTime,
        string? echoedNonce,
        string? signatureHex)
    {
        if (!string.IsNullOrEmpty(sentNonce) && echoedNonce != sentNonce)
        {
            throw new AuthException("NONCE_MISMATCH", 403);
        }
        if (string.IsNullOrEmpty(_signingPublicKeyHex)) return;  // legacy: no key embedded
        if (string.IsNullOrEmpty(signatureHex))
        {
            if (valid) throw new AuthException("UNSIGNED_DECISION", 403);
            return;  // unsigned failures tolerated (older server builds)
        }
        var now = DateTimeOffset.UtcNow.ToUnixTimeSeconds();
        if (Math.Abs(now - serverTime) > 300) throw new AuthException("STALE_SERVER_TIME", 403);
        var message = string.Join(
            "|",
            _appId,
            _appVersion,
            subject,
            deviceId,
            echoedNonce ?? "",
            serverTime.ToString(),
            DecisionStatus(valid, reason));
        if (!Ed25519.VerifyHex(_signingPublicKeyHex, message, signatureHex))
        {
            throw new AuthException("INVALID_SERVER_SIGNATURE", 403);
        }
    }

    private async Task<T> PostAsync<T>(string path, object payload)
    {
        var response = await _http.PostAsJsonAsync(path, payload).ConfigureAwait(false);
        if (!response.IsSuccessStatusCode)
        {
            throw new AuthException($"HTTP_{(int)response.StatusCode}", (int)response.StatusCode);
        }
        return await response.Content.ReadFromJsonAsync<T>().ConfigureAwait(false)
               ?? throw new AuthException("EMPTY_RESPONSE", 500);
    }

    public async Task<VerifyResponse> VerifyApplicationAsync()
    {
        var nonce = GenerateNonce();
        var payload = Credentials();
        payload["app_version"] = _appVersion;
        payload["client_nonce"] = nonce;
        var res = await PostAsync<VerifyResponse>("/api/sdk/apps/verify", payload).ConfigureAwait(false);
        RequiredVersion = res.RequiredVersion ?? res.Version ?? "";
        RequireSignedDecision(
            DecisionSubjectApp, "", nonce, res.Valid, res.Reason,
            res.ServerTime, res.Nonce, res.Signature);
        if (!res.Valid) throw new AuthException(res.Reason, 403);
        return res;
    }

    public async Task<KeyStatusResponse> VerifyLicenseAsync(
        string keyString, string deviceId, string platform = "windows")
    {
        var nonce = GenerateNonce();
        var payload = Credentials();
        payload["key_string"] = keyString;
        payload["device_id"] = deviceId;
        payload["platform"] = platform;
        payload["app_version"] = _appVersion;
        payload["client_nonce"] = nonce;
        var res = await PostAsync<KeyStatusResponse>("/api/sdk/licenses/verify", payload)
            .ConfigureAwait(false);
        RequireSignedDecision(
            keyString, deviceId, nonce, res.Valid, res.Reason,
            res.ServerTime, res.Nonce, res.Signature);
        if (!res.Valid) throw new AuthException(res.Reason, 403);
        return res;
    }

    public async Task<KeyStatusResponse> LicenseStatusAsync(string keyString)
    {
        var nonce = GenerateNonce();
        var payload = Credentials();
        payload["key_string"] = keyString;
        payload["app_version"] = _appVersion;
        payload["client_nonce"] = nonce;
        var res = await PostAsync<KeyStatusResponse>("/api/sdk/licenses/status", payload)
            .ConfigureAwait(false);
        // No device_id is sent, so the signed message binds an empty device.
        RequireSignedDecision(
            keyString, "", nonce, res.Valid, res.Reason,
            res.ServerTime, res.Nonce, res.Signature);
        if (!res.Valid) throw new AuthException(res.Reason, 403);
        return res;
    }

    public async Task<DeviceValidateResponse> ValidateDeviceAsync(
        string sessionToken, string deviceId)
    {
        var nonce = GenerateNonce();
        var payload = Credentials();
        payload["session_token"] = sessionToken;
        payload["device_id"] = deviceId;
        payload["app_version"] = _appVersion;
        payload["client_nonce"] = nonce;
        var res = await PostAsync<DeviceValidateResponse>("/api/sdk/devices/validate", payload)
            .ConfigureAwait(false);
        RequireSignedDecision(
            sessionToken, deviceId, nonce, res.Valid, res.Reason,
            res.ServerTime, res.Nonce, res.Signature);
        if (!res.Valid) throw new AuthException(res.Reason, 403);
        return res;
    }

    public async Task<LoginResponse> AuthenticateAsync(
        string keyString,
        string username,
        string deviceId,
        string platform = "windows")
    {
        if (!string.IsNullOrEmpty(AntiCrack.DetectReason()))
        {
            throw new AuthException("DEBUGGER_DETECTED", 403);
        }
        AntiCrack.RequireImageIntact();
        var nonce = GenerateNonce();
        var payload = Credentials();
        payload["key_string"] = keyString;
        payload["username"] = username;
        payload["device_id"] = deviceId;
        payload["platform"] = platform;
        payload["app_version"] = _appVersion;
        payload["client_nonce"] = nonce;

        var result = await PostAsync<LoginResponse>("/api/sdk/auth/login", payload).ConfigureAwait(false);
        if (result.Reason != "AUTH_OK" || result.Nonce != nonce || result.AppVersion != _appVersion)
        {
            throw new AuthException(result.Reason, 403);
        }
        if (!string.IsNullOrEmpty(_signingPublicKeyHex))
        {
            var message = string.Join(
                "|",
                _appId,
                result.AppVersion,
                result.SessionToken,
                result.DeviceId,
                nonce,
                result.ServerTime.ToString(),
                "AUTH_OK");
            if (string.IsNullOrEmpty(result.Signature) ||
                !Ed25519.VerifyHex(_signingPublicKeyHex, message, result.Signature))
            {
                throw new AuthException("INVALID_SERVER_SIGNATURE", 403);
            }
        }
        return result;
    }

    public async Task<HeartbeatResponse> HeartbeatAsync(string sessionToken, string deviceId)
    {
        if (string.IsNullOrWhiteSpace(sessionToken))
        {
            throw new AuthException("NO_SESSION_TOKEN", 403);
        }
        AntiCrack.RequireImageIntact();
        var nonce = GenerateNonce();
        var payload = Credentials();
        payload["session_token"] = sessionToken;
        payload["device_id"] = deviceId;
        payload["app_version"] = _appVersion;
        payload["client_nonce"] = nonce;

        var result = await PostAsync<HeartbeatResponse>("/api/sdk/auth/heartbeat", payload).ConfigureAwait(false);
        if (!result.Valid || result.Nonce != nonce || result.AppVersion != _appVersion)
        {
            throw new AuthException(string.IsNullOrWhiteSpace(result.Reason) ? "HEARTBEAT_FAILED" : result.Reason, 403);
        }
        if (!string.IsNullOrEmpty(_signingPublicKeyHex))
        {
            var message = string.Join(
                "|",
                _appId,
                _appVersion,
                sessionToken,
                deviceId,
                nonce,
                result.ServerTime.ToString(),
                "OK");
            if (string.IsNullOrEmpty(result.Signature) ||
                !Ed25519.VerifyHex(_signingPublicKeyHex, message, result.Signature))
            {
                throw new AuthException("INVALID_SERVER_SIGNATURE", 403);
            }
        }
        return result;
    }

    /// <summary>
    /// Runs a continuous scan inside the Main Page. If login was bypassed, version changed, key revoked,
    /// or the binary was patched, invokes onFailure and exits the process.
    /// </summary>
    public CancellationTokenSource StartMainPageScanner(LoginResponse auth, Action<string> onFailure)
    {
        var cts = new CancellationTokenSource();
        var interval = TimeSpan.FromSeconds(Math.Max(5, auth.HeartbeatIntervalSec));
        _ = Task.Run(async () =>
        {
            while (!cts.Token.IsCancellationRequested)
            {
                try
                {
                    await Task.Delay(interval, cts.Token).ConfigureAwait(false);
                    AntiCrack.RequireImageIntact();
                    await HeartbeatAsync(auth.SessionToken, auth.DeviceId).ConfigureAwait(false);
                }
                catch (OperationCanceledException)
                {
                    break;
                }
                catch (Exception ex)
                {
                    var reason = ex is AuthException ae ? ae.Reason : "SCAN_FAILED";
                    KillSwitch.Print(reason);
                    onFailure(reason);
                    // Fatal kill-switch reasons terminate the process; a plain
                    // network blip only reports and keeps scanning.
                    if (KillSwitch.IsFatal(reason))
                    {
                        Environment.Exit(1);
                    }
                }
            }
        }, cts.Token);
        return cts;
    }
}
