#!/bin/bash
# ICD credit-check alerts — read what the offices' laptops relayed and post it.
#
#   bash deploy/icd_alerts_poster.sh                 # PREVIEW, posts nothing
#   bash deploy/icd_alerts_poster.sh --send --watch  # what launchd runs
#
# RUNS ON A LUCY, and specifically one holding Lucy Reporting's Slack user
# token. The token is per MACHINE: from Megan's laptop the same command posts
# every alert under HER name into an ICD's channel. post.py refuses to --send
# unless auth_test() says Lucy Reporting, so a wrong box fails loudly instead
# of quietly doing the wrong thing.
#
# LUCY 1 IS THE HOME since 2026-09-22. It started on Lucy 3 -- this needs
# Sheets and Slack, no browser, and Lucy 3 is idle after ~08:30 -- but the
# poster also TEXTS boards and standings to iMessage groups, and texts sent
# from Lucy 3 reached SOME phones and not others (Colten and two of his reps
# saw nothing all afternoon while the same messages from Lucy 1 reached
# everyone). Lucy 1 is the fleet's iMessage box, so it moved. The box needs
# BOTH: Lucy Reporting's Slack user token -- confirm with
# `lucy rerun slack_whoami --machine "Lucy 1"` before arming -- and iMessage
# consent (gap_alerts.config.can_text).
#
# The record of which box runs this is schedule_config.json's
# install_icd_alerts_poster_agent note, not this comment: it was wrong here for
# a day and cost somebody a wrong answer about where a change had to land.
#
# THE HOUR GATE IS HERE as well as in Python, so an off-hours tick costs a few
# milliseconds instead of a Python start-up. It is deliberately WIDER than any
# one office's selling day: offices sit in different timezones, and a laptop
# that wakes late still has a real day to hand over. Posting late is fine;
# never posting is not.

set -u
cd "$(dirname "$0")/.." || exit 1

HOUR=$(date +%H)
HOUR=${HOUR#0}
# NO SUNDAY EXIT. It used to bail here, and that was right when this job only
# posted numbers -- but it now also announces new sign-ups, waiting approvals
# and faults, and none of those keep office hours. An office that signed up on
# a Sunday went unmentioned until Monday morning (caught 2026-09-13, on the
# first sign-up that was meant to prove the announcement worked).
#
# Nothing posts numbers today regardless: in_field_hours is False on Sunday
# for every office, and warn_quiet skips Sunday itself. The gate was belt on
# top of braces, and the belt was catching the wrong things.
[ "$HOUR" -gt 23 ] && exit 0

VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY="python3"

# MIDNIGHT TO 2:59 AM: ONLY THE LATE LINES (Samuel Acay 2026-12-05, Megan: "he
# wants it at night"). An office in config.LATE_NIGHT_OFFICES keeps reading the
# finished day until its 2am re-read; this texts its group what moved, every
# 5 minutes, and nothing else runs at night. 2:59 CT covers an Eastern
# office's 2am FINAL (1:02 CT) with room, and stays clear of the 3-5am batch.
if [ "$HOUR" -lt 8 ]; then
  [ "$HOUR" -gt 2 ] && exit 0
  MIN=$(date +%M)
  [ $(( 10#$MIN % 5 )) -ne 0 ] && exit 0
  LATE_ARGS=""
  case " $* " in *" --send "*) LATE_ARGS="--send" ;; esac
  mkdir -p output/logs
  export NO_PROXY='*' NO_COLOR=1 PYTHONPATH="$(pwd)"
  "$VENV_PY" -m automations.icd_alerts.late_lines $LATE_ARGS \
    >> "output/logs/icd-late-lines-$(date +%Y-%m-%d).log" 2>&1
  exit 0
fi

LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"

# PULL ONCE A DAY, on the first tick inside the window.
#
# This machine ran a whole afternoon on code that had been fixed and pushed
# hours earlier (2026-09-12): the fix existed, the runner did not have it, and
# the only thing that moved it across was somebody remembering to type
# `lucy update --machine "<this box>"`. A report nobody has to remember to deploy
# is the whole point of this thing being on a schedule.
#
# ONCE A DAY, NOT EVERY TICK. This wrapper fires every minute; pulling that
# often would be pointless traffic and would keep swapping code under a run
# that is already going. The first tick of the day is the quiet moment --
# offices are not selling yet at 08:00.
#
# Same flags and same best-effort stance as deploy/day_orchestrator.sh, which
# has pulled before every batch for months: --ff-only never merges and never
# forces, --autostash parks local edits and puts them back, and a failure is
# swallowed so a network blip can never stop an office's alerts.
PULL_STAMP="$LOG_DIR/.pulled-$(date +%Y-%m-%d)"
if [ -d .git ] && [ ! -f "$PULL_STAMP" ]; then
  touch "$PULL_STAMP"          # BEFORE the pull: a hanging fetch must not
                               # make every later tick retry it.
  git pull --ff-only --autostash --quiet origin main 2>/dev/null || true
fi

mkdir -p "$LOG_DIR"

# AND THE HUB'S CADENCE CACHE, once a day, on its own stamp.
#
# The Hub card reads each office's destinations and cadences out of
# output/.icd_relay_schedule.json, never live -- a Sheets round trip at Hub
# import hung every card in the app (2026-09-12). Until now the only thing that
# wrote that file was `icd_alerts.approve`, so a cadence changed any other way
# left the Hub quoting the old number at an owner indefinitely. Cyrus went 15 ->
# 30 on 2026-09-26 and the card would not have noticed.
#
# HERE, because this box already reads exactly those approved columns every tick
# and this file is gitignored, so it cannot travel with a pull -- it has to be
# rebuilt on whatever machine serves the Hub. Own stamp rather than riding the
# pull's: a day the pull is skipped is not a day the cadences should go stale.
# Best-effort and silent; an office's alerts must never wait on a Hub card.
SCHED_STAMP="$LOG_DIR/.sched-cache-$(date +%Y-%m-%d)"
if [ ! -f "$SCHED_STAMP" ]; then
  touch "$SCHED_STAMP"
  "$VENV_PY" -m automations.icd_alerts.schedule_cache --refresh \
    >> "$LOG_DIR/icd-schedule-cache.log" 2>&1 || true
fi
LOG_FILE="$LOG_DIR/icd-alerts-poster-$(date +%Y-%m-%d).log"

export NO_PROXY='*'
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

# WHERE THIS TICK STARTS in the day's log. The publish decision below greps
# only what THIS tick wrote: grepping the whole file meant that after the
# day's first alert every later tick matched and published (2026-09-14).
START_BYTES=0
[ -f "$LOG_FILE" ] && START_BYTES=$(wc -c < "$LOG_FILE")

echo "[$(date)] poster starting (args: ${*:-none})" >> "$LOG_FILE"
t0=$(date +%s)
"$VENV_PY" -m automations.icd_alerts.post "$@" >> "$LOG_FILE" 2>&1
# GRAB $? FIRST. A $(date) in the same echo runs before $? is expanded and
# command substitution RESETS it, so this would log the status of `date`
# (always 0) and a crashed run would read green.
rc=$?
t1=$(date +%s)

# The knocks boards and LUCY'S HOURLY CALL-OUTS (Carlos 2026-09-26), each a
# SEPARATE run so a credit-check failure never costs an office its board, nor
# the reverse. --watch belongs only to the alerts leg, so it is dropped.
#
# DETACHED, NOT IN LINE (Eveliz, 2026-10-26): the next tick -- and so the next
# sale alert -- cannot start until this script exits, and these two made a
# pass take up to 4+ minutes on a busy afternoon. deploy/icd_alerts_side_legs.sh
# runs them in their own session (launchd kills the job's process group on
# exit, so a plain `&` would die with the tick), one copy at a time behind
# SIDE_LOCK; a lock older than 20 minutes is a crashed run and is cleared.
KNOCK_ARGS=""
case " $* " in *" --send "*) KNOCK_ARGS="--send" ;; esac
SIDE_LOCK="$LOG_DIR/.icd-alerts-side.lock"
find "$SIDE_LOCK" -maxdepth 0 -mmin +20 -exec rmdir {} \; 2>/dev/null
if mkdir "$SIDE_LOCK" 2>/dev/null; then
  "$VENV_PY" -c "import subprocess, sys; subprocess.Popen(sys.argv[1:], start_new_session=True, stdin=subprocess.DEVNULL, stdout=open(sys.argv[4], 'a'), stderr=subprocess.STDOUT)" \
    /bin/bash deploy/icd_alerts_side_legs.sh "$VENV_PY" "$LOG_FILE" "$SIDE_LOCK" $KNOCK_ARGS \
    >> "$LOG_FILE" 2>&1 || rmdir "$SIDE_LOCK"
fi

echo "[$(date)] poster done (exit $rc, alerts $((t1 - t0))s)" >> "$LOG_FILE"

# Report to the Hub so the card's pill reflects a REAL run -- the orchestrator
# never sees a standalone LaunchAgent, and without this a clean run and a
# silent miss are indistinguishable.
#
# NOT ON EVERY TICK. This fires ~900 times a day and publishing each one would
# bury Hub Activity in rows saying "nothing happened", which is how the one row
# that matters stops being visible. Publish when the run actually DID something
# (posted an alert, or warned that an office went quiet) and whenever it
# failed. A preview never publishes: marking the card as ran is what a preview
# must not do.
#
# A CLEAN TICK RIGHT AFTER A FAILED ONE ALWAYS PUBLISHES, even if it posted
# nothing: that tick is the news that it is fixed, and without it the ticket
# the failure opened waits for the next alert to happen (FAIL_STAMP).
#
# THE MANIFEST IS THE DELIVERY PROOF. hub_publish only closes a ticket when
# delivery_check can see one, and this report has no `verify` -- so a clean
# tick with no manifest left failure-icd_alerts_poster open all evening
# (2026-09-14). Written BEFORE publish_done, because that is where the close is
# decided. alert=False on the failed one: publish_done already alerts.
#
# ONE MISSED MINUTE IS NOT AN ALERT (2026-12-31). tick_fails says when a
# failure is real: 3 in a row, 10 minutes, or the 10th of the day. Exit 10 =
# a blip; anything else alerts, a crash of the check included.
FAIL_STAMP="$LOG_DIR/.icd-alerts-poster-failed"
BLIP=0
if [ "$rc" -eq 0 ]; then
  rm -f "$LOG_DIR/.icd-tick-fails-alerts"
else
  "$VENV_PY" -m automations.icd_alerts.tick_fails "$LOG_DIR" alerts >> "$LOG_FILE" 2>&1
  [ $? -ne 10 ] || BLIP=1
fi
case " $* " in
  *" --send "*)
    if [ "$rc" -ne 0 ] && [ "$BLIP" -eq 1 ]; then
      _PUB=""
    elif [ "$rc" -ne 0 ]; then
      _PUB=failed
    elif tail -c +$((START_BYTES + 1)) "$LOG_FILE" 2>/dev/null | grep -q "credit check line(s) ->\|^QUIET:"; then
      _PUB=success
    elif [ -f "$FAIL_STAMP" ]; then
      _PUB=success
    else
      _PUB=""
    fi
    if [ "$_PUB" = "failed" ]; then
      touch "$FAIL_STAMP"
      "$VENV_PY" -c "from automations.shared.run_manifest import write_manifest; write_manifest('icd_alerts_poster', failed=['poster tick exit $rc'], alert=False)" >> "$LOG_FILE" 2>&1 || true
      "$VENV_PY" -c "from automations.day_orchestrator import hub_publish; hub_publish.publish_done('icd_alerts_poster','ICD Credit-Check Alerts','failed')" >> "$LOG_FILE" 2>&1 || true
    elif [ "$_PUB" = "success" ]; then
      # THE HUB UPDATE MUST NEVER HOLD UP THE NEXT ALERT (Eveliz, 2026-10-26).
      # publish_done reads Hub Activity and checks the failure ticket, which
      # takes minutes, and launchd will not start the next tick until this one
      # exits. On a busy afternoon nearly every tick posts, so the offices got
      # one pass every 9-14 minutes instead of every minute: Heylen's sale
      # reached #south-shore-b2b-sales 16 minutes late. So it runs DETACHED, in
      # its own session (launchd kills the job's process group on exit, so a
      # plain `&` would die with the tick), and only one at a time -- a busy
      # afternoon must not stack a publish per minute. A lock older than 15
      # minutes is a crashed publish and is cleared. A failed tick above stays
      # in line: it is rare, and its alert must not be skipped.
      PUB_LOCK="$LOG_DIR/.icd-alerts-publish.lock"
      find "$PUB_LOCK" -maxdepth 0 -mmin +15 -exec rmdir {} \; 2>/dev/null
      if mkdir "$PUB_LOCK" 2>/dev/null; then
        rm -f "$FAIL_STAMP"
        "$VENV_PY" -c "import subprocess, sys; subprocess.Popen(sys.argv[1:], start_new_session=True, stdin=subprocess.DEVNULL, stdout=open(sys.argv[-1], 'a'), stderr=subprocess.STDOUT)" \
          /bin/bash -c '
            "$1" -c "from automations.shared.run_manifest import write_manifest; write_manifest(\"icd_alerts_poster\", note=\"poster tick exit 0\", alert=False)" || true
            "$1" -c "from automations.day_orchestrator import hub_publish; hub_publish.publish_done(\"icd_alerts_poster\",\"ICD Credit-Check Alerts\",\"success\")" || true
            rmdir "$2"
          ' _ "$VENV_PY" "$PUB_LOCK" "$LOG_FILE" >> "$LOG_FILE" 2>&1 || rmdir "$PUB_LOCK"
      fi
    fi
    ;;
esac

exit $rc
