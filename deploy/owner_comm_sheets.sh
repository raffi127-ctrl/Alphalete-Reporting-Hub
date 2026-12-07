#!/bin/bash
# Owner commission sheets on Lucy 4 (Maud 2026-12-07). launchd: com.alphalete.owner-comm-sheets.
#   Tuesday 11:30pm  -> build  (pull the new DD, build Option 2 sheet, upload to <owner>/Commission Sheets)
#   Wednesday 1am + /30min 8am-8pm -> sync --email (rep tabs + %, the owner's All in One PNL so
#                       manual changes land, and the weekly owner email once per owner)
# WHY ITS OWN CLOCK: Lucy 4 runs no card scheduler (same as raf-daily-expenses).
# Manual: bash deploy/owner_comm_sheets.sh build|sync
set -u
cd "$(dirname "$0")/.." || exit 1
mkdir -p output/logs
VENV_PY=""
for _cand in .venv/bin/python .venv/bin/python3.9 .venv/bin/python3; do
    [ -x "$_cand" ] && { VENV_PY="$_cand"; break; }
done
[ -z "$VENV_PY" ] && exit 1
export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

MODE="${1:-}"
if [ -z "$MODE" ]; then
    # date +%u: Mon=1 .. Sun=7 -> Tuesday builds, every other fire syncs
    if [ "$(date +%u)" = "2" ]; then MODE=build; else MODE=sync; fi
fi
EXTRA=""
# Wednesday: the owner emails go out with the 1 AM sync (late sheets: next sync)
[ "$MODE" = "sync" ] && [ "$(date +%u)" = "3" ] && EXTRA="--email"
NAME="Owner Commission Sheets ($MODE)"
LOG_FILE="output/logs/owner-comm-sheets-$MODE-$(date +%Y-%m-%d-%H%M%S).log"
echo "[$(date)] owner comm sheets $MODE starting" > "$LOG_FILE"
"$VENV_PY" -c "from automations.day_orchestrator import hub_publish; hub_publish.publish_running('owner_comm_sheets','$NAME')" >> "$LOG_FILE" 2>&1 || true
"$VENV_PY" -u -m automations.commission_sheet.owner_weekly "$MODE" $EXTRA >> "$LOG_FILE" 2>&1
ST=$?
_PUB=success; [ "$ST" -ne 0 ] && _PUB=failed
"$VENV_PY" -c "from automations.day_orchestrator import hub_publish; hub_publish.publish_done('owner_comm_sheets','$NAME','$_PUB')" >> "$LOG_FILE" 2>&1 || true
echo "[$(date)] owner comm sheets $MODE finished exit=$ST" >> "$LOG_FILE"
exit 0
