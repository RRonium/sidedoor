#!/usr/bin/env bash
# Runs the API and the web app together. Ctrl+C stops both.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ ! -x backend/.venv/bin/sidedoor-api ]; then echo "Run 'make setup' first."; exit 1; fi
if ! grep -qE '^TINYFISH_API_KEY=.+' .env 2>/dev/null; then
  echo "Put your TinyFish key in .env first:  TINYFISH_API_KEY=..."; exit 1
fi
backend/.venv/bin/sidedoor-api &
API_PID=$!
trap 'kill $API_PID 2>/dev/null || true' EXIT INT TERM
for _ in $(seq 1 30); do curl -sf http://127.0.0.1:8000/api/health >/dev/null && break; sleep 0.5; done
echo "API ready on http://127.0.0.1:8000  ·  opening the app on http://localhost:5173"
cd web && npm run dev -- --open
