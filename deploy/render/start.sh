#!/usr/bin/env bash
set -euo pipefail

: "${DATABASE_URL:?Set the PostgreSQL connection string}"
: "${MONGODB_URL:?Set the MongoDB Atlas connection string}"
: "${RENDER_EXTERNAL_URL:?Expected an HTTPS deployment URL}"

if [[ -z "${VOICEOPS_PASSWORD_HASH:-}" ]]; then
    : "${VOICEOPS_PASSWORD:?Set or generate a demo login password in the host environment}"
    if (( ${#VOICEOPS_PASSWORD} < 24 || ${#VOICEOPS_PASSWORD} > 72 )); then
        echo 'Expected a generated demo password between 24 and 72 characters.' >&2
        exit 1
    fi
    VOICEOPS_PASSWORD_HASH=$(printf '%s\n' "$VOICEOPS_PASSWORD" | caddy hash-password --bcrypt-cost 10)
fi
unset VOICEOPS_PASSWORD
export VOICEOPS_PASSWORD_HASH

if [[ ! "$RENDER_EXTERNAL_URL" =~ ^https://[A-Za-z0-9.-]+$ ]]; then
    echo 'Expected an HTTPS origin without a path.' >&2
    exit 1
fi
if [[ ! "$VOICEOPS_PASSWORD_HASH" =~ ^\$2[aby]\$[0-9]{2}\$[./A-Za-z0-9]{53}$ ]]; then
    echo 'The demo login requires a valid bcrypt password hash.' >&2
    exit 1
fi

export CORS_ORIGINS="$RENDER_EXTERNAL_URL"
caddy validate --config /app/deploy/Caddyfile --adapter caddyfile
alembic -c migrations/alembic.ini upgrade head

backend_pid=''
gateway_pid=''
cleanup() {
    if [[ -n "$gateway_pid" ]]; then
        kill "$gateway_pid" 2>/dev/null || true
    fi
    if [[ -n "$backend_pid" ]]; then
        kill "$backend_pid" 2>/dev/null || true
    fi
    wait || true
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

uvicorn app.main:app --host 127.0.0.1 --port 8000 --forwarded-allow-ips 127.0.0.1 &
backend_pid=$!

python - <<'PY'
import json
import time
from urllib.error import URLError
from urllib.request import urlopen

deadline = time.monotonic() + 150
while time.monotonic() < deadline:
    try:
        with urlopen('http://127.0.0.1:8000/api/v1/health', timeout=8) as response:
            health = json.load(response)
        if health['status'] == 'healthy' and health['checkpointer_backend'] == 'postgres':
            break
    except (TimeoutError, URLError, ValueError):
        pass
    time.sleep(2)
else:
    raise SystemExit('Startup did not verify PostgreSQL, MongoDB, ChromaDB and PostgresSaver.')
PY

caddy run --config /app/deploy/Caddyfile --adapter caddyfile &
gateway_pid=$!
wait -n "$backend_pid" "$gateway_pid"
