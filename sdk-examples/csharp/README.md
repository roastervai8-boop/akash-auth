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

Upload your loader EXE / DLLs in the panel (**Workspace -> Updates**). Every file in the list has a **Copy link** button — paste that link into your loader. Nothing else to configure.

```csharp
// the URL you copied with "Copy link" in the panel
private const string UPDATE_LINK = "https://akash-auth-api.onrender.com/api/sdk/updates/<id>/download";

// once at startup: remove leftovers from the previous update
AkashUpdater.CleanupOld(AppContext.BaseDirectory);

// check the link, download if changed, verify SHA-256, swap in, restart
var result = await AkashUpdater.CheckAndUpdateFromLinkAsync(
    UPDATE_LINK, AppContext.BaseDirectory, "Loader.exe");
if (!string.IsNullOrEmpty(result.Error)) Console.WriteLine(result.Error);
if (result.Restarting) return; // the updater already started the new process

// or keep checking in the background:
_ = AkashUpdater.StartAutoUpdateLoopFromLink(
    UPDATE_LINK, AppContext.BaseDirectory, "Loader.exe", TimeSpan.FromMinutes(10));
```

How the one-link update works:

- `{link}` itself downloads the file (open it in a browser to test). `{link}/meta` returns its `file_name` + `sha256`.
- If the local file's SHA-256 already matches, nothing is downloaded.
- A running EXE cannot be overwritten on Windows, so the old file is renamed to `.old`, the new file moved into place, and the loader restarted with an `update` argument. `CleanupOld` deletes `.old` files on the next start.
- Nothing is ever accepted without matching the SHA-256; a mismatch returns an error and leaves the old file untouched.
- Re-upload a new build with the same file name for a new link; paste the new link into the loader.

### Manifest mode (optional, for many files at once)

If you would rather keep one manifest URL per application, the older API is still there: `GET /api/sdk/updates/manifest?app_id=...` returns the newest published file per file name, and `CheckAndUpdateAsync` / `StartAutoUpdateLoop` take `apiUrl` + `appId` exactly as before. Admin-side `PATCH /api/admin/releases/{id}?is_published=...&is_active=...` (hide / pin) and `GET /api/admin/applications/{app_id}/update-manifest` remain available for scripts.

## Global loader (`AkashLauncher.cs` + `AkashLoaderApp.cs`)

Every application starts through **the loader** after the license gate passed: the loader shows the loading screen, downloads the file behind the **one global link** (Workspace -> Updates -> **Global loader link**) when its SHA-256 changed, verifies it and then runs the real EXE.

The generated `AkashMainGate.cs` calls `AkashLoader.StartAsync(...)` after `UnlockAsync` returns `Ok`, so the gate -> loader -> real EXE order is already wired in the snippet pack.

- `AkashLauncher.cs` — `AkashLoader.StartAsync` (stub side) and `AkashLoader.ExecLoaderAsync` (loader side); ships in the same project as `AkashUpdater.cs`.
- `AkashLoaderApp.cs` — the tiny `AkashLoader.exe` entry point. Build it once, gzip it and add it to each app as the embedded resource `AkashLoaderPayload.gz` (EmbeddedResource, `LogicalName` unchanged). The C++ integration instead places `AkashLoader.exe` next to the app EXE.
- `AkashLoader.PayloadResource` can be overridden with the `payloadResource` argument of `StartAsync` (the gate passes `AkashLoaderPayload.gz`).

Files on disk: `%LOCALAPPDATA%\AkashLoader\loader\AkashLoader.exe` (extracted loader), `%LOCALAPPDATA%\AkashLoader\files\AkashReal.exe` (the file behind the link, verified by SHA-256 on every check). The link is checked every 10 minutes while the app runs; a new upload lands as `AkashReal.exe.next` while the app is running and is promoted on the next start.

The global link is also served at `GET /api/sdk/updates/loader` (and `loader_link` in `/api/sdk/apps/verify` + `/api/sdk/auth/login`), so an app generated before the link was set still finds it at runtime.
