#!/usr/bin/env bash
# One-command rebuild + live deploy of the panel.
#
#   bash scripts/auto_deploy.sh            # bump the patch version, build, deploy
#   bash scripts/auto_deploy.sh --no-bump  # deploy the current version as-is
#
# Credentials are loaded from newserver.env and scripts/deploy.env (see
# scripts/lib.sh). Once scripts/deploy.env holds NETLIFY_AUTH_TOKEN, no
# Gmail / Netlify login is ever asked for again.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=scripts/lib.sh
. "$ROOT/scripts/lib.sh"

BUILD_DIR=".next-auto"
OUT_DIR="$ROOT/deploy-static"
LOG="$ROOT/logs/auto_update.log"
mkdir -p "$ROOT/logs"
log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOG"; }

cd "$ROOT"

API_URL="${API_URL%/}"
[ -n "$API_URL" ] || { echo "API_URL is empty — set it in newserver.env (see newserver.env.example)." >&2; exit 1; }
SHARE_CODE="${API_SHARE_CODE:-}"
SITE_ID="${SITE_ID:-9576694d-1482-40d1-9778-4450a4ca1fa7}"
SITE_URL="${SITE_URL:-https://akash-auth.netlify.app}"

if [ "${1:-}" = "--no-bump" ]; then
  VERSION="$(akash_read_version)"
else
  VERSION="$(akash_bump_version)"
fi
echo "Building AKASH AUTH v$VERSION (API $API_URL)"

cd "$ROOT/frontend"
NEXT_DIST_DIR="$BUILD_DIR" NEXT_NO_BUILD_WORKER=1 \
NEXT_PUBLIC_API_URL="$API_URL" NEXT_PUBLIC_API_SHARE_CODE="$SHARE_CODE" \
env -u NODE_OPTIONS node node_modules/next/dist/bin/next build

git -C "$ROOT" restore -- frontend/tsconfig.json frontend/next-env.d.ts 2>/dev/null || true

rm -rf "$OUT_DIR"
mkdir -p "$OUT_DIR/_next"
cp "$BUILD_DIR/server/app/index.html" "$OUT_DIR/index.html"
if [ -f "$BUILD_DIR/server/app/reseller.html" ]; then
  cp "$BUILD_DIR/server/app/reseller.html" "$OUT_DIR/reseller.html"
fi
cp "$BUILD_DIR/server/pages/404.html" "$OUT_DIR/404.html"
cp -r "$BUILD_DIR/static" "$OUT_DIR/_next/static"
cp -r public/. "$OUT_DIR/"

akash_require_netlify_token || { echo "Add NETLIFY_AUTH_TOKEN to scripts/deploy.env (see scripts/deploy.env.example)." >&2; exit 1; }

cd "$OUT_DIR"
netlify deploy --dir . --no-build --site "$SITE_ID" --alias fresh \
  --json --message "AKASH AUTH v$VERSION" > deploy.json

DEPLOY_ID="$(node -e 'const j=require("./deploy.json");process.stdout.write(j.deploy_id||j.id||"")')"
[ -n "$DEPLOY_ID" ] || { echo "netlify deploy returned no deploy id" >&2; exit 1; }

netlify api restoreSiteDeploy --data "{\"site_id\":\"$SITE_ID\",\"deploy_id\":\"$DEPLOY_ID\"}" >/dev/null
netlify api lockDeploy --data "{\"deploy_id\":\"$DEPLOY_ID\"}" >/dev/null

node - "$SITE_URL" "$API_URL" "$VERSION" <<'NODE' || { echo "deploy verification failed" >&2; exit 1; }
const [site, api, version] = process.argv.slice(2);
(async () => {
  const html = await (await fetch(site + "/")).text();
  if (!html.includes(version)) throw new Error("version " + version + " not live");
  const scripts = [...html.matchAll(/src="(\/_next\/static\/[^"]+\.js)"/g)].map((m) => m[1]);
  const host = new URL(api).host;
  let ok = false;
  for (const s of scripts) {
    const code = await (await fetch(site + s)).text();
    if (code.includes(host)) ok = true;
  }
  if (!ok) throw new Error("live bundle points at the wrong API (expected " + host + ")");
  console.log("verified: version " + version + ", API " + host);
})().catch((e) => { console.error(e.message); process.exit(1); });
NODE

echo "Live: $SITE_URL (v$VERSION)"
