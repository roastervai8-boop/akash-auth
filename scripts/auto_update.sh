#!/usr/bin/env bash
# AKASH AUTH — legacy two-phase auto-update engine (kept for compatibility).
#
#   bash scripts/auto_update.sh prepare   # bump + build + deploy panel
#   bash scripts/auto_update.sh verify    # verify API + site after the API is live
#
# Prefer `bash scripts/ultra_update.sh` (single command, also runs the probes).
# This script reads newserver.env + scripts/deploy.env through scripts/lib.sh,
# so the API host, share code and Netlify token are never hardcoded here.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=scripts/lib.sh
. "$ROOT/scripts/lib.sh"

LOG="$ROOT/logs/auto_update.log"
STATE="$ROOT/logs/auto_update.state.json"
mkdir -p "$ROOT/logs"

log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOG"; }
die() { log "FAIL: $*"; exit 1; }

cd "$ROOT"
MODE="${1:-prepare}"
API_URL="${API_URL%/}"
[ -n "$API_URL" ] || die "API_URL is empty — set it in newserver.env"
SHARE_CODE="${API_SHARE_CODE:-}"
SITE_ID="${SITE_ID:-9576694d-1482-40d1-9778-4450a4ca1fa7}"
SITE_URL="${SITE_URL:-https://akash-auth.netlify.app}"
# Optional deploy package directory (only used to back up its SQLite file).
DEPLOY_API="${DEPLOY_API_DIR:-}"

verify_api() {
  local expected="$1"
  local health
  health="$(curl -fsS "$API_URL/api/health${SHARE_CODE:+?sharecode=$SHARE_CODE}" 2>/dev/null || true)"
  printf '%s' "$health" | grep -q "\"$expected\"" || die "API version mismatch: $health"
  log "API health: $health"
  node "$ROOT/scripts/verify_api.js" "$API_URL" "$expected" "$SHARE_CODE" || die "API login/data verification failed"
}

if [ "$MODE" = "verify" ]; then
  VERSION="$(akash_read_version)"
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
log "=== prepare start ==="

PREV_VERSION="$(akash_read_version)"
if [ -n "$DEPLOY_API" ] && [ -f "$DEPLOY_API/akash.db" ]; then
  BACKUP_DB="$ROOT/logs/akash.db.pre-update-$PREV_VERSION"
  cp "$DEPLOY_API/akash.db" "$BACKUP_DB"
  log "database backup: $BACKUP_DB"
fi

VERSION="$(akash_bump_version)"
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

akash_require_netlify_token || die "no Netlify token (see scripts/deploy.env.example)"
log "deploying frontend to Netlify"
cd "$OUT"
netlify deploy --dir . --no-build --site "$SITE_ID" --alias fresh \
  --json --message "AKASH AUTH v$VERSION" > deploy.json
DEPLOY_ID="$(node -e 'const j=require("./deploy.json");process.stdout.write(j.deploy_id||j.id||"")')"
[ -n "$DEPLOY_ID" ] || die "no deploy id returned"
netlify api restoreSiteDeploy --data "{\"site_id\":\"$SITE_ID\",\"deploy_id\":\"$DEPLOY_ID\"}" >/dev/null
netlify api lockDeploy --data "{\"deploy_id\":\"$DEPLOY_ID\"}" >/dev/null
log "promoted + locked deploy $DEPLOY_ID"

node -e 'const fs=require("fs");fs.writeFileSync(process.argv[1],JSON.stringify({status:"awaiting_api",version:process.argv[2],previous:process.argv[3],api:process.argv[4],site:process.argv[5],deployId:process.argv[6]},null,2))' \
  "$STATE" "$VERSION" "$PREV_VERSION" "$API_URL" "$SITE_URL" "$DEPLOY_ID"

log "=== prepare done. Deploy the API (bash scripts/deploy_backend.sh), then run: bash scripts/auto_update.sh verify ==="
