#!/bin/bash
# The owners' churn table + week-ending activation table to Carlos's Slack DM,
# every morning. Carlos 2026-11-27: "send me the churn and activation report
# everyday". Same two pictures as `lucy rerun nds_metrics_probe --owner-churn
# ... --dm` and `--owner-weeks ... --summary-only --dm` (owner_churn.py /
# owner_weeks.py). Runs on LUCY 1: its Tableau login sees every NDS owner
# (Lucy 2's sees only 5), and Raf's row comes from the D2D order log.
# Fired by launchd com.alphalete.owner-tables-dm at 9:00 every day.
#
# Carlos 2026-12-01: the activation table is the last 6 weeks, newest week on
# the far left, and BOTH tables also go in that day's NDS Metrics thread
# ("post on the nds metrics thread as well moving forward. also post the churn
# for me khlail colten jiaro as well"). The thread copy of the churn table has
# just those four (THREAD_CHURN); the DM keeps every owner. Activation runs
# first so the thread reads activation, then churn. Each table is DM'd before
# its thread post, and a table already in the thread is not posted again.
#
# Carlos 2026-12-03: add Atef Choudhury's numbers ("moving forward, just include
# him in it") -- to the report he is sent, so the DM. He is on the NDS log
# (1,166 lines, 22 reps that day). The thread's two tables keep the owners they
# had (THREAD_WEEKS / THREAD_CHURN): nobody asked for Atef there.

set -u
cd "$(dirname "$0")/.." || exit 1

VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"

LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/owner-tables-dm-$(date +%Y-%m-%d).log"

export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

OWNERS="Carlos Hidalgo;Khalil Mansour;Colten Wright;Jairo Ruiz;Rafael Hidalgo;Atef Choudhury"
THREAD_WEEKS="Carlos Hidalgo;Khalil Mansour;Colten Wright;Jairo Ruiz;Rafael Hidalgo"
THREAD_CHURN="Carlos Hidalgo;Khalil Mansour;Colten Wright;Jairo Ruiz"
DM="U046G04P5LG"   # Carlos

echo "[$(date)] owner tables DM starting" >> "$LOG_FILE"
"$VENV_PY" -m automations.nds_metrics.probe --owner-weeks "$OWNERS" --summary-only --dm "$DM" \
    --thread-ts today --thread-owners "$THREAD_WEEKS" >> "$LOG_FILE" 2>&1
rc2=$?
"$VENV_PY" -m automations.nds_metrics.probe --owner-churn "$OWNERS" --dm "$DM" \
    --thread-ts today --thread-owners "$THREAD_CHURN" >> "$LOG_FILE" 2>&1
rc1=$?
echo "[$(date)] owner tables DM done (churn exit $rc1, activation exit $rc2)" >> "$LOG_FILE"
[ $rc1 -eq 0 ] && [ $rc2 -eq 0 ]
