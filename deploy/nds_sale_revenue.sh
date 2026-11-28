#!/bin/bash
# Every rep's NDS (AT&T) $ for the day, for Carlos's live sales TEXT
# (Carlos 2026-11-28: "i would want it in the text chain ... in the () like
# this - (2NL, $800)"). Prices the day's orders off SaraPlus's order report
# and writes the hidden 'NDS Revenue Today' tab on the Vantura Master, which
# Lucy 1's standings text reads (icd_alerts/vantura_revenue.py). Nothing is
# posted anywhere. Fired by launchd on LUCY 2 every 2 minutes (Carlos 11/28:
# "can lucy check every 2 minutes instead of 5"; launchd never overlaps a run)
# (com.alphalete.nds-sale-revenue); silent outside 10am-12:20am.
#
# See automations/nds_metrics/sale_revenue.py.

set -u
cd "$(dirname "$0")/.." || exit 1

H=$((10#$(date +%H)))
M=$((10#$(date +%M)))
if [ "$H" -ge 1 ] && [ "$H" -lt 10 ]; then exit 0; fi
if [ "$H" -eq 0 ] && [ "$M" -gt 20 ]; then exit 0; fi

VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"

LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/nds-sale-revenue-$(date +%Y-%m-%d).log"

export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

echo "[$(date)] nds sale revenue check -> tab (extra args: ${*:-none})" >> "$LOG_FILE"
"$VENV_PY" -m automations.nds_metrics.sale_revenue --publish "$@" >> "$LOG_FILE" 2>&1
rc=$?
echo "[$(date)] nds sale revenue check done (exit $rc)" >> "$LOG_FILE"
exit $rc
