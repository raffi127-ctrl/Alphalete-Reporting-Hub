#!/bin/bash
# Hourly watch on Taylor's RingCentral line while Taylor is away (Carlos
# 2026-12-20): unanswered customer texts + missed calls -> Slack group DM to
# Carlos + Sebastian, as Lucy. RUNS ON LUCY 2 (the RingCentral creds live there).
# The 7am-10pm window and the last day (--until) are inside the module, so a
# run outside them exits at once. Read-only on RingCentral; the unread guard
# puts back any text that turned Read.
#
# TIME KNOB: StartCalendarInterval in com.alphalete.rc-watch.plist
# Stop early:  lucy rerun install_rc_watch_agent --remove
# Manual test: bash deploy/rc_watch.sh            (preview, posts nothing)
set -u
cd "$(dirname "$0")/.." || exit 1

if pgrep -f "automations.rc_contact_sync.watch" > /dev/null 2>&1; then
    echo "[$(date)] rc-watch SKIPPED — previous pass still running"
    exit 0
fi

VENV_PY=".venv/bin/python3.9"
[ -x "$VENV_PY" ] || VENV_PY=".venv/bin/python"
LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"

export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export _PYTHON_DEFAULT_USE_POSIX_SPAWN=1
export NO_COLOR=1
export PYTHONIOENCODING=utf-8
export PYTHONPATH="$(pwd)"

LOG_FILE="$LOG_DIR/rc-watch-$(date +%Y-%m-%d-%H%M%S).log"
echo "[$(date)] rc-watch starting: $*" > "$LOG_FILE"

CMD=("$VENV_PY" -u -m automations.rc_contact_sync.watch)
if [ "$#" -gt 0 ]; then
    CMD+=("$@")
fi
"${CMD[@]}" >> "$LOG_FILE" 2>&1
ST=$?
echo "[$(date)] rc-watch finished exit=$ST" >> "$LOG_FILE"
exit 0
