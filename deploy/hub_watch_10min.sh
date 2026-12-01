#!/bin/bash
# Hub change watcher — every 10 min on the always-on Mac mini via launchd
# (com.alphalete.hub-watch). Used to email Megan on every commit (hub_push_watch)
# and every Hub card publish/edit (hub_library_watch). Both turned OFF
# 2026-12-01 at Megan's ask — this wrapper is now a no-op.
# Both run from the mini because it always has the mail app password + the Sheets
# OAuth token; a teammate's Hub might not.
#
#   bash deploy/hub_watch_10min.sh --dry-run   # build emails, don't send
#   bash deploy/hub_watch_10min.sh --init      # snapshot both, no email
#
# 24/7 (changes can land any time). Cheap: a git fetch + a Sheet read + compares;
# it only emails when something actually moved. The two watchers are independent
# — one failing (network/quota) never blocks the other, and each retries on the
# next run.

set -u
cd "$(dirname "$0")/.." || exit 1

VENV_PY=".venv/bin/python"
LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/hub-watch-$(date +%Y-%m-%d).log"

export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export _PYTHON_DEFAULT_USE_POSIX_SPAWN=1
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

FAIL=0

# BOTH emails are OFF (Megan, 2026-12-01: "stop these update emails that come
# to me when someone is making adjustments", then "turn off the card update
# emails too"). hub_push_watch and hub_library_watch stay in the repo but this
# wrapper no longer calls either — don't add them back unless she asks. The
# LaunchAgent still fires every 10 min and now does nothing.
#   "$VENV_PY" -m automations.hub_push_watch.run    "$@" >> "$LOG_FILE" 2>&1 || FAIL=1
#   "$VENV_PY" -m automations.hub_library_watch.run "$@" >> "$LOG_FILE" 2>&1 || FAIL=1

if [ "$FAIL" -ne 0 ]; then
  # A watcher hit a transient error (fetch/read/send). State is left untouched
  # so the next run retries; surface it in case it's persistent.
  echo "[$(date)] hub-watch: a watcher exited non-zero (see above)" >> "$LOG_FILE"
  osascript -e "display notification \"Hub watcher hit an error\" with title \"Hub\" sound name \"Sosumi\"" 2>/dev/null || true
fi
exit 0
