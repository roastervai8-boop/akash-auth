# AKASH AUTH SDK examples

Reference clients for `akash-auth/v1`. They are complete implementations, not stubs.

| Directory | Stack | Files |
| --- | --- | --- |
| `python/` | Python 3.11+ | `akash_auth_client.py` (httpx) |
| `cpp/` | C++17 | `akash_auth_client.h`, `akash_auth_client.cpp` (libcurl + nlohmann/json) |
| `csharp/` | .NET 6+ | `AkashAuthClient.cs` (HttpClient), `AkashUpdater.cs` (online EXE/DLL auto-update) |
| `android/` | Android Java | `AkashAuthClient.java` (OkHttp + org.json) |

All clients follow the same flow:

1. `POST /api/sdk/apps/verify`
2. `POST /api/sdk/licenses/verify` with a stable device ID
3. `POST /api/sdk/auth/login` → session token
4. `POST /api/sdk/auth/validate` and `POST /api/sdk/devices/validate` before protected actions

APP_SECRET is optional in requests and must only be supplied from trusted server code. Never ship it in an APK, desktop binary or browser bundle. Fail closed on every error or non-success reason code.
