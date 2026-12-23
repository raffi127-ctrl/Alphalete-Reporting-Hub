#!/bin/bash
# BG-check sync — reads First Advantage/Sterling emails from raffi127@gmail.com,
# updates col K "BG Status" on both D2D OBCL tabs, and posts/edits the weekly
# #rafs-office-recruiting thread as Lucy. Light: no Tableau / no AppStream / no
# browser — safe to run any time, several times a day.
# Runs on the always-on Mac mini via launchd (com.alphalete.bg-check-sync),
# 3x weekday-ish: 8:00 / 11:30 / 16:00 Central. Monday 11:30 is the must-run.
#
#   bash deploy/bg_check_sync.sh --dry-run   # no sheet writes, Slack preview only
#   bash deploy/bg_check_sync.sh             # LIVE (writes + posts) — the default
#
# Needs on the machine:
#   ~/.config/recruiting-report/gmail-app-password-raffi127  (IMAP read)
#   ~/.config/recruiting-report/oauth-token.json             (Sheets write)
#   ~/.config/recruiting-report/slack-user-token             (post as Lucy)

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
# Write the log as it goes: a run ended at the cap below used to lose every line
# Python was still holding, so the log never said which step it was stuck on.
export PYTHONUNBUFFERED=1
export PYTHONPATH="$(pwd)"

# No args = go live (writes + posts). Any args (e.g. --dry-run) pass straight through.
#
# --ov --ov-apply: also make each rep's OwnerVille profile match the name their
# Sterling check ran under. Added 2026-08-26, once five real edits had been made
# and verified by hand. It drives a browser, which is why it is spelled out here
# rather than assumed — profiles already checked are remembered and skipped, so
# only the first pass after a new hire costs any real time.
ARGS=("$@")
[ ${#ARGS[@]} -eq 0 ] && ARGS=(--post --since-days 30 --ov --ov-apply)

LOG_FILE="$LOG_DIR/bg-check-sync-$(date +%Y-%m-%d-%H%M%S).log"
echo "[$(date)] bg-check-sync starting (args: ${ARGS[*]})" > "$LOG_FILE"

# TIME CAP (2026-12-17): the 12/16 1 PM run hung after a Google Sheets "too
# many requests" wait and was still alive the next noon. launchd never starts
# a second copy of a job that is still running, so that one hung run silently
# cost the 4 PM run and all of 12/17's. A normal run takes minutes; 45 min is
# far past any real one and still well before the next fire. perl alarm =
# portable timeout (macOS ships no `timeout`); SIGALRM ends the run.
BG_SYNC_MAX_S="${BG_SYNC_MAX_S:-2700}"
perl -e 'alarm shift; exec @ARGV' "$BG_SYNC_MAX_S" \
  "$VENV_PY" -m automations.bg_check_sync.run "${ARGS[@]}" >> "$LOG_FILE" 2>&1
ST=$?
[ "$ST" -eq 142 ] && echo "[$(date)] bg-check-sync ENDED at the ${BG_SYNC_MAX_S}s cap (hung)" >> "$LOG_FILE"

echo "[$(date)] bg-check-sync finished exit=$ST" >> "$LOG_FILE"
if [ "$ST" -ne 0 ]; then
  osascript -e "display notification \"BG-check sync failed (exit $ST)\" with title \"BG Check\" sound name \"Sosumi\"" 2>/dev/null || true
fi
exit 0
