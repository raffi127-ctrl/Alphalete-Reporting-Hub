#!/bin/bash
# Headshot processing tick — reads replies to the Monday "Headshot Submissions"
# threads (this week + last week) in #11280-alphalete-marketing-inc-rafael-
# hidalgo, turns each photo+name reply into a white-background headshot, and
# posts it back in the thread as Lucy. State in ~/.config/headshots/ makes
# every reply process exactly once; a reply with no name gets asked ONCE.
# Runs on the always-on Mac mini via launchd (com.alphalete.headshots-tick),
# every 10 minutes. Quiet no-op when there's no thread or nothing new.
#
#   bash deploy/headshots_tick.sh --dry-run   # previews only, posts nothing
#   bash deploy/headshots_tick.sh             # LIVE — the default
#
# Needs on the machine: Lucy Slack user token + `rembg`/`onnxruntime` in the
# venv (lucy pip_install rembg / onnxruntime). First processing run downloads
# the u2net_human_seg model (~170 MB) to ~/.u2net/ once.
set -u
cd "$(dirname "$0")/.." || exit 1

# LIVE since 2026-08-24 with the Monday post. Re-hold = flip to 0, push,
# `lucy update --machine "Lucy 3"`.
HEADSHOTS_LIVE="${HEADSHOTS_LIVE:-1}"
if [ "$HEADSHOTS_LIVE" != "1" ]; then
    exit 0
fi

VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"
LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"

export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export _PYTHON_DEFAULT_USE_POSIX_SPAWN=1
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

LOG_FILE="$LOG_DIR/headshots-tick-$(date +%Y-%m-%d).log"
# HARD CAP: 20 min (2026-12-01). A healthy tick takes a few minutes; run.py
# already calls a lock held 20+ min hung (_STALE_LOCK_SECONDS), but only the
# NEXT tick acts on that -- so a stuck run kept Lucy 3's one ownerville
# session for 38-42 min twice on 11/30, and the knocks fill, /knocks, the
# knock boards and Rep Knock Threads all skipped behind it. The cap ends it
# on time. perl alarm = portable timeout (macOS ships no `timeout`); exit 142
# is SIGALRM.
HEADSHOTS_CAP_S="${HEADSHOTS_CAP_S:-1200}"
perl -e 'alarm shift; exec @ARGV' "$HEADSHOTS_CAP_S" \
    "$VENV_PY" -u -m automations.headshots.run "$@" >> "$LOG_FILE" 2>&1
ST=$?
[ $ST -eq 142 ] && echo "[$(date)] headshots tick hit its ${HEADSHOTS_CAP_S}s cap -- ended so it lets go of ownerville" >> "$LOG_FILE"
[ $ST -ne 0 ] && echo "[$(date)] headshots tick exit=$ST" >> "$LOG_FILE"
exit $ST
