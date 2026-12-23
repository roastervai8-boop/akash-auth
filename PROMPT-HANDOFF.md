# HANDOFF PROMPT — AKASH AUTH (three-service licensing stack)

Copy everything below the line into the other agent's first message.

---

You are taking over an existing, working project. Do not rebuild it from scratch.
Read this whole message before touching a file. Do not ask the owner to repeat
what is written here. Do not ask permission questions — decide, implement, ship,
then report.

## 1. What this project is

`AKASH AUTH` is a self-hosted license/authentication system for desktop
applications (Windows EXE, C++ / C# / Python clients). It has three parts that
all auto-update together:

| Part | Host | Purpose |
|---|---|---|
| Admin panel (Next.js static export) | Netlify | Web dashboard: applications, license keys, devices, sessions, activity, deploy status |
| Source of truth | GitHub | Repo is the single build input for the other two |
| API + database | Render | FastAPI backend + Postgres |

- Local project path: `C:\Users\AKASH\Desktop\keyauth by akash`
- GitHub repo: `roastervai8-boop/akash-auth`, branch `main`
- Netlify site: `https://akash-auth.netlify.app`
- Render API: `https://akash-auth-api.onrender.com`
- Admin login: username `akash`, password `@akash123@@`
- Current live API version: `2.17.8`

Credentials/tokens live in `scripts/deploy.env` locally. **Ask the owner for the
Netlify token, the GitHub PAT and the Render API key — never hardcode them into
a committed file, and never invent them.**

## 2. Hard rules from the owner

1. Free tier only. No paid plans, no new services. Keep the existing three
   (Netlify + GitHub + Render). Do not migrate.
2. Everything must auto-update. The owner must never log into Google / GitHub /
   Netlify / Render to ship a change.
3. Builds may be slow. Slowness is fine, skipping a verification step is not.
4. Deploy Status must show all three services on the same version plus each
   service's deploy/push timestamp.
5. Old apps, old keys and old users must be fully purged so they can no longer
   authenticate.
6. The panel is the only control surface. Any banned / paused / deleted key must
   be refused at login and must kill already-running EXEs.
7. Answer briefly. The owner prefers short Banglish replies over long English
   prose, and explicitly does not want repeated clarifying questions.

## 3. Repo layout that matters

```
backend/
  app/
    models.py            # SQLAlchemy models, KeyStatus / SessionStatus enums
    schemas.py           # Pydantic in/out models
    service.py           # validate_license(), validate_session(), check_app_version()
    routers/
      auth.py            # admin login: challenge -> login, TOTP, brute force
      admin.py           # every admin CRUD route
      sdk.py             # every endpoint the desktop EXE calls
      reseller.py
    page_builder.py      # generates the C++ / C# / Python integration snippets
    version.py           # API_VERSION build marker
  alembic/versions/      # 0001 ... 0008
  bootstrap_admin.py     # runs on every boot, self-heals the baked admin
  tests/                 # 101 tests, all must stay green
frontend/
  src/lib/api.ts         # typed API client
  src/lib/deploy-status.ts + deploy-status.json
  src/components/KeysPanel.tsx, KeysTable.tsx, ApplicationsPanel.tsx,
                 SessionsPanel.tsx, DeployStatusPanel.tsx, Dashboard*.tsx
sdk-examples/
  csharp/AkashAuthClient.cs
  python/akash_auth_client.py
  cpp/akash_auth_client.h
scripts/
  auto-update.ps1        # one command: build -> Netlify -> push -> health poll -> verify
  build-panel.ps1        # version bump + static export + deploy-status.json
  watch-update.ps1       # file watcher -> auto-update.ps1
  deploy.env             # tokens (do not commit)
render.yaml              # Render blueprint: Postgres + API, autoDeploy: true
```

## 4. SDK contract the desktop client depends on

Endpoints under `/api/sdk/`:

- `GET  /health` — returns `{"version": "<API_VERSION>"}`
- `POST /sdk/apps/verify` — validates APP_ID (+ optional APP_SECRET), returns
  version policy and the app's signing public key
- `POST /sdk/licenses/verify` — key check, optional device bind
- `POST /sdk/auth/login` — issues a session token; requires a fresh
  `client_nonce` (>= 6 chars, single-use, enforced server-side)
- `POST /sdk/auth/validate` — one-shot session check
- `POST /sdk/auth/heartbeat` — the kill-switch channel; the client runs this on
  a timer for the life of the app and must terminate on `valid=false`
- `POST /sdk/auth/refresh`

Every response may carry an Ed25519 `signature`; the client verifies it against
`signing_public_key` and must treat a bad signature as fatal.

### Rejection reasons the client must handle

| reason | meaning | where it shows |
|---|---|---|
| `OUTDATED_VERSION` | this build was retired by a version bump | **CMD / console: `new version updated`** |
| `VERSION_REQUIRED` | client sent no `app_version` while enforcement is on | same |
| `APP_NOT_FOUND` | the application row was deleted | **CMD / console: `application deleted`** |
| `APP_DISABLED` | admin disabled the whole app | panel / in-app window only |
| `KEY_PAUSED` | key paused (resumable) | in-app window: `paused` |
| `KEY_INACTIVE` | key deactivated permanently | in-app window: `inactive` |
| `KEY_BANNED` | key blacklisted | in-app window: `blacklisted / banned` |
| `KEY_EXPIRED` | expiry passed | in-app window |
| `KEY_DELETED` / `KEY_NOW_INVALID` | key row deleted | in-app window: `key deleted` |
| `SESSION_REVOKED` | session killed by admin action | in-app window |
| `DEVICE_BANNED` | device blacklisted | in-app window |

**Owner's requirement, exact:** the CMD/console must print **only two things** —
`new version updated` (version change) and `application deleted`. Every other
reason is shown inside the app window / panel, never in the CMD.

## 5. Work already completed — do not redo, do not regress

### 5.1 Admin login / bootstrap
- `render.yaml` previously had `ADMIN_EMAIL` / `ADMIN_PASSWORD` as `sync: false`,
  so no admin row ever existed and every login returned
  `401 {"detail":"Invalid email or password"}`. Login also requires a signed
  single-use challenge from `GET /api/auth/challenge` (TTL 120s, HMAC over the
  master secret), so a bare POST always looks like a wrong password.
- Fixed by baking the credentials into `render.yaml` as properly quoted YAML
  (a value starting with `@` must be quoted) and rewriting
  `backend/bootstrap_admin.py`: on every boot it ensures the admin exists and
  repairs a broken hash / inactive flag / stray 2FA. Flags:
  `ADMIN_REPAIR_BAKED` and `ADMIN_RESET_PASSWORD`, both default `true`.
- Verified live: challenge + login returns a token for `akash / @akash123@@`.
- Note for the owner: while `ADMIN_REPAIR_BAKED=true`, a password changed in the
  panel is overwritten on the next deploy. Set it to `false` once the owner is
  happy with the password.

### 5.2 Key lifecycle (all four states work end-to-end)
`backend/app/models.py` — `KeyStatus` is now `active | paused | inactive | banned`.
- `paused` is resumable: not deleted, not banned.
- `inactive` is a permanent retirement.
- `banned` is a blacklist.

`backend/alembic/versions/0008_key_paused_status.py` migrates the enum —
SQLite needs a batch table rebuild, Postgres needs
`ALTER TYPE key_status ADD VALUE IF NOT EXISTS 'paused'`.

`backend/app/service.py`
- `validate_license` returns, in this order: `APP_NOT_FOUND`, `APP_DISABLED`,
  `APP_SECRET_INVALID`, version error, `INVALID_KEY`, `KEY_APP_MISMATCH`,
  `KEY_BANNED`, `KEY_INACTIVE`, `KEY_PAUSED`, `KEY_EXPIRED`, then device checks.
- `validate_session` order is deliberate: device mismatch → version check →
  session revoked → session expired → key state. **Version must be answered
  before revocation**, because a version bump revokes the session itself and
  the client has to hear `OUTDATED_VERSION`, not `SESSION_REVOKED`.

`backend/app/routers/admin.py`
- `update_application` treats these as kill-switch events and revokes every
  live session for the app in the same transaction:
  version changed **while** `enforce_version && !old_version_allowed`,
  `is_active → false`, `old_version_allowed → false`, `enforce_version → true`.
  With grace enabled (`old_version_allowed=true`) a version bump leaves running
  EXEs alive — that is intentional and covered by a test.
- `update_key_status` revokes all active sessions whenever the new status is
  anything other than `active`.
- `delete_key` revokes sessions, deletes devices and sessions, then deletes the
  key. A deleted key can never log in again.
- `delete_application` explicitly deletes sessions, devices, keys, variables and
  reseller links before the application row (SQLite only cascades with
  `PRAGMA foreign_keys = ON`).
- `POST /admin/maintenance/reset-data?confirm=RESET` wipes every app, key,
  device, session, reseller and audit row while keeping the calling admin.

### 5.3 Client kill-switch messaging
- `sdk-examples/csharp/AkashAuthClient.cs` — added a `KillSwitch` static class:
  `VERSION_BANNER = "new version updated"`, `Describe(reason)`, `IsFatal(reason)`,
  `Print(reason)`. The main-page scanner now prints, calls `onFailure`, and only
  calls `Environment.Exit(1)` for fatal reasons so a network blip does not kill
  the app.
- `backend/app/page_builder.py` — the generated C++ gate has `describe()` and
  `fatal()` helpers wired into the scanner callback; the generated Python gate
  has `_KILL_TEXT` + `_kill_switch()` that prints then `sys.exit(1)`.
- `backend/app/routers/sdk.py` — `REASON_DESCRIPTIONS` gained `KEY_PAUSED`,
  `KEY_DELETED`, `APP_NOT_FOUND`.

### 5.4 Panel
- `frontend/src/lib/api.ts` — `KeyRecord["status"]` is now
  `"active" | "paused" | "inactive" | "banned"`; `updateKey` / `updateKeyStatus`
  accept `paused`.
- `frontend/src/components/KeysTable.tsx` — `STATUS_STYLES.paused`, plus a
  Pause/Play toggle button (paused → resume to active).
- `frontend/src/components/KeysPanel.tsx` — `Paused` status filter chip.
- Deploy Status: `frontend/src/lib/deploy-status.ts` (`DEPLOY_STATUS`,
  `SERVICES`, `versionsInSync`, `formatDeployTime`, `relativeDeployTime`),
  `frontend/src/components/DeployStatusPanel.tsx`, a sidebar `deploy` tab
  (Rocket icon) in `DashboardSidebar.tsx`, rendered from `Dashboard.tsx`.
  Data is baked at build time into `frontend/src/lib/deploy-status.json` by
  `scripts/build-panel.ps1` (`Get-DeployStatus`) — no tokens in the browser.

### 5.5 Pipeline
- `scripts/auto-update.ps1`: build → Netlify deploy → capture deploy id →
  REST promote → git commit + push → poll `/api/health` (40 × 15s) → verify.
  Netlify CLI is used because the site cannot be repo-linked through the API.
  `netlify deploy --json` output must be written to a file and regex-extracted.
- `scripts/watch-update.ps1` + Windows Scheduled Task `AkashAuthAutoUpdate`
  (AtLogOn) trigger the pipeline on file changes.
- Known harmless issue: the run exits with code 1 because Git Bash prints
  `/etc/msystem: line 26` to stderr. Fix or ignore, but do not "fix" it by
  suppressing real errors.

### 5.6 Test state
`backend/tests` — **101 passed**. Command:

```powershell
cd "C:\Users\AKASH\Desktop\keyauth by akash"
& "backend\.venv\Scripts\python.exe" -m pytest backend\tests -q
```

Keep this green. Several tests pin the exact kill-switch semantics
(`test_version_bump_kills_running_exes_by_default`,
`test_version_bump_grace_keeps_running_exes_alive`,
`test_hard_kill_switch_terminates_running_exes`, `test_key_chips`,
`test_migrations_and_config`). If you change ordering or revocation rules,
update the tests deliberately and explain why.

## 6. Remaining work — do these in order

1. **Ship what is in the working tree.** Commit and push `backend/app/models.py`,
   `backend/app/service.py`, `backend/app/schemas.py`,
   `backend/app/routers/admin.py`, `backend/app/routers/sdk.py`,
   `backend/app/page_builder.py`, `backend/alembic/versions/0008_key_paused_status.py`,
   `sdk-examples/csharp/AkashAuthClient.cs`,
   `frontend/src/lib/api.ts`, `frontend/src/components/KeysTable.tsx`,
   `frontend/src/components/KeysPanel.tsx` to `main`. Bump `API_VERSION` in
   `backend/app/version.py` and the matching frontend version so the rollout is
   observable, then run `scripts/auto-update.ps1`.
2. **Confirm migration 0008 ran on Postgres.** `start.sh` runs
   `alembic upgrade head` on boot. Verify with the admin key list that a
   `paused` key round-trips through the API, and that the enum accepts it.
3. **Enforce the two-line CMD rule.** Right now `KillSwitch.Print` and
   `_kill_switch` write every reason to the console. Change both so the console
   prints **only** `new version updated` and `application deleted`; route every
   other reason to the in-app window/message box path only.
4. **Fix the Deploy Status drift.** `Get-DeployStatus` currently runs before the
   push and before the Render deploy, so GitHub and Render always display the
   previous version. Add a live `GET /api/status` (or equivalent) that returns
   the real per-service version + timestamp, and have the panel read it in
   addition to the baked file.
5. **Purge legacy data.** Call
   `POST /admin/maintenance/reset-data?confirm=RESET` once with a valid admin
   token. Then confirm: no application is listed, no key authenticates, no
   session survives.
6. **End-to-end verification checklist** — see §7.
7. **Build a test client.** The owner wants to prove the flow by dropping the
   generated login page into a throwaway EXE and testing a real login. Use
   `page_builder.py`'s snippets as the source; the gate must run before any
   window opens.

## 7. Verification — prove each one, do not assume

```powershell
# health + version
Invoke-RestMethod https://akash-auth-api.onrender.com/api/health

# admin login (challenge is mandatory)
$c = Invoke-RestMethod https://akash-auth-api.onrender.com/api/auth/challenge
$b = @{ email="akash"; password="@akash123@@";
        challenge=$c.challenge; challenge_expires_at=$c.expires_at;
        challenge_sig=$c.challenge_sig } | ConvertTo-Json
Invoke-RestMethod https://akash-auth-api.onrender.com/api/auth/login `
  -Method Post -ContentType "application/json" -Body $b
```

Then, with the returned admin token, prove each behaviour:

| Behaviour | How to prove it |
|---|---|
| Pause blocks login | PATCH the key to `paused` → SDK login returns `403 KEY_PAUSED` |
| Pause kills a live session | Log in while `active`, then pause → next heartbeat returns `KEY_PAUSED` and the client exits |
| Resume works | PATCH back to `active` → SDK login succeeds again |
| Deactivate blocks login | PATCH to `inactive` → `403 KEY_INACTIVE` |
| Ban blocks login | PATCH to `banned` → `403 KEY_BANNED` |
| Delete blocks login | DELETE the key → `403 INVALID_KEY` (key row gone) |
| HWID reset works | Bind a device, call `POST /admin/keys/{id}/reset-hwid`, log in from a new device → succeeds, old session dead |
| Version bump kills EXE | Bump app version with `enforce_version=true`, `old_version_allowed=false` → running client's next heartbeat is `OUTDATED_VERSION`, console prints `new version updated` |
| Grace mode survives | Set `old_version_allowed=true`, bump version → running client keeps heartbeating successfully |
| App delete | DELETE the application → SDK returns `APP_NOT_FOUND`, console prints `application deleted` |
| App disable | PATCH `is_active=false` → `APP_DISABLED`, no variables returned |

## 8. Gotchas that will waste your time if you skip them

- The admin login endpoint needs the signed challenge. A plain email/password
  POST returns the same generic 401 as a genuinely wrong password — do not
  conclude the credentials are broken.
- A YAML value starting with `@` (`@akash123@@`) must be quoted in `render.yaml`.
- `bootstrap_admin.py` is invoked as `python bootstrap_admin.py || true` in
  `start.sh`, so a syntax error in it fails silently and looks like "no admin".
- Render's free tier sleeps after ~15 minutes idle. The first health poll after
  a cold start can take 30–60s; the pipeline allows 40 × 15s.
- Netlify cannot be repo-linked through the API for this site. Deploy by CLI and
  promote via `POST /sites/{site_id}/deploys/{deploy_id}/restore`.
- SQLite will not cascade deletes unless `PRAGMA foreign_keys = ON`. Every
  delete path already deletes dependents explicitly — keep it that way.
- Windows paths: node is at `%LOCALAPPDATA%\akash-tools\node-v26.15.1-win-x64`,
  Git Bash at
  `%LOCALAPPDATA%\Programs\WorkBuddyAI\versions\5.12.5\resources\vendor\PortableGit\bin\bash.exe`.
  `dotnet` is **not** installed; only `csc` from the .NET Framework 4.0.30319
  directory is available if you need to compile a throwaway C# test client.
- When writing files from PowerShell for Git Bash, save without a BOM — a BOM
  produces `$'\357\273\277cd': command not found`.

## 9. How to report back

Short. Banglish or English, both fine. For each item: what changed, the file,
and the command output that proves it. No preamble, no recap of this document,
no questions unless something is genuinely ambiguous and blocking. If a decision
has two reasonable options, pick the one that keeps the kill-switch stricter and
keep going.
