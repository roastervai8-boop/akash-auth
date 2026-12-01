using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Net.Http;
using System.Net.Http.Json;
using System.Security.Cryptography;
using System.Text.Json.Serialization;
using System.Threading;
using System.Threading.Tasks;

namespace Akash.Auth;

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
    [JsonPropertyName("expires_at")] public DateTimeOffset? ExpiresAt { get; set; }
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

public sealed class AkashAuthClient
{
    private readonly HttpClient _http;
    private readonly string _appId;
    private readonly string _appVersion;
    private readonly string? _appSecret;

    public AkashAuthClient(string apiUrl, string appId, string appVersion = "1.0.0", string? appSecret = null)
    {
        _http = new HttpClient { BaseAddress = new Uri(apiUrl.TrimEnd('/') + "/") };
        _http.Timeout = TimeSpan.FromSeconds(10);
        _appId = appId;
        _appVersion = appVersion;
        _appSecret = appSecret;
    }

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
        var payload = Credentials();
        payload["app_version"] = _appVersion;
        var res = await PostAsync<VerifyResponse>("/api/sdk/apps/verify", payload).ConfigureAwait(false);
        if (!res.Valid) throw new AuthException(res.Reason, 403);
        return res;
    }

    public async Task<LoginResponse> AuthenticateAsync(
        string keyString,
        string username,
        string deviceId,
        string platform = "windows")
    {
        if (Debugger.IsAttached) throw new AuthException("DEBUGGER_DETECTED", 403);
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
        return result;
    }

    public async Task<HeartbeatResponse> HeartbeatAsync(string sessionToken, string deviceId)
    {
        if (string.IsNullOrWhiteSpace(sessionToken))
        {
            throw new AuthException("NO_SESSION_TOKEN", 403);
        }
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
        return result;
    }

    /// <summary>
    /// Runs a continuous scan inside the Main Page. If login was bypassed, version changed, or key revoked,
    /// invokes onFailure and exits the process.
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
                    await HeartbeatAsync(auth.SessionToken, auth.DeviceId).ConfigureAwait(false);
                }
                catch (OperationCanceledException)
                {
                    break;
                }
                catch (Exception ex)
                {
                    onFailure(ex is AuthException ae ? ae.Reason : "SCAN_FAILED");
                    Environment.Exit(1);
                    break;
                }
            }
        }, cts.Token);
        return cts;
    }
}
