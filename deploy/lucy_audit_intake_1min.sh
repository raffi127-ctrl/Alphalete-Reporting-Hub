#!/bin/bash
# Lucy -> 2nd round auditor hand-off — every minute on Lucy 1 via launchd
# (com.alphalete.lucy-audit-intake). A Voice Memo a rep shares to Lucy in
# Slack goes to the Lucy Interview Auditor (automations/audit_bot/lucy_intake.py).
#
#   bash deploy/lucy_audit_intake_1min.sh --dry-run   # preview, hand off nothing
#
# Runs 24/7. Pure Slack API + local files: no Sheet writes, no browser, no windows.

set -u
cd "$(dirname "$0")/.." || exit 1

VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"   # fall back to system python if no venv

LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/lucy-audit-intake-$(date +%Y-%m-%d).log"

export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export _PYTHON_DEFAULT_USE_POSIX_SPAWN=1
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

echo "[$(date)] lucy-audit-intake starting (extra args: ${*:-none})" >> "$LOG_FILE"
"$VENV_PY" -m automations.audit_bot.lucy_intake "$@" >> "$LOG_FILE" 2>&1
# GRAB $? FIRST — command substitution in the next echo would reset it.
rc=$?
echo "[$(date)] lucy-audit-intake done (exit $rc)" >> "$LOG_FILE"
exit $rc
