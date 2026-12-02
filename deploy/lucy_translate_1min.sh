#!/bin/bash
# Lucy Translate — every minute on Lucy 3 via launchd
# (com.alphalete.lucy-translate). Each NEW Spanish post in the channels in
# automations/lucy_translate/config.py gets an English reply in its thread.
#
#   bash deploy/lucy_translate_1min.sh --dry-run   # preview, post nothing
#
# Runs 24/7. Pure Slack API + Claude: no Sheet writes, no browser, no windows.

set -u
cd "$(dirname "$0")/.." || exit 1

VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"   # fall back to system python if no venv

LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/lucy-translate-$(date +%Y-%m-%d).log"

export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export _PYTHON_DEFAULT_USE_POSIX_SPAWN=1
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

echo "[$(date)] lucy-translate starting (extra args: ${*:-none})" >> "$LOG_FILE"
"$VENV_PY" -m automations.lucy_translate.run "$@" >> "$LOG_FILE" 2>&1
# GRAB $? FIRST — command substitution in the next echo would reset it.
rc=$?
echo "[$(date)] lucy-translate done (exit $rc)" >> "$LOG_FILE"
exit $rc
