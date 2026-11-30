using System;
using System.Collections.Generic;
using System.Net.Http;
using System.Net.Http.Json;
using System.Text.Json.Serialization;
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
    [JsonPropertyName("expires_at")] public DateTimeOffset? ExpiresAt { get; set; }
}

public sealed class LoginResponse
{
    [JsonPropertyName("session_token")] public string SessionToken { get; set; } = "";
    [JsonPropertyName("application_id")] public string ApplicationId { get; set; } = "";
    [JsonPropertyName("license_key_id")] public string LicenseKeyId { get; set; } = "";
    [JsonPropertyName("device_id")] public string DeviceId { get; set; } = "";
    [JsonPropertyName("expires_at")] public DateTimeOffset ExpiresAt { get; set; }
    [JsonPropertyName("reason")] public string Reason { get; set; } = "";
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
    private readonly string? _appSecret;

    public AkashAuthClient(string apiUrl, string appId, string? appSecret = null)
    {
        _http = new HttpClient { BaseAddress = new Uri(apiUrl.TrimEnd('/') + "/") };
        _http.Timeout = TimeSpan.FromSeconds(10);
        _appId = appId;
        _appSecret = appSecret; // load from server-side configuration only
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

    private static void EnsureSuccess(VerifyResponse response)
    {
        if (!response.Valid)
        {
            throw new AuthException(response.Reason, 403);
        }
    }

    public Task<VerifyResponse> VerifyApplicationAsync()
        => PostAsync<VerifyResponse>("/api/sdk/apps/verify", Credentials());

    public async Task<VerifyResponse> VerifyLicenseAsync(
        string keyString,
        string deviceId,
        string platform = "csharp",
        string appVersion = "1.0.0")
    {
        var payload = Credentials();
        payload["key_string"] = keyString;
        payload["device_id"] = deviceId;
        payload["platform"] = platform;
        payload["app_version"] = appVersion;
        var result = await PostAsync<VerifyResponse>("/api/sdk/licenses/verify", payload).ConfigureAwait(false);
        EnsureSuccess(result);
        return result;
    }

    public Task<VerifyResponse> LicenseStatusAsync(string keyString)
    {
        var payload = Credentials();
        payload["key_string"] = keyString;
        return PostAsync<VerifyResponse>("/api/sdk/licenses/status", payload);
    }

    public async Task<LoginResponse> AuthenticateAsync(
        string keyString,
        string username,
        string deviceId,
        string platform = "csharp",
        string appVersion = "1.0.0")
    {
        var payload = Credentials();
        payload["key_string"] = keyString;
        payload["username"] = username;
        payload["device_id"] = deviceId;
        payload["platform"] = platform;
        payload["app_version"] = appVersion;
        var result = await PostAsync<LoginResponse>("/api/sdk/auth/login", payload).ConfigureAwait(false);
        if (result.Reason != "AUTH_OK")
        {
            throw new AuthException(result.Reason, 403);
        }
        return result;
    }

    public async Task<SessionResponse> ValidateSessionAsync(string sessionToken)
    {
        var result = await PostAsync<SessionResponse>(
            "/api/sdk/auth/validate",
            new Dictionary<string, object?> { ["session_token"] = sessionToken }
        ).ConfigureAwait(false);
        if (!result.Valid)
        {
            throw new AuthException(result.Reason, 403);
        }
        return result;
    }

    public async Task<SessionResponse> ValidateDeviceAsync(string sessionToken, string deviceId)
    {
        var result = await PostAsync<SessionResponse>(
            "/api/sdk/devices/validate",
            new Dictionary<string, object?>
            {
                ["session_token"] = sessionToken,
                ["device_id"] = deviceId,
            }
        ).ConfigureAwait(false);
        if (!result.Valid)
        {
            throw new AuthException(result.Reason, 403);
        }
        return result;
    }
}
