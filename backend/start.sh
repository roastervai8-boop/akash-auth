#!/bin/sh
set -e

# ---------------------------------------------------------------------------
# AKASH AUTH — server entrypoint (works on any host: Render, Railway, Fly,
# VPS, Docker, or a plain `sh start.sh`).
#
#   DATABASE_URL   sqlite+aiosqlite:///./akash.db   (default, zero config)
#                  or postgresql+asyncpg://user:pass@host:5432/db
#   ENVIRONMENT    development | production
#   ADMIN_EMAIL / ADMIN_PASSWORD  optional: creates the first admin on a
#                  fresh database (idempotent — skipped if it exists)
# ---------------------------------------------------------------------------

if [ -z "${DATABASE_URL:-}" ]; then
  export DATABASE_URL="sqlite+aiosqlite:///./akash.db"
fi

cd "$(dirname "$0")"

# 1) Legacy SQLite top-up + stamp  2) create_all on a fresh DB  3) migrations
python init_db.py

# Idempotent: exits 1 when the admin already exists, which is fine.
python bootstrap_admin.py || true

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --no-server-header
