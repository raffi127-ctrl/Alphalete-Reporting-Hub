#!/bin/bash
# Fiber Zip Penetration — refresh Raf's zip numbers once a late Tableau feed
# catches up, and tell him (Eve 2026-12-04). Every 30 minutes on LUCY 1 via
# launchd (com.alphalete.fiber-zip-catchup) — the same box as the 4am fill,
# because "today's fill went out on a stale feed" lives in its output/.
#
# A tick on a normal day reads one small JSON and exits: no Tableau, no Sheets.
#
#   bash deploy/fiber_zip_catchup.sh            # live
#   bash deploy/fiber_zip_catchup.sh --dry-run
#
# See automations/fiber_zip_penetration/feed.py.

set -u
cd "$(dirname "$0")/.." || exit 1

HOUR=$(date +%H)
HOUR=${HOUR#0}
# 06:00-15:59. Off-hours ticks cost a few ms here.
{ [ "$HOUR" -lt 6 ] || [ "$HOUR" -gt 15 ]; } && exit 0

# The 4am fill (or a hand re-run) still going -> it will settle today itself.
if pgrep -f "automations.fiber_zip_penetration.run" > /dev/null 2>&1; then
    exit 0
fi

# This wrapper is not the orchestrator, so nothing else pulls new code for it.
if [ -d .git ]; then
    perl -e 'alarm 60; exec @ARGV' git pull --ff-only --autostash --quiet origin main 2>/dev/null || true
fi

VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"

LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/fiber-zip-catchup-$(date +%Y-%m-%d).log"

export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

echo "[$(date)] catch-up tick (args: ${*:-none})" >> "$LOG_FILE"
"$VENV_PY" -m automations.fiber_zip_penetration.run --catch-up "$@" >> "$LOG_FILE" 2>&1
rc=$?
echo "[$(date)] catch-up done (exit $rc)" >> "$LOG_FILE"
exit $rc
