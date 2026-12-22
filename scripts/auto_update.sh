#!/usr/bin/env bash
# AKASH AUTH — ultra auto-update engine.
#
# Usage:
#   bash scripts/auto_update.sh prepare   # sync + bump + build + deploy site
#   bash scripts/auto_update.sh verify    # verify API + site after redeploy
#
# The API host is a managed service with no deploy CLI. An AI agent runs:
#   prepare -> redeploy the API from the deploy dir -> verify
# See scripts/AUTO_UPDATE.md for the one-line instruction any AI can follow.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEPLOY_API="/c/Users/AKASH/AppData/Local/Temp/akash-deploy/backend"
SITE_ID="9576694d-1482-40d1-9778-4450a4ca1fa7"
API_URL="https://wbapp-8kvqt7yeqgcvpsxx7ihuzr.apps.workbuddy.host"
SHARE_CODE="4OUMDHO443"
SITE_URL="https://akash-auth.netlify.app"
LOG="$ROOT/logs/auto_update.log"
STATE="$ROOT/logs/auto_update.state.json"
mkdir -p "$ROOT/logs"

log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOG"; }
die() { log "FAIL: $*"; exit 1; }

cd "$ROOT"
MODE="${1:-prepare}"

read_version() {
  python - <<'PY'
import re
from pathlib import Path
print(re.search(r'(\d+\.\d+\.\d+)', Path('backend/app/version.py').read_text()).group(1))
PY
}

verify_api() {
  local expected="$1"
  local health login data
  health="$(curl -fsS "$API_URL/api/health?sharecode=$SHARE_CODE" 2>/dev/null || true)"
  printf '%s' "$health" | grep -q "\"$expected\"" || die "API version mismatch: $health"
  log "API health: $health"
  node "$ROOT/scripts/verify_api.js" "$API_URL" "$expected" "$SHARE_CODE" || die "API login/data verification failed"
}

if [ "$MODE" = "verify" ]; then
  VERSION="$(read_version)"
  log "=== verify v$VERSION ==="
  verify_api "$VERSION"
  node "$ROOT/scripts/verify_site.js" "$SITE_URL" "$VERSION" "$API_URL" \
    || die "site verification failed"
  node -e 'const fs=require("fs");fs.writeFileSync(process.argv[1],JSON.stringify({status:"complete",version:process.argv[2]},null,2))' \
    "$STATE" "$VERSION"
  log "=== verified live: $SITE_URL (v$VERSION) ==="
  exit 0
fi

[ "$MODE" = "prepare" ] || die "unknown mode: $MODE"
[ -d "$DEPLOY_API" ] || die "deploy package not found: $DEPLOY_API"
log "=== prepare start ==="

PREV_VERSION="$(read_version)"
BACKUP_DB="$ROOT/logs/akash.db.pre-update-$PREV_VERSION"
cp "$DEPLOY_API/akash.db" "$BACKUP_DB"
log "database backup: $BACKUP_DB"

# Sync application source into the deploy package. The database and .env are
# never overwritten, so all applications, keys, sessions and credentials stay.
log "syncing backend source -> deploy package"
cp -r "$ROOT/backend/app/." "$DEPLOY_API/app/"
for f in bootstrap_admin.py start-deploy.sh requirements-deploy.txt alembic.ini; do
  [ -f "$ROOT/backend/$f" ] && cp "$ROOT/backend/$f" "$DEPLOY_API/$f" || true
done
python - <<PY
from pathlib import Path
for name in ("start-deploy.sh", ".env"):
    p = Path(r"$DEPLOY_API") / name
    if p.exists():
        p.write_bytes(p.read_bytes().replace(b'\r\n', b'\n'))
PY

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
cp "$ROOT/backend/app/version.py" "$DEPLOY_API/app/version.py"
log "version: v$PREV_VERSION -> v$VERSION"

log "building frontend"
cd "$ROOT/frontend"
NEXT_DIST_DIR=.next-auto NEXT_NO_BUILD_WORKER=1 \
NEXT_PUBLIC_API_URL="$API_URL" NEXT_PUBLIC_API_SHARE_CODE="$SHARE_CODE" \
env -u NODE_OPTIONS node node_modules/next/dist/bin/next build >/dev/null
git -C "$ROOT" restore -- frontend/tsconfig.json frontend/next-env.d.ts 2>/dev/null || true

OUT="$ROOT/deploy-static"
rm -rf "$OUT" && mkdir -p "$OUT/_next"
cp .next-auto/server/app/index.html "$OUT/index.html"
cp .next-auto/server/app/reseller.html "$OUT/reseller.html" 2>/dev/null || true
cp .next-auto/server/pages/404.html "$OUT/404.html"
cp -r .next-auto/static "$OUT/_next/static"
cp -r public/. "$OUT/"

log "deploying frontend to Netlify"
cd "$OUT"
netlify deploy --dir . --no-build --site "$SITE_ID" --alias fresh \
  --json --message "AKASH AUTH v$VERSION" > deploy.json
DEPLOY_ID="$(node -e 'const j=require("./deploy.json");process.stdout.write(j.deploy_id||j.id||"")')"
[ -n "$DEPLOY_ID" ] || die "no deploy id returned"
netlify api restoreSiteDeploy --data "{\"site_id\":\"$SITE_ID\",\"deploy_id\":\"$DEPLOY_ID\"}" >/dev/null
netlify api lockDeploy --data "{\"deploy_id\":\"$DEPLOY_ID\"}" >/dev/null
log "promoted + locked deploy $DEPLOY_ID"

node -e 'const fs=require("fs");fs.writeFileSync(process.argv[1],JSON.stringify({status:"awaiting_api",version:process.argv[2],previous:process.argv[3],apiDir:process.argv[4],deployId:process.argv[5]},null,2))' \
  "$STATE" "$VERSION" "$PREV_VERSION" "$DEPLOY_API" "$DEPLOY_ID"

log "=== prepare done. Redeploy API from $DEPLOY_API, then run: bash scripts/auto_update.sh verify ==="
