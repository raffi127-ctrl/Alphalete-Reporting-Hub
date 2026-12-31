#!/bin/bash
# Val's Daily Update post, made by Lucy (automations/daily_update_fill/new_hires_post.py).
# Carlos 2026-12-31: "Send it in a slack message on the recruiting chat ... and on
# the aplayers text chain at 4:45pm and include it in the morning daily file ...
# Before you resend in the morning just make sure check because it's probably
# been updated by then." launchd on LUCY 2, com.alphalete.new-hires-post:
#   05:45  full Daily Update pass, then the latest day's post -> Morning Reports PDF (A Players)
#   16:45  quick pass for today, then today's post -> recruiting channel + NEW A Players;
#          Fridays (Thursday before a Friday holiday) also Monday's classroom confirmations
set -u
cd "$(dirname "$0")/.." || exit 1
VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"
LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/new-hires-post-$(date +%Y-%m-%d).log"
export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export NO_COLOR=1
export PYTHONPATH="$(pwd)"
if [ "$(date +%H)" -lt 12 ]; then
  ARGS=(--fill-lookback 7 --day last --drop)
else
  ARGS=(--fill-lookback 0 --day today --slack --text aplayers --friday-confirmations)
fi
echo "[$(date)] new hires post tick: ${ARGS[*]} $*" >> "$LOG_FILE"
"$VENV_PY" -m automations.daily_update_fill.new_hires_post "${ARGS[@]}" "$@" >> "$LOG_FILE" 2>&1
rc=$?
echo "[$(date)] new hires post done (exit $rc)" >> "$LOG_FILE"
exit $rc
