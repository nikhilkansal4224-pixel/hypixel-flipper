#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
PORT="${PORT:-8765}"
URL="http://127.0.0.1:${PORT}"

case "${1:-}" in
  stop|--stop|kill|--kill)
    exec "${DIR}/Stop Craft Flipper.command"
    ;;
  status|--status)
    if curl -sSf "${URL}/api/health" >/dev/null 2>&1; then
      PID="$(cat "${DIR}/api/server.pid" 2>/dev/null || echo "unknown")"
      echo "Craft Flipper is running at ${URL} (PID ${PID})."
    else
      echo "Craft Flipper is not running."
    fi
    exit 0
    ;;
esac

if [ "$#" -gt 0 ]; then
  exec python3 "${DIR}/api/goal_planner.py" "$@"
fi

exec "${DIR}/Launch Craft Flipper.command"
