# AKASH AUTH C# client

Requires .NET 6+ and `System.Net.Http.Json` (included in the shared framework).

```csharp
var client = new AkashAuthClient("http://localhost:8000", "app_...", null);
await client.VerifyLicenseAsync("AKSH-XXXX-XXXX-XXXX-XXXX", "stable-device-id");
var auth = await client.AuthenticateAsync("AKSH-XXXX-XXXX-XXXX-XXXX", "user", "stable-device-id");
await client.ValidateSessionAsync(auth.SessionToken);
await client.ValidateDeviceAsync(auth.SessionToken, "stable-device-id");
```

Pass APP_SECRET only from trusted server configuration. Store `SessionToken` with DPAPI or the platform credential store and fail closed on `AuthException`.
