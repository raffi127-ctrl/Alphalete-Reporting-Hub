#!/bin/bash
# Daily 5:00pm + 9:00pm, plus Saturday 10:30am Slack send (machine-local, CT) on Lucy 4: rebuild the "Daily Expenses"
# tab in Raf's Monthly PNL from Raf's Tiller. launchd: com.alphalete.raf-daily-expenses.
#
# WHY 5PM. Tiller's daily sync lands ~12-4pm CT (its sheet clock is GMT, so the Date
# Added stamps read 18-22h). Maud 2026-12-04: "Can be the same time everyday" -> 5pm,
# after the sync, with a 9pm catch-up for a late sync. --if-new makes both cheap: the
# run only rebuilds when Tiller has rows added since the last build.
#
# WHY ITS OWN CLOCK. Lucy 4 runs no card scheduler; turning one on would also start
# every other timed card assigned to Lucy 4.
#
# Manual: bash deploy/raf_daily_expenses.sh   (add args, e.g. --dry-run)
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

LOG_FILE="output/logs/raf-daily-expenses-$(date +%Y-%m-%d-%H%M%S).log"
echo "[$(date)] raf daily expenses starting" > "$LOG_FILE"
"$VENV_PY" -c "from automations.day_orchestrator import hub_publish; hub_publish.publish_running('raf_daily_expenses','Raf Daily Expenses (Tiller -> Daily Expenses tab)')" >> "$LOG_FILE" 2>&1 || true
# SATURDAY SLACK (Maud 2026-12-08): from 10:30 on a Saturday, refresh + send the week's table to
# Raf + Maud as one group DM. slack_send keeps a once-per-Saturday marker, so the 5pm/9pm runs
# only send if the 10:30 one was missed (machine asleep) -- never twice.
if [ "$(date +%u)" = "6" ] && [ "$(date +%H%M)" -ge 1030 ] && [ $# -eq 0 ]; then
    "$VENV_PY" -u -m automations.raf_daily_expenses.slack_send --post >> "$LOG_FILE" 2>&1
    ST=$?
else
    "$VENV_PY" -u -m automations.raf_daily_expenses.run --if-new "$@" >> "$LOG_FILE" 2>&1
    ST=$?
fi
# MONTH TAB RE-SORT (Maud 2026-12-17): Raf's month tab (new layout, December 2026 on) groups rows by the
# Daily Expenses category, so re-sort it after every run; it only rewrites the tab when a category changed.
if [ $# -eq 0 ]; then
    "$VENV_PY" -u -m automations.raf_month_layout.run >> "$LOG_FILE" 2>&1 || echo "[$(date)] raf month layout FAILED (daily expenses unaffected)" >> "$LOG_FILE"
fi
_PUB=success; [ "$ST" -ne 0 ] && _PUB=failed
"$VENV_PY" -c "from automations.day_orchestrator import hub_publish; hub_publish.publish_done('raf_daily_expenses','Raf Daily Expenses (Tiller -> Daily Expenses tab)','$_PUB')" >> "$LOG_FILE" 2>&1 || true
echo "[$(date)] raf daily expenses finished exit=$ST" >> "$LOG_FILE"
exit 0
