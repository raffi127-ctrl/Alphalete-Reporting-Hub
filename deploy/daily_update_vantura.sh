#!/bin/bash
# Carlos's Daily Update (Vantura workbook) filled from ApplicantStream 11580
# (automations/daily_update_fill/vantura.py). Carlos 2026-12-30: "Update it at
# 4 o'clock, check it at 5 o'clock, 6 p.m. and 7 p.m." -- launchd on LUCY 2,
# com.alphalete.daily-update-vantura. Every tick is the same pass: today plus
# the 7 days before it, new rows and forward moves only.
#
#   bash deploy/daily_update_vantura.sh                 # what launchd runs (--write)
#   python -m automations.daily_update_fill.vantura     # plan only, writes nothing
set -u
cd "$(dirname "$0")/.." || exit 1
VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"
LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/daily-update-vantura-$(date +%Y-%m-%d).log"
export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export NO_COLOR=1
export PYTHONPATH="$(pwd)"
echo "[$(date)] daily update (vantura) tick" >> "$LOG_FILE"
"$VENV_PY" -m automations.daily_update_fill.vantura --write "$@" >> "$LOG_FILE" 2>&1
rc=$?
echo "[$(date)] daily update (vantura) done (exit $rc)" >> "$LOG_FILE"
exit $rc
