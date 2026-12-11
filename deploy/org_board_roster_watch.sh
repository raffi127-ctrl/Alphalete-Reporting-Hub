#!/bin/bash
# Daily 7:35 PM (machine-local, Central) on Lucy 4: DM Maud who was added to or removed from the
# Org Sales Board since the last check (Maud 2026-12-11). No DM when nothing changed.
# launchd: com.alphalete.org-board-roster-watch.
#
# Manual preview (sends nothing): python -m automations.org_board_roster_watch.run
set -u
cd "$(dirname "$0")/.." || exit 1
mkdir -p output/logs
VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"
export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export NO_COLOR=1
export PYTHONPATH="$(pwd)"
LOG_FILE="output/logs/org-board-roster-watch-$(date +%Y-%m-%d).log"
"$VENV_PY" -u -m automations.org_board_roster_watch.run --send >> "$LOG_FILE" 2>&1
exit $?
