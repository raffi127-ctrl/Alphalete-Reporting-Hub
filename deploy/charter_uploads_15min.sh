#!/bin/bash
# Charter Uploads -- every 15 minutes on Lucy 1 via launchd
# (com.alphalete.charter-uploads). automations/charter_uploads/run.py --watch:
#
#   08:00-20:00  BG reports: read back Raf's ECO box's answers (charter_bg
#                office job) and hand it whoever is newly owed one.
#   14:00-20:00  on a cohort day: the ID email. Not in at 2pm -> ONE text to
#                "ORIENTATION CREW - Real" that it hasn't come in; in -> each
#                showed Spectrum rep's photo ID onto Charter's Government ID
#                row, "ID Uploaded" ticked on the OBCL.
#
# Megan 2026-12-07: "Lucy should look for the ID email at 2pm and then every
# 15 min until it's sent." Lucy 1, not Lucy 3: Lucy 3's OwnerVille session is
# Digi Docs', and nothing may make a Digi Docs send wait.
#
#   bash deploy/charter_uploads_15min.sh --dry-run   # preview, touch nothing
#
# Hidden browsers only (OwnerVille, CamScanner). Each tick that does nothing
# is a Sheet read and an inbox search; the hours gate below runs first so a
# night tick starts no interpreter at all.
set -u
cd "$(dirname "$0")/.." || exit 1

H=$(date +%H)
if [ "$H" -lt 8 ] || [ "$H" -gt 20 ]; then
    exit 0
fi

VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"

LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/charter-uploads-$(date +%Y-%m-%d).log"

export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export _PYTHON_DEFAULT_USE_POSIX_SPAWN=1
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

MODE="--live"
for _a in "$@"; do
    [ "$_a" = "--dry-run" ] && MODE=""
done

echo "[$(date)] charter-uploads tick (${MODE:-dry run})" >> "$LOG_FILE"
"$VENV_PY" -m automations.charter_uploads.run --watch $MODE >> "$LOG_FILE" 2>&1
rc=$?
echo "[$(date)] charter-uploads done (exit $rc)" >> "$LOG_FILE"
exit $rc
