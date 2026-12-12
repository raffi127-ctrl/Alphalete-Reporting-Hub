#!/bin/bash
# Ad Sales Board — CARLOS FAST LANE: office 11580 only, every 30 minutes
# 07:05-21:35 (Carlos 2026-10-20: "lets have the 17 org offices update only
# once a day and mine update every 30 mins"). The full-org pass is
# com.alphalete.ad-sales-board, once daily at 07:50; this agent keeps ONE
# office fresh in between without re-pulling the other 27.
#
#   --office 11580   pull only Carlos Hidalgo's office. run.py's freeze rule
#                    ("rewrite only the (manager, week) pairs this run pulled")
#                    carries every other office's stored rows through untouched.
#   --today          also pull TODAY's partial day report, so the in-progress
#                    day's AC..AI cell shows live numbers instead of staying
#                    blank; each pass replaces it, and the next day's normal
#                    yesterday-pull writes the final count.
#   --weeks 3        keep the two prior weeks' funnel columns refreshing too
#                    (trainings book late; the daily full pass goes 5 back)
#   --no-activity    skip the hub activity row — ~30 runs/day would drown the
#                    activity log. Failure alerts still post, incident-threaded.
#
# NO SCI pass here: captainship refreshes once a day with the main agent.
#
# TIME KNOB: edit StartCalendarInterval in
#   deploy/com.alphalete.ad-sales-board-carlos.plist
# then re-install:
#   lucy rerun install_ad_sales_board_carlos_agent  (machine: Lucy 2)
#
# Manual dry test (pulls, writes nothing):
#   bash deploy/ad_sales_board_carlos.sh --dry-run
set -u
cd "$(dirname "$0")/.." || exit 1

# Overlap guard — same pattern (and same pattern string) as ad_sales_board.sh,
# so this also catches the daily full-org pass and its SCI pass: while either
# is running this tick just exits, and the next one is 30 minutes away. Two
# ad_sales_board runs at once would fight for the AppStream session AND
# last-writer-wins each other's full-range sheet write.
if pgrep -f "automations.ad_sales_board.run" > /dev/null 2>&1; then
    echo "[$(date)] ad-sales-board-carlos SKIPPED — another ad_sales_board pass is running"
    exit 0
fi

# ---- SELF-UPDATE FROM GITHUB ------------------------------------------------
# Same rule as ad_sales_board.sh: GitHub is the deploy channel that always
# works; best-effort, --ff-only, and never longer than 60s (perl alarm —
# macOS ships no `timeout`).
if [ -d .git ]; then
  perl -e 'alarm 60; exec @ARGV' git pull --ff-only --autostash --quiet origin main 2>/dev/null || true
fi
# -----------------------------------------------------------------------------

VENV_PY=".venv/bin/python3.14"
[ -x "$VENV_PY" ] || VENV_PY=".venv/bin/python"
LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/ad_sales_board_carlos_$(date +%Y%m%d).log"

echo "[$(date)] ad-sales-board-carlos START $*" >> "$LOG"
"$VENV_PY" -m automations.ad_sales_board.run \
    --office 11580 --weeks 3 --today --no-activity "$@" >> "$LOG" 2>&1
rc=$?
echo "[$(date)] ad-sales-board-carlos END rc=$rc" >> "$LOG"

# ---- APPLICANTS THAT NEVER REACH APPLICANTSTREAM (Carlos 2026-12-01) ---------
# Straight after the board pass, so it reads the pull that pass just refreshed
# -- and BEFORE the since-live funnel, which can spend 20 minutes on a refresh
# (12/1: 13:08-13:29, and failed). An open ad with applicants on Indeed and
# none in ApplicantStream gets ONE group message from Lucy to Carlos and Maddie
# Buck (once a day while broken, once when it clears). Four sheet reads, no
# browser. A --dry-run of this script prints and sends nothing.
case " $* " in *" --dry-run "*) WATCH="" ;; *) WATCH="--send" ;; esac
echo "[$(date)] intake watch START" >> "$LOG"
"$VENV_PY" -m automations.ad_ledger.intake_watch $WATCH >> "$LOG" 2>&1
echo "[$(date)] intake watch END rc=$?" >> "$LOG"
# -----------------------------------------------------------------------------

# ---- VERIZON SECOND ROUNDS -> NICOLAS'S CALENDAR, the evening pass (Carlos 2026-12-06) ----
# "every single day at 8 pm, I want you to go through Carlos's applicant stream
# and then look at the interviews that were conducted for Verizon and add them
# in for the day." Once a day, on the first tick from 8:00 PM (20:05; a pass
# that failed is tried again at 20:35, 21:05, 21:35). Before the since-live
# funnel, which can hold a tick for 20 minutes.
# LIVE since 2026-12-11 (Carlos: "do it with the reporting logins ... everything
# needs to be updated daily on Nico's end"): the day's Verizon second rounds
# go on Nicolas's calendar (office 23536) as the reporting login, people hired
# a day or more later are brought on board the night their start shows up,
# and the last week's training Yes / No are copied over. The dummy walk of
# 12/11 went through every step with nothing sent. Set NIGHTLY_ARGS="" to go
# back to plan-only ('AS Nightly Plan' tab). A --dry-run of this script skips it.
NIGHTLY_ARGS="--nightly-live"
NIGHTLY_STAMP="output/second_round_report/verizon_nightly_$(date +%Y%m%d).done"
case " $* " in *" --dry-run "*) : ;; *)
  if [ "$(date +%H)" -ge 20 ] && [ ! -f "$NIGHTLY_STAMP" ]; then
    mkdir -p output/second_round_report
    echo "[$(date)] verizon nightly START ${NIGHTLY_ARGS:-(plan only)}" >> "$LOG"
    OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES NO_COLOR=1 \
      "$VENV_PY" -m automations.second_round_report.run --verizon-nightly $NIGHTLY_ARGS >> "$LOG" 2>&1
    nrc=$?
    [ "$nrc" -eq 0 ] && touch "$NIGHTLY_STAMP"
    echo "[$(date)] verizon nightly END rc=$nrc" >> "$LOG"
  fi
  # MONDAYS, the same pass through the day too (Carlos 2026-12-11): "On Monday
  # ... that's the day that the majority of the new starts are scheduled. So I
  # want it reflecting on there fast ... check every 30 minutes specifically
  # from 10:30 until 4 p.m. And then check every hour until 8 p.m."
  # One run a slot: half-hour slots 10:30-15:30, hourly 16:00-19:00 (the ticks
  # 10:35, 11:05 ... 15:35, 16:05, 17:05, 18:05, 19:05); 8 PM is the pass above.
  # Same run, same stops: people already entered are left alone, so each pass
  # only picks up what changed on Carlos's calendar since the last one.
  HM=$((10#$(date +%H%M)))
  if [ "$(date +%u)" = "1" ] && [ "$HM" -ge 1030 ] && [ "$HM" -lt 2000 ]; then
    if [ "$HM" -lt 1600 ]; then SLOT=$(printf "%02d%02d" $((HM / 100)) $(( HM % 100 < 30 ? 0 : 30 )))
    else SLOT=$(printf "%02d00" $((HM / 100))); fi
    MONDAY_STAMP="output/second_round_report/verizon_monday_$(date +%Y%m%d)_${SLOT}.done"
    if [ ! -f "$MONDAY_STAMP" ]; then
      mkdir -p output/second_round_report
      echo "[$(date)] verizon monday pass ${SLOT} START ${NIGHTLY_ARGS:-(plan only)}" >> "$LOG"
      OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES NO_COLOR=1 \
        "$VENV_PY" -m automations.second_round_report.run --verizon-nightly $NIGHTLY_ARGS >> "$LOG" 2>&1
      mrc=$?
      [ "$mrc" -eq 0 ] && touch "$MONDAY_STAMP"
      echo "[$(date)] verizon monday pass ${SLOT} END rc=$mrc" >> "$LOG"
    fi
  fi ;;
esac
# -----------------------------------------------------------------------------

# ---- SINCE-LIVE FUNNEL (Carlos 2026-10-30; gate reworked 2026-11-02) --------
# One Source Report window per ad family [first posting -> today+28], so
# cross-week funnel events (bookings, trainings, brought-on-board) stop
# vanishing from the board's since-live columns. EVERY tick calls it; the
# module exits in one sheet read (no browser) while 'SL Funnel' is under 5
# hours old. The first cut gated here on the wall clock (07/13h, minute<30)
# measured AFTER the main pass — one slow pass or skipped tick lost the day's
# shot with no retry, and the feed sat frozen 10/30->11/02. A failed attempt
# now self-heals 30 minutes later. Manual: lucy rerun since_live_funnel
# (machine: Lucy 2) — the rerun passes no flag, so it never skips.
echo "[$(date)] since-live funnel START" >> "$LOG"
"$VENV_PY" -m automations.ad_sales_board.since_live --max-age-hours 5 >> "$LOG" 2>&1
echo "[$(date)] since-live funnel END rc=$?" >> "$LOG"
# -----------------------------------------------------------------------------

exit $rc
