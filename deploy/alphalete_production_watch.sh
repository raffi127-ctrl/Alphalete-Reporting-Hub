#!/bin/bash
# Alphalete Production — re-post Highrollers + Spectrum Sales Board when Raf
# updates the board after the 4am post (Eve 2026-12-02). Every 15 minutes on
# LUCY 1 via launchd (com.alphalete.alphalete-production-watch) — the same box
# as the 4am post, because the baseline lives in its output/.
#
#   bash deploy/alphalete_production_watch.sh --dry-run   # compare only
#   bash deploy/alphalete_production_watch.sh             # live
#
# See automations/alphalete_production/watch.py.

set -u
cd "$(dirname "$0")/.." || exit 1

HOUR=$(date +%H)
HOUR=${HOUR#0}
# 06:00-15:59. Off-hours ticks cost a few ms here.
{ [ "$HOUR" -lt 6 ] || [ "$HOUR" -gt 15 ]; } && exit 0

VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"

LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/alphalete-production-watch-$(date +%Y-%m-%d).log"

export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

echo "[$(date)] watch starting (args: ${*:-none})" >> "$LOG_FILE"
"$VENV_PY" -m automations.alphalete_production.watch "$@" >> "$LOG_FILE" 2>&1
rc=$?
echo "[$(date)] watch done (exit $rc)" >> "$LOG_FILE"
exit $rc
