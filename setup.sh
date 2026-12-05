#!/usr/bin/env bash
# One-time setup. Safe to run again: it never overwrites your .env files.
set -euo pipefail
cd "$(dirname "$0")"

echo "== Backend: virtual environment + packages"
cd backend
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt -r requirements-dev.txt
[ -f .env ] || { cp .env.example .env; echo "Created backend/.env - fill in your keys."; }
mkdir -p data
cd ..

echo "== Frontend: npm packages"
cd frontend
npm install --silent
cd ..

echo
echo "Done. Optional, for scraping: backend/.venv/bin/playwright install chromium"
echo "Then: ./backend/run.sh   and in a 2nd terminal:   cd frontend && npm run dev"
