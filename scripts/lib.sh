#!/usr/bin/env bash
# AKASH AUTH — shared configuration loader for the auto-update scripts.
#
# Sourced by scripts/ultra_update.sh, scripts/auto_update.sh, scripts/auto_deploy.sh.
# Loads (in priority order, first value wins):
#   1. process environment
#   2. newserver.env      (project root — created from newserver.env.example)
#   3. scripts/deploy.env (machine-local secrets; NOT in git)
#
# The point: once newserver.env / deploy.env exist, no command ever asks for a
# Gmail / Netlify / GitHub login again.

AKASH_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AKASH_ENV_FILES=("$AKASH_ROOT/newserver.env" "$AKASH_ROOT/scripts/deploy.env")

akash_load_env_file() {
  local file="$1"
  [ -f "$file" ] || return 0
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    case "$line" in
      ''|\#*) continue ;;
    esac
    local key="${line%%=*}"
    local value="${line#*=}"
    value="${value#\"}"; value="${value%\"}"
    value="${value#\'}"; value="${value%\'}"
    key="$(printf '%s' "$key" | tr -d ' ')"
    [ -z "$key" ] && continue
    # Do not override a value that is already set in the environment.
    if [ -z "${!key+x}" ] || [ -z "${!key}" ]; then
      export "$key=$value"
    fi
  done < "$file"
}

for _akash_env in "${AKASH_ENV_FILES[@]}"; do
  akash_load_env_file "$_akash_env"
done
unset _akash_env

# Defaults that never change.
: "${SITE_ID:=9576694d-1482-40d1-9778-4450a4ca1fa7}"
: "${SITE_URL:=https://akash-auth.netlify.app}"
: "${API_URL:=}"
: "${API_SHARE_CODE:=}"

# Shared helpers.
akash_read_version() {
  python - "$AKASH_ROOT" <<'PY'
import re, sys
from pathlib import Path
root = Path(sys.argv[1])
text = (root / "backend/app/version.py").read_text(encoding="utf-8")
print(re.search(r"(\d+\.\d+\.\d+)", text).group(1))
PY
}

akash_bump_version() {
  python - "$AKASH_ROOT" <<'PY'
import re, sys
from pathlib import Path
root = Path(sys.argv[1])
front = root / "frontend/src/lib/site-version.ts"
back = root / "backend/app/version.py"
m = re.search(r"(\d+)\.(\d+)\.(\d+)", front.read_text(encoding="utf-8"))
major, minor, patch = (int(x) for x in m.groups())
version = f"{major}.{minor}.{patch + 1}"
front.write_text(re.sub(r"\d+\.\d+\.\d+", version, front.read_text(encoding="utf-8"), count=1), encoding="utf-8")
back.write_text(re.sub(r"\d+\.\d+\.\d+", version, back.read_text(encoding="utf-8"), count=1), encoding="utf-8")
print(version)
PY
}

# Netlify auth: the CLI reads NETLIFY_AUTH_TOKEN, or a token file in
# $NETLIFY_CONFIG_DIR/config.json. deploy.env provides the token; nothing is
# written outside the project.
akash_require_netlify_token() {
  if [ -n "${NETLIFY_AUTH_TOKEN:-}" ]; then
    export NETLIFY_AUTH_TOKEN
    return 0
  fi
  echo "AKASH: NETLIFY_AUTH_TOKEN is not set. Add it to scripts/deploy.env (chmod 600) once." >&2
  return 1
}
