#!/bin/sh
# Container entrypoint: migrate, seed (both idempotent), then serve on Render's $PORT.
# Free Render web services have no pre-deploy command, so migrations run here. One instance only.
set -e
: "${DATABASE_URL:?DATABASE_URL is required}"
python -m alembic upgrade head
python -m scripts.seed
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips='*'
