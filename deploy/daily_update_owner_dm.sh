#!/bin/bash
# Raf's DM with Vincent's + Rashad's Daily Update (Raf, 2026-12-22), on Lucy 4.
#   5:25 PM CT Mon-Sat -> today        (lands ~5:30 PM)
#   3:45 AM CT Tue-Sun -> yesterday    (lands ~4:00 AM, before the 4am run
#                                       takes this machine's AppStream console)
# Which one it is comes from the clock; pass --slot to choose by hand.
# A rerun sends only the office that is missing.
set -u
cd "$(dirname "$0")/.." || exit 1
VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"
LOG_DIR="output/logs"; mkdir -p "$LOG_DIR"
export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES NO_PROXY='*'
export _PYTHON_DEFAULT_USE_POSIX_SPAWN=1 NO_COLOR=1
export PYTHONPATH="$(pwd)" PYTHONIOENCODING=utf-8

SLOT=pm
[ "$(date +%H)" -lt 12 ] && SLOT=am
LOG_FILE="$LOG_DIR/daily-update-owner-dm-$(date +%Y-%m-%d-%H%M%S).log"

"$VENV_PY" -u -m automations.raf_daily_update.owner_dm --slot "$SLOT" --post "$@" >> "$LOG_FILE" 2>&1
ST=$?
if [ $ST -ne 0 ]; then
    "$VENV_PY" - "$LOG_FILE" "$SLOT" <<'PY'
import sys
try:
    from automations.day_orchestrator import notify
    from automations.day_orchestrator.registry import load_config
    from automations.shared import log_excerpt
    log, slot = sys.argv[1:3]
    notify.post_alert(
        ":rotating_light: *Daily Update DM (Vincent + Rashad)* failed",
        ["```"] + log_excerpt.from_file(log, limit=25) + ["```",
         f'Re-run: `lucy rerun daily_update_owner_dm --slot {slot} --post --machine "Lucy 4"`'],
        tag="daily-update-owner-dm-failed", cfg=load_config(),
        incident="standalone-daily_update_owner_dm")
except Exception as e:
    print("alert failed:", e)
PY
fi
exit $ST
