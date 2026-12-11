#!/bin/bash
# New Script Tracker -- Megan 2026-12-11: Valentina Rusconi's 2nd round show-up
# on the new 1st round script, one Slack DM from Lucy each evening she
# interviews (7 PM Central, Mon-Sat). Installed by
# `lucy rerun install_new_script_tracker_agent` (Lucy 3).
# launchd fires every hour; --scheduled sends only in the 19:00 Central hour,
# once a day. output/new_script_tracker/PAUSED stops it.
#
#   bash deploy/new_script_tracker.sh               # the scheduled pass
#   bash deploy/new_script_tracker.sh --date 2026-12-14   # print a day, send nothing

set -u
cd "$(dirname "$0")/.." || exit 1

VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"
LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"

export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export _PYTHON_DEFAULT_USE_POSIX_SPAWN=1
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

LOG_FILE="$LOG_DIR/new-script-tracker-$(date +%Y-%m-%d).log"
echo "[$(date)] new-script-tracker starting (args: $*)" >> "$LOG_FILE"

# The Hub card is published by run.py itself, only on the 7 PM pass (not on
# every hourly fire, and never on a print-only run).
if [ $# -eq 0 ]; then
  "$VENV_PY" -m automations.new_script_tracker.run --scheduled --send >> "$LOG_FILE" 2>&1
else
  "$VENV_PY" -m automations.new_script_tracker.run "$@" >> "$LOG_FILE" 2>&1
fi
ST=$?
echo "[$(date)] new-script-tracker finished exit=$ST" >> "$LOG_FILE"
exit $ST
