#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python3}"

if ! command -v npm >/dev/null 2>&1; then
  echo "npm not found. Install Node.js 20+ first." >&2
  exit 1
fi
if [[ ! -d "$ROOT_DIR/frontend/node_modules" ]]; then
  echo "Frontend dependencies are missing. Run: cd frontend && npm install" >&2
  exit 1
fi

if [[ -z "${VADAROD_DEMO_TOKEN:-}" ]]; then
  VADAROD_DEMO_TOKEN="$("$PYTHON_BIN" -c 'import secrets; print(secrets.token_hex(32))')"
  export VADAROD_DEMO_TOKEN
  echo "Generated an ephemeral local demo token for this run."
fi
if [[ "${#VADAROD_DEMO_TOKEN}" -lt 32 ]]; then
  echo "VADAROD_DEMO_TOKEN must be at least 32 characters." >&2
  exit 1
fi

export APP_ENV=development
export VADAROD_DEMO_AUTH_ENABLED=true
export VADAROD_DEMO_CLIENT_ID="${VADAROD_DEMO_CLIENT_ID:-2000000021}"
export VITE_API_BASE_URL="${VITE_API_BASE_URL:-http://127.0.0.1:8000}"
export VITE_VADAROD_DEMO_TOKEN="$VADAROD_DEMO_TOKEN"
export VITE_VADAROD_DEMO_CLIENT_ID="$VADAROD_DEMO_CLIENT_ID"

backend_pid=""
frontend_pid=""
cleanup() {
  [[ -n "$frontend_pid" ]] && kill "$frontend_pid" 2>/dev/null || true
  [[ -n "$backend_pid" ]] && kill "$backend_pid" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

(
  cd "$ROOT_DIR/backend"
  APP_ENV=development VADAROD_DEMO_AUTH_ENABLED=true \
  VADAROD_DEMO_TOKEN="$VADAROD_DEMO_TOKEN" \
  VADAROD_DEMO_CLIENT_ID="$VADAROD_DEMO_CLIENT_ID" \
  "$PYTHON_BIN" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
) &
backend_pid=$!

(
  cd "$ROOT_DIR/frontend"
  npm run dev -- --host 127.0.0.1
) &
frontend_pid=$!

echo
echo "VADAROD local demo: http://127.0.0.1:5173"
echo "Backend API:        http://127.0.0.1:8000/docs"
echo "Bank data:          organisers' Hackathon.rar fixtures"
echo "Payment execution:  disabled"
echo
wait
