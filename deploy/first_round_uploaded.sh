#!/bin/bash
# 1st Round uploaded recordings (LUCY 3) -- at night Lucy hears and grades the 1st
# rounds uploaded on the ARS Recordings web that Fathom doesn't have, and leaves
# the grades in Drive; Lucy 1's first-round-scorecards tick posts them (Megan
# 2026-12-17, Eve 2026-12-18). Ticks every 30 minutes; the 7 PM - 2:30 AM CT gate
# and the once-a-night check are in uploaded.py (--night).
#
# Manual:  bash deploy/first_round_uploaded.sh --night
set -u
cd "$(dirname "$0")/.." || exit 1

# Pick up pushed fixes before running (the pull is per wrapper, not per box).
if [ -d .git ]; then
  perl -e 'alarm 60; exec @ARGV' git pull --ff-only --autostash --quiet origin main 2>/dev/null || true
fi

# One pass at a time: grading a day of interviews can outlast a tick.
if pgrep -f "automations.first_round_scorecards.uploaded" > /dev/null 2>&1; then
    exit 0
fi

VENV_PY=".venv/bin/python3.14"; [ -x "$VENV_PY" ] || VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"
export PYTHONPATH="$(pwd)"
mkdir -p output/logs
LOG="output/logs/first_round_uploaded_$(date +%Y%m%d).log"

"$VENV_PY" -m automations.first_round_scorecards.uploaded "$@" >> "$LOG" 2>&1
rc=$?
if [ $rc -ne 0 ]; then
    echo "[$(date)] first-round-uploaded rc=$rc" >> "$LOG"
fi
exit $rc
