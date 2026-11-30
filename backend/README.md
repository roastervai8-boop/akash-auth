# AKASH AUTH backend

FastAPI + PostgreSQL API for server-side license authentication.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env
alembic upgrade head
ADMIN_EMAIL=admin@example.com ADMIN_PASSWORD='a-strong-password' python bootstrap_admin.py
uvicorn app.main:app --reload --port 8000
```

In development the app also creates tables automatically on startup. Production requires Alembic.

## Environment

| Variable | Purpose |
| --- | --- |
| `ENVIRONMENT` | `development` or `production`; production enforces strong secrets |
| `DATABASE_URL` | async PostgreSQL URL (`postgresql+asyncpg://...`) |
| `PUBLIC_API_URL` | API_URL value returned in application credentials |
| `JWT_SECRET` | signs admin access tokens; >=32 chars in production |
| `APP_SECRET_MASTER_KEY` | root key for APP_SECRET/PUBLIC_KEY derivation; never exposed |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | admin token lifetime |
| `ALLOWED_ORIGINS` | JSON list of allowed browser origins |
| `RATE_LIMIT_PER_MINUTE` | sliding-window request cap per client and path |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | used once by `bootstrap_admin.py` |

## API surface

Admin (bearer JWT from `POST /api/auth/login`):

- `GET/POST /api/admin/applications`
- `GET/DELETE /api/admin/applications/{app_id}`
- `GET /api/admin/applications/{app_id}/credentials`
- `GET/POST /api/admin/keys`
- `PATCH/DELETE /api/admin/keys/{key_id}`
- `GET /api/admin/audit-logs`

SDK (public, no secret in requests):

- `POST /api/sdk/apps/verify`
- `POST /api/sdk/licenses/verify`
- `POST /api/sdk/licenses/status`
- `POST /api/sdk/auth/login`
- `POST /api/sdk/auth/validate`
- `POST /api/sdk/devices/validate`

AI-readable manifest: `GET /api/integration/manifest` (alias: `/api/docs/integration.json`).
Health: `GET /api/health`.

## Security model

- Admin passwords hashed with Argon2id; tokens are HS256 JWTs.
- APP_SECRET, PUBLIC_KEY and PRODUCT_ID are deterministic HMAC-SHA256 derivations of APP_ID under `APP_SECRET_MASTER_KEY`. The master key never leaves the server.
- SDK calls never require APP_SECRET; server-side license state is authoritative.
- Session tokens are returned once; only SHA-256 hashes are stored.
- Device binding is unique per application/device and enforced against each key's device limit.
- Admin mutations are written to audit logs. Rate limiting and CORS are enabled.

## Test

```bash
python -m pytest -q
```

Tests use in-memory SQLite via `aiosqlite`; no PostgreSQL server is required.

## Integration contract for coding agents

The integration manifest is the source of truth. Credentials identify the application; an agent must implement the REST calls in the target source project. It must not embed APP_SECRET in client-side code, and it must deny access on any failure reason code.
