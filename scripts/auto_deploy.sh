#!/usr/bin/env bash
# One-command rebuild + live deploy. Requires netlify CLI to be authenticated
# once on this machine; after that no browser/Gmail login is needed.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SITE_ID="9576694d-1482-40d1-9778-4450a4ca1fa7"
API_URL="https://wbapp-8kvqt7yeqgcvpsxx7ihuzr.apps.workbuddy.host"
SHARE_CODE="4OUMDHO443"
BUILD_DIR=".next-auto"
OUT_DIR="$ROOT/deploy-static"

cd "$ROOT"

VERSION="$(python - <<'PY'
from pathlib import Path
import re

front = Path("frontend/src/lib/site-version.ts")
back = Path("backend/app/version.py")
match = re.search(r'(\d+)\.(\d+)\.(\d+)', front.read_text(encoding="utf-8"))
major, minor, patch = (int(x) for x in match.groups())
patch += 1
version = f"{major}.{minor}.{patch}"
front.write_text(
    re.sub(r'\d+\.\d+\.\d+', version, front.read_text(encoding="utf-8"), count=1),
    encoding="utf-8",
)
back.write_text(
    re.sub(r'\d+\.\d+\.\d+', version, back.read_text(encoding="utf-8"), count=1),
    encoding="utf-8",
)
print(version)
PY
)"
echo "Building AKASH AUTH v$VERSION"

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

cd "$OUT_DIR"
netlify deploy --dir . --no-build --site "$SITE_ID" --alias fresh \
  --json --message "AKASH AUTH v$VERSION" > deploy.json

DEPLOY_ID="$(node -e 'const j=require("./deploy.json");process.stdout.write(j.deploy_id||j.id||"")')"

netlify api restoreSiteDeploy --data "{\"site_id\":\"$SITE_ID\",\"deploy_id\":\"$DEPLOY_ID\"}" >/dev/null
netlify api lockDeploy --data "{\"deploy_id\":\"$DEPLOY_ID\"}" >/dev/null

node - <<'NODE' || { echo "deploy verification failed" >&2; exit 1; }
const VERSION = process.argv[2];
const API_HOST = process.argv[3];
(async () => {
  const html = await (await fetch("https://akash-auth.netlify.app/")).text();
  if (!html.includes(VERSION)) throw new Error("version not live");
  const scripts = [...html.matchAll(/src="(\/_next\/static\/[^"]+\.js)"/g)].map((m) => m[1]);
  let api = "none";
  for (const s of scripts) {
    const code = await (await fetch("https://akash-auth.netlify.app" + s)).text();
    if (code.includes(API_HOST)) api = "ok";
  }
  if (api !== "ok") throw new Error("live bundle points at the wrong API");
  console.log("verified: version " + VERSION + ", API " + API_HOST);
})().catch((e) => { console.error(e.message); process.exit(1); });
NODE
"$VERSION" "$API_URL"

echo "Live: https://akash-auth.netlify.app (v$VERSION)"
