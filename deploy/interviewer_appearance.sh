#!/bin/bash
# Interviewer appearance check (Megan 12/1, Eve 12/2): at 10:15 and 14:15 CT, Lucy looks at
# the new 1st-round Zoom screenshots of the offices in
# config.APPEARANCE_OFFICES and posts in #interviewers-compliance when an
# interviewer's professional look is off (automations/ad_photo_threads/appearance.py).
# Its own LaunchAgent (com.alphalete.interviewer-appearance.plist) on LUCY 3,
# not inside Lucy 1's ad-photo-threads tick: Megan asked for nothing more on
# Lucy 1. Ticks every 15 min; Mon-Fri and the slot gate live in Python
# (appearance.if_due), so an idle tick costs nothing.
#
# Manual:  bash deploy/interviewer_appearance.sh      (a tick)
set -u
cd "$(dirname "$0")/.." || exit 1

# Pick up pushed fixes before running (the pull is per wrapper, not per box).
if [ -d .git ]; then
  perl -e 'alarm 60; exec @ARGV' git pull --ff-only --autostash --quiet origin main 2>/dev/null || true
fi

# One tick at a time: two would race on state.json and double-post.
if pgrep -f "automations.ad_photo_threads.run --appearance-tick" > /dev/null 2>&1; then
    exit 0
fi

VENV_PY=".venv/bin/python3.14"; [ -x "$VENV_PY" ] || VENV_PY=".venv/bin/python"
mkdir -p output/logs
LOG="output/logs/interviewer_appearance_$(date +%Y%m%d).log"

"$VENV_PY" -m automations.ad_photo_threads.run --appearance-tick "$@" >> "$LOG" 2>&1
rc=$?
if [ $rc -ne 0 ]; then
    echo "[$(date)] interviewer-appearance rc=$rc" >> "$LOG"
fi
exit $rc
