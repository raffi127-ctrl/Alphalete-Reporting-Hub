#!/bin/bash
# Daily Update auditor -- every night at 10:00 PM CT (Eve 2026-12-10).
#
# For each office in automations/daily_update_audit/config.py: yesterday's 2nd
# rounds in AppStream vs the owner's Daily Update tab. What doesn't match goes
# in a group DM to the owner + admin (owner + Eve while there's no admin). A
# clean day sends nothing; a tab nobody has used in 7 days is skipped without
# an AppStream pull. READ-ONLY: never writes the owner's sheet.
#
#   bash deploy/daily_update_audit.sh                 # LIVE: all offices, yesterday, DMs
#   bash deploy/daily_update_audit.sh --office vincent --date 2026-12-08
#   bash deploy/daily_update_audit.sh --post-to D087ZGE2B0F   # test to Eve's self-DM
#
# Needs an AppStream session (any Lucy has one).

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
export PYTHONIOENCODING=utf-8

LOG_FILE="$LOG_DIR/daily-update-audit-$(date +%Y-%m-%d-%H%M%S).log"
echo "[$(date)] daily-update-audit starting (args: $*)" > "$LOG_FILE"

# Bash 3.2 on the minis: an EMPTY array under `set -u` is "unbound", and the
# scheduled pass passes no arguments -> `${ARGS[@]+...}`.
ARGS=("$@")
# The scheduled pass DMs; a hand run with --post-to/--sheet-only does not.
case " ${ARGS[*]+"${ARGS[*]}"} " in
  *" --post-to "*|*" --sheet-only "*|*" --post "*) ;;
  *) ARGS=(--post ${ARGS[@]+"${ARGS[@]}"}) ;;
esac

"$VENV_PY" -m automations.daily_update_audit.run ${ARGS[@]+"${ARGS[@]}"} >> "$LOG_FILE" 2>&1
ST=$?
echo "[$(date)] daily-update-audit finished exit=$ST" >> "$LOG_FILE"
exit $ST
