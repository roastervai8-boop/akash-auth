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

# 1) Legacy SQLite top-up + stamp  2) create_all on a fresh DB  3) migrations.
# Never fatal: init_db already swallows its own steps, and a container that
# refuses to bind because the database was slow to wake is a worse outage than
# one that serves while still on the previous schema (GET /api/status reports
# the drift).
python init_db.py || echo "init_db.py failed - starting anyway" >&2

# Idempotent: exits 1 when the admin already exists, which is fine.
python bootstrap_admin.py || true

# --timeout-keep-alive: a desktop client that dies mid-connection must not hold
# a worker. --timeout-graceful-shutdown: a redeploy must roll the old process in
# seconds, not wait out idle sockets, which is how a deploy turns into downtime.
exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port "${PORT:-8000}" \
  --no-server-header \
  --timeout-keep-alive 5 \
  --timeout-graceful-shutdown 3
