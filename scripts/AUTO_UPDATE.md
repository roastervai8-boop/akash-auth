# AKASH AUTH — ultra auto-update

One instruction for any AI agent (WorkBuddy, Antigravity, or another assistant):

> Run the AKASH AUTH ultra auto-update. Follow `scripts/AUTO_UPDATE.md` exactly.

## One command (the new backend server)

Fill `newserver.env` once (see `newserver.env.example`): `API_URL` of the new
backend, `ADMIN_EMAIL` / `ADMIN_PASSWORD`, optional `NETLIFY_AUTH_TOKEN`.

```bash
bash scripts/ultra_update.sh
```

That single command, in order:

1. bumps the patch version in `backend/app/version.py` and
   `frontend/src/lib/site-version.ts` (use `--no-bump` to redeploy as-is);
2. rebuilds the Next.js panel with `NEXT_PUBLIC_API_URL` = the new backend and
   deploys it to Netlify (alias `fresh`, promoted and locked);
3. verifies the live panel bundle actually references the new API host, then
   verifies the API (health version, admin login, data lists);
4. runs the two end-to-end probes:
   - `scripts/verify_live.js` — a version bump kills the running EXE
     (`valid=false`, `OUTDATED_VERSION`);
   - `scripts/verify_keys.js` — delete / ban / inactive key cut-off
     (deleted key cannot log in again; banned key heartbeat dies instantly);
5. writes `logs/auto_update.state.json` (`status: complete`, version, API,
   deploy id). Everything is appended to `logs/auto_update.log`.

## Backend hosts

The backend is a plain Docker/FastAPI app — any of these works with the same
`backend/` directory:

- **Render** — `backend/deploy/render.yaml` (disk `/data`, SQLite file there).
- **Fly.io** — `backend/deploy/fly.toml` (volume `akash_data` at `/data`).
- **Koyeb** — `backend/deploy/koyeb.yaml`.
- **Railway** — `backend/railway.json` + `backend/Dockerfile` (attach a volume
  at `/data` and set `DATABASE_URL=sqlite+aiosqlite:////data/akash.db`).
- **Any VPS** — `docker build -t akash-auth . && docker run -p 8000:8000 -v
  akash-data:/data -e DATABASE_URL=sqlite+aiosqlite:////data/akash.db ...`.

Required env on the host: `ENVIRONMENT=production`, `JWT_SECRET` (>=32 chars),
`APP_SECRET_MASTER_KEY` (>=32 chars), `SECURE_COOKIE=true`, `ADMIN_EMAIL`,
`ADMIN_PASSWORD`, `ALLOWED_ORIGINS` (JSON array, e.g.
`["https://akash-auth.netlify.app"]`). `start.sh` runs `init_db.py` (creates
missing tables, stamps fresh databases, upgrades old ones), bootstraps the
admin and starts uvicorn.

## Legacy step-by-step flow (old WorkBuddy host)

**1. Prepare.**

```bash
bash scripts/auto_update.sh prepare
```

Syncs backend source into the deploy package (database and `.env` are never
touched), bumps the version, rebuilds the panel pinned to the live API,
deploys to Netlify, promotes and locks it, writes
`logs/auto_update.state.json`.

**2. Redeploy the API.** Read `logs/auto_update.state.json` and redeploy from
the `apiDir` path it contains (in WorkBuddy: sites deploy tool, `action` =
`deploy`, `directory` = `apiDir`, `language` = `python`, `installCmd` =
`pip install -r requirements-deploy.txt`, `startCmd` = `bash start-deploy.sh`,
`appName` = `AKASH AUTH API`, `domainPrefix` = `akash-auth-api`).

**3. Verify.**

```bash
bash scripts/auto_update.sh verify
```

## Guarantees

- Version bumps in lockstep: `backend/app/version.py` and `frontend/src/lib/site-version.ts`.
- Database preserved: `akash.db` is copied to `logs/akash.db.pre-update-<version>` before anything runs.
- Reseller permissions preserved: the grant table lives in the same database.
- Netlify deploy is locked after promotion so it is not pruned.
- Every step is logged to `logs/auto_update.log`.

## Rollback

Restore the backup and redeploy the API:

```bash
cp logs/akash.db.pre-update-<version> <apiDir>/akash.db
```
