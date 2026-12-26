#!/bin/sh
set -e

alembic -c /app/backend/alembic.ini upgrade head
# Rate limiting and shared caching use Redis when REDIS_URL is configured (safe for WEB_CONCURRENCY > 1).
exec uvicorn backend.main:app --host 0.0.0.0 --port 8000 --workers "${WEB_CONCURRENCY:-1}" --proxy-headers
