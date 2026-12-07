#!/bin/bash
# Alphalete Sales Board — Roll Call Off / Terminated / STF -> the Line Up,
# EVERY MINUTE of the selling day (Raf + Eve 2026-12-07), on LUCY 1 via launchd
# (com.alphalete.alphalete-lineup-pool).
#
#   bash deploy/alphalete_lineup_pool_1min.sh --dry-run   # preview, writes nothing
#
# Split out of the 5-minute SaraPlus sweep: that sweep takes most of its 5
# minutes, so the Line Up could never update faster from inside it. This job
# only reads the board's Roll Call and writes the Line Up: no SaraPlus, no
# login. A minute where nobody's Off/T/STF changed costs one Sheet read.
#
# Same hours as the sweep: noon to midnight, Saturday from 10:30. The gate is
# in bash so an off-hours tick costs milliseconds; lineup_pool --tick re-checks
# it in Python. test_window pins these numbers to config.

set -u
cd "$(dirname "$0")/.." || exit 1

HHMM=$(date +%H%M)
DOW=$(date +%u)          # 1=Mon .. 6=Sat 7=Sun
START=1200
SAT_START=1030
[ "$DOW" -eq 6 ] && START=$SAT_START
# 10#: a leading-zero HHMM like 0959 would otherwise read as octal.
[ $((10#$HHMM)) -lt "$START" ] && exit 0

VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"

LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/alphalete-lineup-pool-$(date +%Y-%m-%d).log"

export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

# Quiet on purpose: 720 ticks a day. Python prints only when it wrote
# something, and a failure leaves its exit code here.
OUT=$("$VENV_PY" -m automations.alphalete_sales_board.lineup_pool --tick "$@" 2>&1)
rc=$?
if [ -n "$OUT" ] || [ "$rc" -ne 0 ]; then
    { echo "[$(date)] exit $rc"; echo "$OUT"; } >> "$LOG_FILE"
fi
exit $rc
