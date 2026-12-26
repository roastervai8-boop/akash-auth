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
