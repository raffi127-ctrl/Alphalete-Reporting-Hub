#!/bin/bash
# Ad Sales Board — the Source Report week by week (pull + names), refreshed
# ONCE DAILY at 07:50 (Carlos 2026-10-20: "lets have the 17 org offices update
# only once a day and mine update every 30 mins"; every-2h 07:50-21:50 before
# that, from 2026-08-27). The 07:50 anchor is kept because it lands after
# applicant_tracker's 6:45 morning import puts yesterday's names in. Carlos's
# own office (11580) stays fresh through deploy/ad_sales_board_carlos.sh — a
# separate 30-minute agent pulling just that office (+ today's partial day).
#
# Rewrites ONLY the current + previous ad-week (Wed→Tue) per office; older
# weeks on 'Ad Sales Data' stay frozen. On Wednesdays it also flips the visible
# tab's week picker to the week that just finished.
#
# TIME KNOB: edit StartCalendarInterval in
#   deploy/com.alphalete.ad-sales-board.plist
# then re-install:
#   python -m automations.day_orchestrator.install_agent ad-sales-board
#
# Manual dry test (pulls everything, writes nothing):
#   bash deploy/ad_sales_board.sh --dry-run
set -u
cd "$(dirname "$0")/.." || exit 1

# ---- SELF-UPDATE FROM GITHUB ------------------------------------------------
# Same rule as applicant_push.sh and day_orchestrator.sh: GitHub is the deploy
# channel that always works. The Mini Control queue is a single-threaded poller
# and can sit blocked for hours behind one long report, so a job that now runs
# every two hours must not depend on it to pick up a fix. Best-effort and
# --ff-only: a failed pull leaves yesterday's code running rather than skipping
# the refresh.
if [ -d .git ]; then
  # perl alarm = portable timeout (macOS ships no `timeout`). On 2026-09-03 a
  # hung pull here ate the 7:50 and 9:50 ticks BEFORE the log line below, so
  # the schedule died with no trace — a self-update must never outlive 60s.
  perl -e 'alarm 60; exec @ARGV' git pull --ff-only --autostash --quiet origin main 2>/dev/null || true
fi
# -----------------------------------------------------------------------------

VENV_PY=".venv/bin/python3.14"
[ -x "$VENV_PY" ] || VENV_PY=".venv/bin/python"
LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/ad_sales_board_$(date +%Y%m%d).log"

# Overlap guard: 28 offices x 2 weeks can run ~25 min, and two passes at once
# fight for the AppStream session and overwrite each other's sheet write.
#
# WAIT, DON'T SKIP (Megan 2026-12-31). This used to exit 0 the moment another
# pass was running. Carlos's one-office lane starts at :05 and :35, the 1pm
# chain reaches this step around 13:09, so the 1pm refresh was skipped on 12/30
# and 12/31 and the chain still reported clean over a board nobody refreshed.
# Giving up is now exit 75, never 0, so the chain names this step as failed.
# 25 min + a normal ~31 min run stays inside the chain's 60 min step cap.
# After the self-update on purpose: the start follows the last check at once,
# so a :05 / :35 tick has no gap to slip into.
WAIT_MAX_S=${AD_SALES_WAIT_MAX_S:-1500}
WAIT_STEP_S=${AD_SALES_WAIT_STEP_S:-5}
WAITED=0
while pgrep -f "automations.ad_sales_board.run" > /dev/null 2>&1; do
    if [ "$WAITED" -ge "$WAIT_MAX_S" ]; then
        echo "[$(date)] ad-sales-board GAVE UP — another pass still running after ${WAITED}s" | tee -a "$LOG"
        exit 75
    fi
    [ "$WAITED" -eq 0 ] && echo "[$(date)] ad-sales-board WAITING — another pass is running" | tee -a "$LOG"
    sleep "$WAIT_STEP_S"
    WAITED=$((WAITED + WAIT_STEP_S))
done

echo "[$(date)] ad-sales-board START $*" >> "$LOG"
# --weeks 5: funnel stages lag applies — trainings book 1-2+ weeks after the
# apply, so a 2-week horizon froze most Trn/NS numbers at zero (Carlos
# 2026-10-29: October showed 63 trainings booked on the monthly report, ~5 on
# the weekly board). Five weeks keeps a month of funnel columns live; the
# shrink guard still protects pull totals, and an explicit --weeks on a
# manual rerun overrides this (argparse: last flag wins).
"$VENV_PY" -m automations.ad_sales_board.run --weeks 5 "$@" >> "$LOG" 2>&1
rc=$?
echo "[$(date)] ad-sales-board END rc=$rc" >> "$LOG"

# ---- SCI PASS (captainship split, Carlos 2026-10-02) ------------------------
# Second run against the SCI Recruiting Dashboard with the 15 captainship-only
# owners as its org (deploy/sci-roster.json). The sheet id rides the same env
# the indeed report uses — ad_sales_board borrows its sheet module. Sequential
# on purpose — one AppStream session at a time; exit OR'd so a failed SCI pass
# is visible.
SCI_SSID="1aWWdtMtv1ivZa8fv10cbEzJJUNrO7h9YA8fVvfiRqlg"
echo "[$(date)] ad-sales-board SCI START $*" >> "$LOG"
INDEED_SOURCE_SPREADSHEET_ID="$SCI_SSID" \
    RECRUITING_ROSTER_JSON="$(pwd)/deploy/sci-roster.json" \
    "$VENV_PY" -m automations.ad_sales_board.run --weeks 5 "$@" >> "$LOG" 2>&1
rc_sci=$?
echo "[$(date)] ad-sales-board SCI END rc=$rc_sci" >> "$LOG"
[ $rc -eq 0 ] && rc=$rc_sci
exit $rc
