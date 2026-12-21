#!/bin/sh
set -e

alembic -c /app/backend/alembic.ini upgrade head
# Single worker by default: in-memory rate_limiter and SharePoint provider cache are process-local.
# Move rate limiting/caching to Redis before scaling WEB_CONCURRENCY > 1.
exec uvicorn backend.main:app --host 0.0.0.0 --port 8000 --workers "${WEB_CONCURRENCY:-1}" --proxy-headers
