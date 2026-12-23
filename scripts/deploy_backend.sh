#!/usr/bin/env bash
# AKASH AUTH — deploy the backend (API) to its host.
#
#   bash scripts/deploy_backend.sh
#
# Reads the host choice from newserver.env / scripts/deploy.env:
#
#   BACKEND_PROVIDER=railway|render|fly|koyeb|cmd
#
#   railway : uses the Railway CLI (`railway up`), needs RAILWAY_TOKEN or
#             `railway login` once. BACKEND_SERVICE defaults to akash-auth-api.
#   render  : triggers the Render deploy hook (BACKEND_DEPLOY_HOOK_URL).
#   fly     : `fly deploy` from backend/ (needs flyctl + FLY_API_TOKEN).
#   koyeb   : `koyeb services redeploy akash-auth-api` (needs koyeb CLI token).
#   cmd     : runs BACKEND_DEPLOY_CMD verbatim (any custom command / script).
#
# When nothing is configured it prints the exact one-line setup and exits 2,
# so a caller can decide to continue (the panel deploy does not depend on it).
set -Eeuo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=scripts/lib.sh
. "$ROOT/scripts/lib.sh"

PROVIDER="${BACKEND_PROVIDER:-}"
API_URL="${API_URL:-}"
[ -n "$API_URL" ] || { echo "API_URL is empty — set it in newserver.env." >&2; exit 2; }
API_URL="${API_URL%/}"

say() { printf 'deploy_backend: %s\n' "$*"; }

case "$PROVIDER" in
  railway)
    command -v railway >/dev/null 2>&1 || {
      echo "Railway CLI not found. Install it once: npm i -g @railway/cli" >&2
      echo "Then: railway login  (one browser approval)  or set RAILWAY_TOKEN in scripts/deploy.env" >&2
      exit 2
    }
    [ -n "${RAILWAY_TOKEN:-}" ] || [ -f "$HOME/.railway/config.json" ] || {
      echo "Railway not authenticated. Run 'railway login' once, or set RAILWAY_TOKEN in scripts/deploy.env." >&2
      exit 2
    }
    SERVICE="${BACKEND_SERVICE:-akash-auth-api}"
    say "railway up -> service $SERVICE"
    (cd "$ROOT/backend" && railway up --service "$SERVICE" --detach)
    ;;
  render)
    [ -n "${BACKEND_DEPLOY_HOOK_URL:-}" ] || {
      echo "BACKEND_DEPLOY_HOOK_URL is empty. Copy the deploy hook from the Render service settings." >&2
      exit 2
    }
    say "triggering Render deploy hook"
    curl -fsS -X POST "$BACKEND_DEPLOY_HOOK_URL" >/dev/null
    ;;
  fly)
    command -v fly >/dev/null 2>&1 || command -v flyctl >/dev/null 2>&1 || {
      echo "flyctl not found. Install it once: https://fly.io/docs/flyctl/install/" >&2
      exit 2
    }
    FLY="$(command -v fly || command -v flyctl)"
    say "fly deploy (backend/deploy/fly.toml)"
    (cd "$ROOT/backend" && "$FLY" deploy --config deploy/fly.toml --remote-only)
    ;;
  koyeb)
    command -v koyeb >/dev/null 2>&1 || {
      echo "koyeb CLI not found. Install it once: https://www.koyeb.com/docs/cli" >&2
      exit 2
    }
    say "koyeb services redeploy"
    koyeb services redeploy akash-auth-api
    ;;
  cmd)
    [ -n "${BACKEND_DEPLOY_CMD:-}" ] || {
      echo "BACKEND_DEPLOY_CMD is empty." >&2
      exit 2
    }
    say "custom: $BACKEND_DEPLOY_CMD"
    (cd "$ROOT" && eval "$BACKEND_DEPLOY_CMD")
    ;;
  "")
    cat >&2 <<'EOF'
No backend deploy provider configured.

Pick ONE host for the API and add it to newserver.env (or scripts/deploy.env):

  BACKEND_PROVIDER=railway   + RAILWAY_TOKEN (or run `railway login` once)
  BACKEND_PROVIDER=render    + BACKEND_DEPLOY_HOOK_URL
  BACKEND_PROVIDER=fly       + FLY_API_TOKEN
  BACKEND_PROVIDER=koyeb     + KOYEB_TOKEN
  BACKEND_PROVIDER=cmd       + BACKEND_DEPLOY_CMD="<your command>"

The backend is a plain Docker/FastAPI app — see scripts/AUTO_UPDATE.md.
EOF
    exit 2
    ;;
  *)
    echo "Unknown BACKEND_PROVIDER: $PROVIDER" >&2
    exit 2
    ;;
esac

say "waiting for $API_URL/api/health"
for attempt in $(seq 1 60); do
  body="$(curl -fsS -m 10 "$API_URL/api/health" 2>/dev/null || true)"
  if printf '%s' "$body" | grep -q '"status":"ok"'; then
    say "healthy: $body"
    exit 0
  fi
  sleep 5
done
echo "API did not become healthy at $API_URL/api/health within 5 minutes" >&2
exit 1
