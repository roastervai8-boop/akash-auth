# AKASH AUTH C# client

Requires .NET 6+ and `System.Net.Http.Json` (included in the shared framework).

```csharp
var client = new AkashAuthClient("http://localhost:8000", "app_...", null);
await client.VerifyLicenseAsync("ea8dab6a", "stable-device-id");
var auth = await client.AuthenticateAsync("ea8dab6a", "user", "stable-device-id");
await client.ValidateSessionAsync(auth.SessionToken);
await client.ValidateDeviceAsync(auth.SessionToken, "stable-device-id");
```

Pass APP_SECRET only from trusted server configuration. Store `SessionToken` with DPAPI or the platform credential store and fail closed on `AuthException`.

## Auto-update (`AkashUpdater.cs`)

Upload your loader EXE / DLLs in the panel (**Workspace -> Updates**), copy the manifest link shown there, and drop `AkashUpdater.cs` into your loader project.

```csharp
// once at startup: remove leftovers from the previous update
AkashUpdater.CleanupOld(AppContext.BaseDirectory);

// check the manifest, download changed files, verify SHA-256, swap them in, restart
var result = await AkashUpdater.CheckAndUpdateAsync(
    apiUrl: "https://akash-auth-api.onrender.com",
    appId: APP_ID,
    targetDirectory: AppContext.BaseDirectory,
    exeName: "Loader.exe");
if (!string.IsNullOrEmpty(result.Error)) Console.WriteLine(result.Error);
if (result.Restarting) return; // the updater already started the new process

// or keep it running in the background:
_ = AkashUpdater.StartAutoUpdateLoop(
    apiUrl: "https://akash-auth-api.onrender.com",
    appId: APP_ID,
    targetDirectory: AppContext.BaseDirectory,
    exeName: "Loader.exe",
    interval: TimeSpan.FromMinutes(10));
```

How it works:

- `GET /api/sdk/updates/manifest?app_id=...` returns the newest published file per file name with its `sha256` and `download_url`.
- Files marked **pinned** are always installed; **optional** ones only when the loader already has a file with that name.
- Runs are idempotent: if the local SHA-256 already matches, nothing is downloaded.
- A running EXE cannot be overwritten on Windows, so the old file is renamed to `.old`, the new file moved into place, and the loader restarted with an `update` argument. `CleanupOld` deletes `.old` files on the next start.
- Nothing is ever accepted without matching the manifest's SHA-256; a mismatch returns an error and leaves the old file untouched.
