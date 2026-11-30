#!/bin/sh
set -e

# Schema is managed by Alembic in production (dev uses create_all at startup).
alembic upgrade head

# Idempotent: exits 1 when the admin already exists, which is fine.
python bootstrap_admin.py || true

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
