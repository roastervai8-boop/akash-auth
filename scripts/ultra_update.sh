#!/usr/bin/env bash
# AKASH AUTH — one-command ultra auto-update.
#
#   bash scripts/ultra_update.sh          # bump versions, build+deploy panel, verify API
#   bash scripts/ultra_update.sh --no-bump  # deploy the current version as-is
#
# What it does, in order:
#   1. bumps the patch version in backend/app/version.py + frontend/src/lib/site-version.ts
#   2. builds the Next.js panel pinned to the NEW backend (newserver.env API_URL,
#      no share code unless API_SHARE_CODE is set) and deploys it to Netlify
#   3. verifies the live API (health version, admin login, data present)
#   4. runs the two end-to-end probes:
#        scripts/verify_live.js  -> version bump kills the running EXE (OUTDATED_VERSION)
#        scripts/verify_keys.js  -> delete / ban / inactive key lifecycle
#   5. writes logs/auto_update.state.json
#
# Credentials come from newserver.env (or the process env). Nothing secret is
# printed. Requires: node, python, netlify CLI logged in (NETLIFY_AUTH_TOKEN).
set -Eeuo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$ROOT/logs/auto_update.log"
STATE="$ROOT/logs/auto_update.state.json"
BUILD_DIR=".next-auto"
OUT_DIR="$ROOT/deploy-static"
ENV_FILE="$ROOT/newserver.env"

mkdir -p "$ROOT/logs"
log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOG"; }
die() { log "FAIL: $*"; exit 1; }

cd "$ROOT"

# --- load newserver.env without overriding values already in the env --------
if [ -f "$ENV_FILE" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    case "$line" in
      ''|\#*) continue ;;
    esac
    key="${line%%=*}"
    value="${line#*=}"
    # strip surrounding quotes
    value="${value#\"}" ; value="${value%\"}"
    value="${value#\'}" ; value="${value%\'}"
    key="$(printf '%s' "$key" | tr -d ' ')"
    [ -z "${!key+x}" ] && export "$key=$value" || true
  done < "$ENV_FILE"
fi

API_URL="${API_URL:-}"
[ -n "$API_URL" ] || die "API_URL is empty — set it in newserver.env"
API_URL="${API_URL%/}"
SITE_ID="${SITE_ID:-9576694d-1482-40d1-9778-4450a4ca1fa7}"
SITE_URL="${SITE_URL:-https://akash-auth.netlify.app}"
SHARE_CODE="${API_SHARE_CODE:-}"

NO_BUMP=0
[ "${1:-}" = "--no-bump" ] && NO_BUMP=1

read_version() {
  python - <<'PY'
import re
from pathlib import Path
print(re.search(r'(\d+\.\d+\.\d+)', Path('backend/app/version.py').read_text()).group(1))
PY
}

PREV_VERSION="$(read_version)"
if [ "$NO_BUMP" = "1" ]; then
  VERSION="$PREV_VERSION"
else
  VERSION="$(python - <<'PY'
import re
from pathlib import Path
front = Path('frontend/src/lib/site-version.ts')
back = Path('backend/app/version.py')
m = re.search(r'(\d+)\.(\d+)\.(\d+)', front.read_text())
major, minor, patch = (int(x) for x in m.groups())
v = f"{major}.{minor}.{patch + 1}"
front.write_text(re.sub(r'\d+\.\d+\.\d+', v, front.read_text(), count=1))
back.write_text(re.sub(r'\d+\.\d+\.\d+', v, back.read_text(), count=1))
print(v)
PY
)"
fi
log "=== ultra update: v$PREV_VERSION -> v$VERSION (API $API_URL) ==="

# --- 1. build the panel pinned to the new backend ---------------------------
log "building panel (NEXT_PUBLIC_API_URL=$API_URL, share_code=${SHARE_CODE:-none})"
cd "$ROOT/frontend"
NEXT_DIST_DIR="$BUILD_DIR" NEXT_NO_BUILD_WORKER=1 \
NEXT_PUBLIC_API_URL="$API_URL" NEXT_PUBLIC_API_SHARE_CODE="$SHARE_CODE" \
env -u NODE_OPTIONS node node_modules/next/dist/bin/next build >>"$LOG" 2>&1 \
  || die "next build failed (see $LOG)"
git -C "$ROOT" restore -- frontend/tsconfig.json frontend/next-env.d.ts 2>/dev/null || true

rm -rf "$OUT_DIR" && mkdir -p "$OUT_DIR/_next"
cp "$BUILD_DIR/server/app/index.html" "$OUT_DIR/index.html"
[ -f "$BUILD_DIR/server/app/reseller.html" ] && cp "$BUILD_DIR/server/app/reseller.html" "$OUT_DIR/reseller.html" || true
cp "$BUILD_DIR/server/pages/404.html" "$OUT_DIR/404.html"
cp -r "$BUILD_DIR/static" "$OUT_DIR/_next/static"
cp -r public/. "$OUT_DIR/"

# --- 2. deploy the panel ----------------------------------------------------
log "deploying panel to Netlify site $SITE_ID"
cd "$OUT_DIR"
netlify deploy --dir . --no-build --site "$SITE_ID" --alias fresh \
  --json --message "AKASH AUTH v$VERSION" > deploy.json 2>>"$LOG" \
  || die "netlify deploy failed (see $LOG)"
DEPLOY_ID="$(node -e 'const j=require("./deploy.json");process.stdout.write(j.deploy_id||j.id||"")')"
[ -n "$DEPLOY_ID" ] || die "no deploy id returned"
netlify api restoreSiteDeploy --data "{\"site_id\":\"$SITE_ID\",\"deploy_id\":\"$DEPLOY_ID\"}" >/dev/null 2>>"$LOG"
netlify api lockDeploy --data "{\"deploy_id\":\"$DEPLOY_ID\"}" >/dev/null 2>>"$LOG"
log "panel deploy promoted + locked: $DEPLOY_ID"

# --- 3. verify the panel bundle points at the new API ----------------------
node - "$SITE_URL" "$API_URL" "$VERSION" <<'NODE' || die "panel verification failed — live bundle does not match API_URL/version"
const [site, api, version] = process.argv.slice(2);
(async () => {
  const html = await (await fetch(site + "/")).text();
  if (!html.includes(version)) throw new Error(`version ${version} not found in live HTML`);
  const scripts = [...html.matchAll(/src="(\/_next\/static\/[^"]+\.js)"/g)].map((m) => m[1]);
  const host = new URL(api).host;
  let ok = false;
  for (const s of scripts) {
    const code = await (await fetch(site + s)).text();
    if (code.includes(host)) ok = true;
  }
  if (!ok) throw new Error(`live bundle does not reference ${host}`);
  console.log("panel: ok (v" + version + ", API host " + host + ")");
})().catch((e) => { console.error(e.message); process.exit(1); });
NODE
log "panel: ok (v$VERSION, API $API_URL)"

# --- 4. verify API + run the two live probes --------------------------------
cd "$ROOT"
log "verifying API health + admin login"
node "$ROOT/scripts/verify_api.js" "$API_URL" "$VERSION" "$SHARE_CODE" >>"$LOG" 2>&1 \
  || die "API verification failed (see $LOG)"
log "API: ok"

log "running killer probe: version bump must kill the running EXE"
node "$ROOT/scripts/verify_live.js" "$API_URL" "$VERSION" "$SHARE_CODE" 2>&1 | tee -a "$LOG"
log "running key-lifecycle probe: delete / ban / inactive"
node "$ROOT/scripts/verify_keys.js" "$API_URL" "$SHARE_CODE" 2>&1 | tee -a "$LOG"

# --- 5. state ---------------------------------------------------------------
node -e 'const fs=require("fs");fs.writeFileSync(process.argv[1],JSON.stringify({status:"complete",version:process.argv[2],previous:process.argv[3],api:process.argv[4],site:process.argv[5],deployId:process.argv[6]},null,2))' \
  "$STATE" "$VERSION" "$PREV_VERSION" "$API_URL" "$SITE_URL" "$DEPLOY_ID"

log "=== ultra update complete: v$VERSION live on $SITE_URL -> $API_URL ==="
