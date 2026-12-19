#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
PORT="${PORT:-8765}"
PID_FILE="${DIR}/api/server.pid"

killed=0

if [ -f "${PID_FILE}" ]; then
  PID="$(cat "${PID_FILE}" 2>/dev/null || true)"
  if [ -n "${PID}" ] && kill -0 "${PID}" 2>/dev/null; then
    kill "${PID}" 2>/dev/null || true
    for _ in $(seq 1 20); do
      if ! kill -0 "${PID}" 2>/dev/null; then
        break
      fi
      sleep 0.15
    done
    if kill -0 "${PID}" 2>/dev/null; then
      kill -9 "${PID}" 2>/dev/null || true
    fi
    echo "Stopped Craft Flipper server (PID ${PID})."
    killed=1
  fi
  rm -f "${PID_FILE}"
fi

# Fallback: stop any listener still bound on the configured port
if command -v lsof >/dev/null 2>&1; then
  PORT_PIDS="$(lsof -tiTCP:"${PORT}" -sTCP:LISTEN 2>/dev/null || true)"
  if [ -n "${PORT_PIDS}" ]; then
    echo "${PORT_PIDS}" | xargs kill 2>/dev/null || true
    echo "Stopped Craft Flipper listener on port ${PORT} (PID(s): ${PORT_PIDS})."
    killed=1
  fi
fi

if [ "${killed}" -eq 0 ]; then
  echo "Craft Flipper server is not running on port ${PORT}."
fi
