# AKASH AUTH — ultra auto-update

One instruction for any AI agent (WorkBuddy, Antigravity, or another assistant):

> Run the AKASH AUTH ultra auto-update. Follow `scripts/AUTO_UPDATE.md` exactly.

## One-time setup (no login ever again)

Two files, both gitignored, hold every credential the pipeline needs:

| File | What goes in it |
| --- | --- |
| `newserver.env` | `API_URL`, optional `API_SHARE_CODE`, `SITE_ID`, `SITE_URL`, `ADMIN_EMAIL` / `ADMIN_PASSWORD`, and the backend deploy choice (`BACKEND_PROVIDER=...`) |
| `scripts/deploy.env` | `NETLIFY_AUTH_TOKEN` (and any provider token, e.g. `RAILWAY_TOKEN`) |

```bash
cp newserver.env.example newserver.env            # already pre-filled for the live panel
cp scripts/deploy.env.example scripts/deploy.env  # paste NETLIFY_AUTH_TOKEN here
```

`scripts/lib.sh` loads both (environment variables win). Once
`scripts/deploy.env` holds the Netlify token, **no command asks for a Gmail /
Netlify / GitHub login again** — the scripts read the token themselves.

## One command

```bash
bash scripts/ultra_update.sh            # bump patch version, deploy, verify
bash scripts/ultra_update.sh --no-bump  # redeploy the current version as-is
```

That single command, in order:

1. bumps the patch version in `backend/app/version.py` and
   `frontend/src/lib/site-version.ts`;
2. if `BACKEND_DEPLOY_CMD` (or `BACKEND_PROVIDER`) is set, redeploys the API
   **first** (`bash scripts/deploy_backend.sh`) and waits for `/api/health`;
3. rebuilds the Next.js panel with `NEXT_PUBLIC_API_URL` = `API_URL` and
   deploys it to Netlify (alias `fresh`, promoted and locked);
4. verifies the live panel bundle actually references the API host, then
   verifies the API (health version, admin login, data lists);
5. runs the two end-to-end probes:
   - `scripts/verify_live.js` — a version bump kills the running EXE
     (`valid=false`, `OUTDATED_VERSION`);
   - `scripts/verify_keys.js` — delete / ban / inactive key cut-off
     (deleted key cannot log in again; banned key heartbeat dies instantly);
6. writes `logs/auto_update.state.json` (`status: complete`, version, API,
   deploy id). Everything is appended to `logs/auto_update.log`.

## Backend auto-update

The API is a plain Docker/FastAPI app (`backend/`). Pick one host and put its
provider in `newserver.env`; `bash scripts/deploy_backend.sh` (called
automatically by `ultra_update.sh`) then redeploys it on every run:

| `BACKEND_PROVIDER` | Needs | What the script runs |
| --- | --- | --- |
| `railway` | `RAILWAY_TOKEN` (or `railway login` once), `BACKEND_SERVICE` | `railway up --service <svc> --detach` from `backend/` |
| `render` | `BACKEND_DEPLOY_HOOK_URL` | `POST` the Render deploy hook |
| `fly` | `FLY_API_TOKEN` + flyctl | `fly deploy --config deploy/fly.toml` |
| `koyeb` | koyeb CLI token | `koyeb services redeploy akash-auth-api` |
| `cmd` | `BACKEND_DEPLOY_CMD` | your own command, verbatim |

Host manifests: `backend/deploy/render.yaml`, `backend/deploy/fly.toml`,
`backend/deploy/koyeb.yaml`, `backend/railway.json` + `backend/Dockerfile`.

Required env on the host: `ENVIRONMENT=production`, `JWT_SECRET` (>=32 chars),
`APP_SECRET_MASTER_KEY` (>=32 chars), `SECURE_COOKIE=true`, `ADMIN_EMAIL`,
`ADMIN_PASSWORD`, `ALLOWED_ORIGINS` (comma-separated list or JSON array, e.g.
`https://akash-auth.netlify.app`). `start.sh` runs `init_db.py` (creates
missing tables, stamps fresh databases, upgrades old ones), bootstraps the
admin and starts uvicorn.

The WorkBuddy-hosted API (`wbapp_8kVqT7YEqGcvPsXx7iHuzR`, "AKASH AUTH API") has
no CLI deploy — it is redeployed from the WorkBuddy app, and the deploy
package (`%LOCALAPPDATA%\Temp\akash-deploy\backend`) no longer exists on this
machine. Use one of the providers above for true one-command backend updates.

## Panel-only deploy

```bash
bash scripts/auto_deploy.sh            # bump + build + deploy + verify
bash scripts/auto_deploy.sh --no-bump
```

## Legacy two-phase flow

```bash
bash scripts/auto_update.sh prepare    # bump + build + deploy panel
bash scripts/deploy_backend.sh         # redeploy the API
bash scripts/auto_update.sh verify     # verify API + site
```

## Guarantees

- Version bumps in lockstep: `backend/app/version.py` and `frontend/src/lib/site-version.ts`.
- Database preserved: the API host keeps its SQLite file on a volume; `prepare`
  backs up `akash.db` to `logs/akash.db.pre-update-<version>` when a deploy
  package dir is configured.
- Reseller permissions preserved: the grant table lives in the same database.
- Netlify deploy is locked after promotion so it is not pruned.
- Every step is logged to `logs/auto_update.log`.

## Rollback

Restore the backup and redeploy the API:

```bash
cp logs/akash.db.pre-update-<version> <apiDir>/akash.db
bash scripts/deploy_backend.sh
```
