#!/usr/bin/env bash
# Usage: ./run_session.sh 1h 12      → 12 hours
#        ./run_session.sh 30m 1h     → 30 minutes
set -euo pipefail
cd "$(dirname "$0")"
DURATION="${1:?duration required (e.g. 12h, 24h, 30m)}"
SESSION="${2:?session name required}"
if [[ "$DURATION" =~ ^([0-9]+)h$ ]]; then
  RUN_ARGS=(--hours "${BASH_REMATCH[1]}")
elif [[ "$DURATION" =~ ^([0-9]+)m$ ]]; then
  RUN_ARGS=(--minutes "${BASH_REMATCH[1]}")
else
  echo "Duration format: 12h or 30m"
  exit 1
fi
PYTHON="${PWD}/.venv/bin/python"
if [[ ! -x "$PYTHON" ]]; then
  echo "Create venv first: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
  exit 1
fi
mkdir -p data
LOG="data/log_${SESSION}.txt"
echo "Starting session=${SESSION} duration=${DURATION} → $LOG"
nohup "$PYTHON" main.py run "${RUN_ARGS[@]}" --session "$SESSION" -v > "$LOG" 2>&1 &
echo "PID $! — tail -f $LOG"
