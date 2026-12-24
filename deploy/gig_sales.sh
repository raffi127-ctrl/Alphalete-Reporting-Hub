#!/bin/bash
# Gig Sales (300/500/1000 per rep) -> 'Gig Sales' tab + #alphalete-sales. LUCY 1.
# 05:30 and 06:15 Central: after rc_contact_sync_raf's 05:00 SaraPlus pull, whose
# file it reads (no browser here). The 06:15 pass is a retry; once posted, the
# module does nothing more that day.
# NOT LIVE until LIVE = True in automations/gig_sales/run.py.
set -u
cd "$(dirname "$0")/.." || exit 1

if pgrep -f "automations.gig_sales.run" > /dev/null 2>&1; then
    echo "[$(date)] gig-sales SKIPPED - previous pass still running"
    exit 0
fi

VENV_PY=".venv/bin/python3.14"
[ -x "$VENV_PY" ] || VENV_PY=".venv/bin/python"
mkdir -p output/logs
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

LOG_FILE="output/logs/gig-sales-$(date +%Y-%m-%d-%H%M%S).log"
"$VENV_PY" -u -m automations.gig_sales.run --write --live-sheet --post > "$LOG_FILE" 2>&1
echo "[$(date)] gig-sales finished exit=$?" >> "$LOG_FILE"
exit 0
