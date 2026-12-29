#!/bin/bash
# Carlos's Indeed ads ranked by cost per 2nd round -> the Morning Reports PDF,
# A Players chat only (Carlos 2026-12-18: "Remake this every morning and add to
# the morning files in the Aplayers text chain").
# Fired by launchd on LUCY 2: com.alphalete.ad-ranking at 5:00, retries 5:30 /
# 6:00 / 6:15 (a tick that finds today's page already in stops at once), and
# 21:45 -- the evening tick only DMs Carlos the page (cards in brackets) when an
# account went down at the 9 PM sweep that his last picture did not show.
#
#   bash deploy/ad_ranking.sh                       # what launchd runs (--drop)
#   python -m automations.ad_ranking.run --preview-tab   # picture only, texts nobody
set -u
cd "$(dirname "$0")/.." || exit 1
VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"
LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/ad-ranking-$(date +%Y-%m-%d).log"
export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export NO_COLOR=1
export PYTHONPATH="$(pwd)"
echo "[$(date)] ad ranking tick" >> "$LOG_FILE"
"$VENV_PY" -m automations.ad_ranking.run --drop "$@" >> "$LOG_FILE" 2>&1
rc=$?
echo "[$(date)] ad ranking done (exit $rc)" >> "$LOG_FILE"
exit $rc
