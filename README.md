# AKASH AUTH

Minimal, universal license authentication platform. Two UI sections only: **Applications** and **Create Key**. All license decisions are made server-side by the FastAPI backend; the Next.js frontend is an admin console.

## Layout

```
backend/          FastAPI + SQLAlchemy + PostgreSQL + Alembic
frontend/         Next.js 15 + TypeScript + Tailwind CSS v4 admin UI
sdk-examples/     Python, C++, C# and Android reference clients
```

## Quick start

### 1. PostgreSQL

Create a database and user, then set `DATABASE_URL` in `backend/.env`:

```
DATABASE_URL=postgresql+asyncpg://akash:akash@localhost:5432/akash_auth
```

`docker-compose.yml` at the repository root starts a local PostgreSQL instance if Docker is available.

### 2. Backend

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate ; macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
# edit .env: set strong JWT_SECRET and APP_SECRET_MASTER_KEY
alembic upgrade head
ADMIN_EMAIL=admin@example.com ADMIN_PASSWORD='a-strong-password' python bootstrap_admin.py
uvicorn app.main:app --reload --port 8000
```

API docs: `http://localhost:8000/docs`
AI integration manifest: `http://localhost:8000/api/integration/manifest`

### 3. Frontend

```bash
cd frontend
npm install
cp .env.example .env.local
npm run dev
```

Open `http://localhost:3000` and sign in with the admin account created above.

## Workflow

1. **Applications → Create Application** — enter a name; `app_...` APP_ID is generated.
2. Open the application → **Application Credentials** → copy APP_ID, APP_SECRET, API_URL, PUBLIC_KEY, PRODUCT_ID.
3. **Create Key** — choose that application, duration (1/7/30/90/365 days or Lifetime) and device limit.
4. Give the credentials to an AI coding agent and tell it to read `/api/integration/manifest`.
5. The agent implements the REST protocol in your project; credentials do not edit source code.

## Credential security

- `APP_SECRET`, `PUBLIC_KEY` and `PRODUCT_ID` are deterministic HMAC-SHA256 derivations of `APP_ID` using `APP_SECRET_MASTER_KEY`.
- The master key is environment-only: never stored in the database, never returned by the API, never shipped to browsers or client binaries.
- `APP_SECRET` is optional in SDK requests and allows a trusted server component to prove application identity. Client/mobile/desktop code must not contain it.
- Only SHA-256 hashes of session tokens are stored. Admin passwords use Argon2id.

## API summary

| Endpoint | Purpose |
| --- | --- |
| `POST /api/auth/login` | Admin JWT login |
| `GET /api/admin/applications` | List applications |
| `POST /api/admin/applications` | Create application |
| `GET /api/admin/applications/{app_id}/credentials` | Derived credentials (admin only) |
| `DELETE /api/admin/applications/{app_id}` | Delete application and its data |
| `GET/POST /api/admin/keys` | List / create keys |
| `PATCH/DELETE /api/admin/keys/{key_id}` | Change status / delete key |
| `GET /api/admin/audit-logs` | Recent admin actions |
| `GET /api/admin/applications/{app_id}/releases` | List uploaded update files |
| `POST /api/admin/applications/{app_id}/releases` | Upload update file (EXE/DLL/…, up to 200 MB) |
| `PATCH/DELETE /api/admin/releases/{release_id}` | Publish / hide / pin / unpin / delete an update file |
| `GET /api/admin/applications/{app_id}/update-manifest` | Preview the manifest a loader would see |
| `POST /api/admin/updates/check` | Dry-run: which files would a loader update |
| `POST /api/sdk/apps/verify` | Application verification (returns `update_manifest_url`) |
| `GET /api/sdk/updates/manifest?app_id=` | Latest published update files + SHA-256 + download links |
| `POST /api/sdk/updates/check` | Compare local SHA-256 hashes → list of files to update |
| `GET /api/sdk/updates/{release_id}/download` | Download an update file |
| `POST /api/sdk/licenses/verify` | License verification + device binding |
| `POST /api/sdk/licenses/status` | Non-mutating license status |
| `POST /api/sdk/auth/login` | User authentication → session token |
| `POST /api/sdk/auth/validate` | Session validation |
| `POST /api/sdk/devices/validate` | Device validation |
| `GET /api/integration/manifest` | AI-readable protocol manifest |
| `GET /api/health` | Health check |

Failure reason codes (`KEY_EXPIRED`, `KEY_BANNED`, `KEY_INACTIVE`, `DEVICE_LIMIT_REACHED`, `SESSION_EXPIRED`, `KEY_NOW_INVALID`, etc.) are enumerated in the manifest. Clients must fail closed on any non-success reason.

## AI agent handoff prompt

> Integrate AKASH AUTH into this project. Read `GET {API_URL}/api/integration/manifest` for the protocol. Configure APP_ID, PUBLIC_KEY, PRODUCT_ID and API_URL from the supplied credentials; keep APP_SECRET in trusted server configuration only. Call `/api/sdk/licenses/verify`, then `/api/sdk/auth/login`, then `/api/sdk/auth/validate` before protected actions. Deny access on every failure reason code. Do not embed credentials in client-side code.

## Tests and builds

```bash
cd backend && python -m pytest -q
cd frontend && npm run typecheck && npm run build
```

SDK examples are reference implementations; see `sdk-examples/README.md`.

## Open login (any username / any password)

The panel login form (`POST /api/auth/login`) is a separate system from the
licence-key login the SDK clients use (`POST /api/sdk/auth/login`). The switch
below only touches the username/password surface.

* `OPEN_ADMIN_LOGIN=true` in the environment, **or** the runtime row
  `admin.open_login` in `key_values`.
* The panel flips it from **Security -> Open login** (GET/POST
  `/api/auth/open-login`).
* While it is on, ANY username with ANY password signs in. An unknown username
  is auto-provisioned as a real `admins` row (with an unusable random password
  hash) because every admin call resolves the token subject back to a live
  admin.
* Still enforced: the signed single-use login challenge, the `AKASH_TRAP_`
  honeytoken, the IP allowlist and the per-path rate limit.
* Off by default - the real password + TOTP gate stays in place.

## Public application catalog (login page)

`GET /api/public/applications` returns the active applications as
`{app_id, name, version}`. The public login page lists them, so a visitor sees
which builds are protected before signing in. No secret, key count or owner is
ever exposed.


## Open login (any key)

An application can accept **any** key string. Off by default, and it never
loosens the kill-switch: the app can still be disabled, the version is still
enforced, and a key that exists but is banned is still refused.

Turn it on for one application with the switch in the panel
(Applications -> Server Variables -> "Open login (any key)"), or with the API:

```
PUT /api/admin/applications/{app_id}/variables/open_login
{"value": "1"}
```

Accepted values: `1`, `true`, `yes`, `on`, `enabled`, `open`.

Turn it on globally through the environment (comma separated app_ids, `*` for
every application):

```
OPEN_KEY_APPS=app_22f0ef09f1a3efd8af2f14ff,app_24a4591c07034311c776d51e
```

What happens on login with an unknown key: the typed string becomes a real key
row (active, lifetime, unlimited devices, label `auto (open login)`), so
sessions, devices, the heartbeat and the panel keep working unchanged. Keys
longer than the 32 character column are folded into a stable digest. The admin
can ban such a key like any other one.

## Payload inside the EXE

The loader can carry its payload inside the executable instead of downloading
it on the first run.

* C#: `sdk-examples/csharp/AkashLauncher.cs`
  * `AkashLoaderPayload.gz` - the loader stub (already supported).
  * `AkashRealPayload.gz` - the real EXE, gzip compressed, added as an
    embedded resource. `StartAsync(..., realPayloadResource: ...)` extracts it
    on the first run; a newer release on the server still replaces it.
* C++: `sdk-examples/cpp/akash_payload.h`
  * `akash::payload::EnsureEmbedded(IDR_AKASH_PAYLOAD, targetPath)` writes an
    RCDATA resource to disk. With `akash_anti_crack.h` included, an optional
    SHA-256 is verified before the file is put in place.
