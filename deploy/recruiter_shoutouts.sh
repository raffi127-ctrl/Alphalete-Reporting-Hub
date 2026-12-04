#!/bin/bash
# Lucy recruiter shoutouts -> #ars-team-random, tagging @channel (Eve + Camila,
# 2026-12-02). Mon-Fri: 7:50 AM CT pep talk + record-your-interviews reminder,
# 5:00 PM CT shoutouts from the ARS REPORT workbooks (sheets due complete by 5).
#
# Installed by `lucy rerun install_recruiter_shoutouts_agent` (Lucy 3, the lightest Lucy — Eve 12/2).
# launchd fires at :00, :15, :20 (11:20 CT break note) and :30 of every hour on the local clock; the module's
# --scheduled gate decides from the CENTRAL time and sends each message once a
# day, whatever zone the Mac is on. output/recruiter_shoutouts/PAUSED stops it.
#
#   bash deploy/recruiter_shoutouts.sh                       # the scheduled pass
#   bash deploy/recruiter_shoutouts.sh --evening --dry-run   # now, send nothing

set -u
cd "$(dirname "$0")/.." || exit 1

VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"
LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"

export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export _PYTHON_DEFAULT_USE_POSIX_SPAWN=1
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

LOG_FILE="$LOG_DIR/recruiter-shoutouts-$(date +%Y-%m-%d).log"
echo "[$(date)] recruiter-shoutouts starting (args: $*)" >> "$LOG_FILE"

if [ $# -eq 0 ]; then
  "$VENV_PY" -m automations.recruiter_shoutouts.run --scheduled >> "$LOG_FILE" 2>&1
else
  "$VENV_PY" -m automations.recruiter_shoutouts.run "$@" >> "$LOG_FILE" 2>&1
fi
ST=$?
echo "[$(date)] recruiter-shoutouts finished exit=$ST" >> "$LOG_FILE"
exit $ST
