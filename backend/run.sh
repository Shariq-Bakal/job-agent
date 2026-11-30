#!/usr/bin/env bash
# Start the API on http://127.0.0.1:8000 (docs at /docs).
# 127.0.0.1 on purpose: the API can send emails, so it must not be reachable from your network.
set -euo pipefail
cd "$(dirname "$0")"
# PORT=8010 ./backend/run.sh  if 8000 is taken (then set NEXT_PUBLIC_API_URL in frontend/.env.local)
exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "${PORT:-8000}" --reload
