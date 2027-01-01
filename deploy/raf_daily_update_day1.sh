#!/bin/bash
# Showed To Day 1 -> 7:15 PM CT Mon-Sat on LUCY 2 (Megan, 2026-12-31).
# Fills column K of Raf's Daily Update (test copy, "Daily Update 2026 - LUCY"):
# did the person who was brought on turn up on their start day? Raf's sheet
# only. Only ever fills an EMPTY cell, so a re-run is safe.
#
# WHY 7:15 AND NOT INSIDE THE 5 PM RUN: it drives Lucy 2's one AppStream
# browser for a long time. On 12/30 it held it 5:03-6:33 PM, so the other four
# owners' Daily Updates waited and the 5:05 Ad Sales pass crashed. 7:15 is just
# after the 7:05 Ad Sales pass.
#
# NO Hub phase, on purpose: the Daily Update card is green only when every
# OFFICE posted, and this is not a post. It alerts when it fails.
set -u
cd "$(dirname "$0")/.." || exit 1
if pgrep -f "automations.raf_daily_update.day1" > /dev/null 2>&1; then
    echo "[$(date)] showed-to-day-1 SKIPPED — previous run still going"
    exit 0
fi
VENV_PY=".venv/bin/python3.14"
[ -x "$VENV_PY" ] || VENV_PY=".venv/bin/python"
LOG_DIR="output/logs"; mkdir -p "$LOG_DIR"
export PYTHONPATH="$(pwd)" NO_COLOR=1

run_day1() {
    local LOG_FILE="$LOG_DIR/raf-daily-update-day1-$(date +%Y-%m-%d-%H%M%S).log"
    "$VENV_PY" -u -m automations.raf_daily_update.day1 "$@" >> "$LOG_FILE" 2>&1
    local ST=$?
    if [ $ST -ne 0 ]; then
        "$VENV_PY" - "$LOG_FILE" <<'PY'
import sys
from pathlib import Path
try:
    from automations.day_orchestrator import notify
    from automations.day_orchestrator.registry import load_config
    from automations.shared import log_excerpt
    tail = log_excerpt.from_file(sys.argv[1], limit=25)
    notify.post_alert(
        ":rotating_light: *Raf Daily Update · Showed To Day 1* failed",
        ["```"] + tail + ["```",
         # The flags are the point: bare `rerun raf_daily_update_day1` is
         # a DRY run (base_args is empty) and fills nothing (2026-11-21).
         "Re-run: `lucy rerun raf_daily_update_day1 --write --test-sheet`"],
        tag="raf-daily-update-day1-failed", cfg=load_config(),
        incident="standalone-raf_daily_update_day1")
except Exception as e:
    print("alert failed:", e)
PY
    fi
    return $ST
}
run_day1 --write --test-sheet
