#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
PORT="${PORT:-8765}"
URL="http://127.0.0.1:${PORT}"

if ! curl -sSf "${URL}/api/health" >/dev/null 2>&1; then
  echo "Starting Hypixel SkyBlock Craft Flipper on ${URL}..."
  nohup python3 "${DIR}/api/server.py" > "${DIR}/api/server.log" 2>&1 &
  SERVER_PID=$!
  for _ in $(seq 1 30); do
    if curl -sSf "${URL}/api/health" >/dev/null 2>&1; then
      break
    fi
    sleep 0.25
  done
  echo "Dashboard running (PID ${SERVER_PID}). Logs: ${DIR}/api/server.log"
else
  echo "Dashboard already running at ${URL}"
fi

open "${URL}"
echo "Opened ${URL} in your default browser."
