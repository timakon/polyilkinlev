#!/usr/bin/env bash
# Сравнение нескольких задержек за один запуск (6 часов по умолчанию).
#
# Usage:
#   ./run_compare.sh                          # 6h, задержки 0,0.3,0.5,1,2
#   ./run_compare.sh 6h "0,0.5,1,2,3" mytest   # свои задержки и префикс сессии
#
set -euo pipefail
cd "$(dirname "$0")"
DURATION="${1:-6h}"
LATENCIES="${2:-0,0.3,0.5,1,2}"
SESSION_PREFIX="${3:-compare6h}"

if [[ "$DURATION" =~ ^([0-9]+)h$ ]]; then
  RUN_ARGS=(--hours "${BASH_REMATCH[1]}")
elif [[ "$DURATION" =~ ^([0-9]+)m$ ]]; then
  RUN_ARGS=(--minutes "${BASH_REMATCH[1]}")
else
  echo "Duration: 6h or 360m"
  exit 1
fi

PYTHON="${PWD}/.venv/bin/python"
if [[ ! -x "$PYTHON" ]]; then
  echo "Create venv: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
  exit 1
fi

mkdir -p data/logs
STAMP=$(date +%Y%m%d_%H%M%S)
MASTER="data/logs/${SESSION_PREFIX}_${STAMP}_master.txt"
echo "Запуск compare-latency=${LATENCIES} duration=${DURATION}"
echo "  мастер-лог (консоль): tail -f $MASTER"
echo "  по одному файлу на задержку: data/logs/${SESSION_PREFIX}_*_${STAMP}_lat*.log"
echo "  SQLite: data/paper_bot_${SESSION_PREFIX}_lat*.db"
echo "  манифест: data/logs/${SESSION_PREFIX}_${STAMP}_manifest.json"

nohup "$PYTHON" main.py run \
  --compare-latency "$LATENCIES" \
  "${RUN_ARGS[@]}" \
  --session "$SESSION_PREFIX" \
  --log-dir data/logs \
  -v > "$MASTER" 2>&1 &

echo "PID $!"
