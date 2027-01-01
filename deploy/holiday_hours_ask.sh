#!/bin/bash
# Holiday Hours Check — three days before a major holiday, Lucy asks each ECO
# owner in their group DM whether their hours are changing (Megan 2026-12-31).
#
# Then she reads their answers in that DM and sets the hours herself.
#
# Runs every 15 minutes. The question goes once a day (first pass from 10:00);
# answers are read only while a question is open. On all but a few weeks a
# year a pass does nothing and exits 0. That is a clean run, not a miss.
#
# Manual dry test (lists who would be asked, sends nothing):
#   bash deploy/holiday_hours_ask.sh
# Real run (what the timer does):
#   bash deploy/holiday_hours_ask.sh --send
set -u
cd "$(dirname "$0")/.." || exit 1

# Overlap guard. Match the module, not the word.
if pgrep -f "automations.holiday_hours_ask.run" > /dev/null 2>&1; then
    echo "[$(date)] holiday-hours-ask SKIPPED — previous pass still running"
    exit 0
fi

VENV_PY=".venv/bin/python3.14"
[ -x "$VENV_PY" ] || VENV_PY=".venv/bin/python"
LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"

export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export _PYTHON_DEFAULT_USE_POSIX_SPAWN=1
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

LOG_FILE="$LOG_DIR/holiday-hours-ask-$(date +%Y-%m-%d).log"
# APPENDS: it runs every 15 minutes, and one pass must not erase the last.
echo "[$(date)] holiday-hours-ask starting: $*" >> "$LOG_FILE"

"$VENV_PY" -u -m automations.holiday_hours_ask.run "$@" >> "$LOG_FILE" 2>&1
# CAPTURED BEFORE ANY $(date): a `$(...)` between the run and `$?` overwrites
# the exit status with the subshell's, so a crashed job logs 0 and reads green.
ST=$?

echo "[$(date)] holiday-hours-ask finished exit=$ST" >> "$LOG_FILE"

# The card publishes ITSELF from run.py (only on a real, switched-on run), so
# nothing is published here: a second publish would double-count the pill.

# No-show marker: the agent FIRED.
[ "$ST" = "0" ] && touch "output/logs/.holiday-hours-ask-ran-$(date +%Y-%m-%d)" 2>/dev/null || true

# PROPAGATE the real status: an owner who could not be asked is a real miss.
exit "$ST"
