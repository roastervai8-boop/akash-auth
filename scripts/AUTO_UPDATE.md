# AKASH AUTH — ultra auto-update

One instruction for any AI agent (WorkBuddy, Antigravity, or another assistant):

> Run the AKASH AUTH ultra auto-update. Follow `scripts/AUTO_UPDATE.md` exactly.

## The three steps

**1. Prepare.** From the project root:

```bash
bash scripts/auto_update.sh prepare
```

This syncs backend source into the deploy package (database and `.env` are
never touched), bumps the version in backend and frontend, rebuilds the
frontend pinned to the live API, deploys it to Netlify production, promotes
and locks it, and writes `logs/auto_update.state.json`.

**2. Redeploy the API.** Read `logs/auto_update.state.json`, then redeploy the
API from the `apiDir` path it contains. In WorkBuddy, call the sites deploy
tool with:

- `action`: `deploy`
- `directory`: the `apiDir` value
- `language`: `python`
- `installCmd`: `pip install -r requirements-deploy.txt`
- `startCmd`: `bash start-deploy.sh`
- `userAskedToPublish`: `true`
- `appName`: `AKASH AUTH API`
- `domainPrefix`: `akash-auth-api`

In another environment, run the equivalent deploy for that directory. The
startup script creates missing tables, backfills reseller grants, and keeps
the existing database intact.

**3. Verify.**

```bash
bash scripts/auto_update.sh verify
```

This confirms the API version, login and recovered data, then confirms the
site serves the new version and points at the live API. It writes
`status: complete` into the state file.

## Guarantees

- Version bumps in lockstep: `backend/app/version.py` and `frontend/src/lib/site-version.ts`.
- Database preserved: `akash.db` is copied to `logs/akash.db.pre-update-<version>` before anything runs, and never overwritten by the sync.
- Reseller permissions preserved: the grant table lives in the same database.
- Netlify deploy is locked after promotion so it is not pruned.
- Every step is logged to `logs/auto_update.log`.

## Rollback

If a step fails, restore the backup and redeploy the API:

```bash
cp logs/akash.db.pre-update-<version> <apiDir>/akash.db
```
