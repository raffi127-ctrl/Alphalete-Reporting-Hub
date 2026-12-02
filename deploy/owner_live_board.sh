#!/bin/bash
# Owner Sales Board live fill -- each owner's Lucy ECO sales onto their Google
# Sheet sales board (Raf 2026-12-02, first owner Cyrus Wade). Every 10 minutes
# via launchd (com.alphalete.owner-live-board). Writes only for boards with
# "apply": true in automations/owner_live_board/config.json.
#
#   bash deploy/owner_live_board.sh            # live (per-board apply flag)
#
# See automations/owner_live_board/run.py.

set -u
cd "$(dirname "$0")/.." || exit 1

HOUR=$(date +%H)
HOUR=${HOUR#0}
# 11:00-21:59 machine-local (Cy's Lucy ECO window is 11:30-21:15 CT).
{ [ "$HOUR" -lt 11 ] || [ "$HOUR" -gt 21 ]; } && exit 0

VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"

LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/owner-live-board-$(date +%Y-%m-%d).log"

export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

echo "[$(date)] owner live board starting" >> "$LOG_FILE"
"$VENV_PY" -m automations.owner_live_board.run --apply "$@" >> "$LOG_FILE" 2>&1
rc=$?
echo "[$(date)] owner live board done (exit $rc)" >> "$LOG_FILE"
exit $rc
