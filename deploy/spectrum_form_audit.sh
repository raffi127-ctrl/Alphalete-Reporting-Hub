#!/bin/bash
# Spectrum web-form audit (Raf 2026-11-28): Sales Board vs the 'Spectrum Sales'
# form, Monday -> yesterday, posted in #alphalete-sales tagging the reps who owe
# a form + Raf + Twaddle. Fired by launchd com.alphalete.spectrum-form-audit on
# LUCY 4: 07:00 (morning check) and 21:00 (night check = --night) every day.
# 04:00 (Raf 11/29) = only Raf's 'Spectrum audit' tab, no Slack post: nobody
# gets tagged at 4am, the morning post goes at 7.
# Pass --dry-run to print instead of posting.

set -u
cd "$(dirname "$0")/.." || exit 1

VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"

LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/spectrum-form-audit-$(date +%Y-%m-%d).log"

export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

ARGS="--post"
case " $* " in *" --dry-run "*) ARGS="" ;; esac
NIGHT=""
[ "$(date +%H)" -ge 18 ] && NIGHT="--night"

rc=0
if [ "$(date +%H)" -lt 6 ]; then
  echo "[$(date)] early run: tab only, no Slack post" >> "$LOG_FILE"
else
  echo "[$(date)] spectrum form audit starting $ARGS $NIGHT" >> "$LOG_FILE"
  "$VENV_PY" -m automations.spectrum_form_audit.run $ARGS $NIGHT >> "$LOG_FILE" 2>&1
  rc=$?
  echo "[$(date)] spectrum form audit done exit=$rc" >> "$LOG_FILE"
fi

# Raf's 'Spectrum audit' tab (2nd Loom 11/28): board Int / form / Tableau per
# day, last 14 days. Writes only on a real run; --dry-run just prints.
FILL=""
[ "$ARGS" = "--post" ] && FILL="--write"
echo "[$(date)] spectrum audit tab starting $FILL" >> "$LOG_FILE"
"$VENV_PY" -m automations.spectrum_form_audit.tab_fill $FILL >> "$LOG_FILE" 2>&1
echo "[$(date)] spectrum audit tab done exit=$?" >> "$LOG_FILE"
exit $rc
