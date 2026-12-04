#!/bin/sh
# Single-container start for free hosts (Render free web service): runs migrations,
# keeps the arq worker running in the background and serves the API + SPA on $PORT.
set -e

# Accept a plain Neon/Postgres URL (postgres://...?sslmode=require&channel_binding=require)
# and turn it into the asyncpg form the app expects.
QL_DATABASE_URL="$(python - <<'EOF'
import os
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

url = os.environ["QL_DATABASE_URL"]
parts = urlsplit(url)
scheme = parts.scheme
if scheme in ("postgres", "postgresql"):
    scheme = "postgresql+asyncpg"
query = []
for key, value in parse_qsl(parts.query):
    if key == "sslmode":
        query.append(("ssl", value))
    elif key != "channel_binding":
        query.append((key, value))
print(urlunsplit((scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)))
EOF
)"
export QL_DATABASE_URL
export QL_PUBLIC_BASE_URL="${QL_PUBLIC_BASE_URL:-${RENDER_EXTERNAL_URL:-http://localhost:${PORT:-8000}}}"

alembic upgrade head

# Restart the worker if it ever exits, so timers and the demo simulator keep running.
(
  while true; do
    arq app.worker.WorkerSettings || true
    echo "arq worker exited; restarting in 5s" >&2
    sleep 5
  done
) &

exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port "${PORT:-8000}" \
  --proxy-headers --forwarded-allow-ips '*'
