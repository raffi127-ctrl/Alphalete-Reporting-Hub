#!/bin/bash
# BOX TOP-OFF for the Alphalete ORG Sales Board, on the always-on mini via
# launchd (com.alphalete.org-board-box-repull). Two passes, 06:52 and 06:58 CST,
# every day. Re-pulls ONE section — BOX — and writes nothing else.
#
# WHY THIS EXISTS (Eve 2026-08-25). The board's fill runs at order 4.95 and ends
# ~05:20, but the Tableau extract behind BOX (B2BBOXEnergyTracker /
# BoxDailyTracker) does not refresh with the prior day's final numbers until
# ~06:50-08:00. So the morning board — and the picture that goes out in Slack
# and in the review email — has shown BOX A DAY BEHIND ever since the
# 'tableau:box_daily' readiness gate came off on 2026-08-12 (see that report's
# _box_gate_note in schedule_config.json). That was the accepted trade for a
# punctual post; Carlos reads the board and reads yesterday's Box.
#
# The trade was only ever necessary for the FULL fill. Five sections plus the
# captainships take 9-14 min, which is why waiting on Box dragged the whole
# chain to 08:30-09:40 on a slow Box day. ONE section is 2-5 min, so the
# expensive work can stay at 04:50 and Box can be topped off in the few minutes
# right before the post. That is all this script is.
#
# --no-manifest IS LOAD-BEARING. This is a ONE-SECTION re-pull, not the day's
# board run, so it must not give the day's verdict. Without the flag a SUCCESS
# here calls mark_clean("org-sales-board"), which "clears any prior failure
# manifest" — a genuinely INCOMPLETE 04:50 board would flip GREEN at 06:55 and
# lose its "Retry failed only" button, hiding a real Retail JE or B2B failure
# every morning. And a FAILED Box pull would paint an otherwise-perfect board
# orange and fire a drop-org-sales-board alert. Neither verdict is this run's
# to give. (Same footgun deploy/board_catchup.sh has at 14:30.)
#
# FAIL-OPEN, ALWAYS. If Box has not published yet, the pull writes what Box has
# (which is yesterday) and this exits quietly — exactly the board we would have
# had without this script. It NEVER holds the post, never delays the review
# link, and never alerts: a morning where Box is late is a normal morning, not
# an incident. Measured 8/04-8/11 the extract was in by 06:50-07:06 every day;
# 8/12 it was still missing at 07:30. So expect this to land Box on most
# mornings and quietly no-op on the rest.
#
# WHY TWO PASSES AND NOT MORE. Each pass is one Tableau crosstab download and
# the shared session dies after ~8 of them in a morning; the two slots sit
# inside Box's observed landing window rather than spraying attempts across an
# hour where Box is not there anyway. The pgrep guard below keeps a slow 06:52
# pass from being fought by the 06:58 one.
#
# THE CLOCK THIS FEEDS (all Central, the mini's local time):
#     06:52 / 06:58  this script
#     07:05          com.alphalete.org-board-slack   (public post)
#     07:09          com.alphalete.org-board-review-post  (review link)
#     ~07:15-07:25   com.alphalete.org-board-email-review mails it on the ✅
# The post has to come AFTER this or it screenshots the board mid-write, which
# is why org_board_slack.sh waits for this process before exporting.
#
# NOT A REPLACEMENT FOR THE 14:30 CATCH-UP. deploy/board_catchup.sh still
# re-pulls Retail NL / Retail Internet / Retail JE / BOX at 14:30 and is still
# the thing that makes the closed week right before Tuesday's rollover freezes
# it (and the only one that alerts, on Mondays). This just gets Box into the
# MORNING picture when it can.
#
# SAFE / NO-CLOBBER: --sections "BOX" writes only the BOX block, label-anchored,
# on the SANDBOX 'Copy of' tab (run.py's --real guard refuses the live VA tab).
# BOX is week-pinned (BOX_SPEC.week_pin), so a re-pull returns the correct
# reporting week rather than whatever 'This Week' has rolled to; the pull never
# overwrites data with 0 or blank. Idempotent — running it twice is a no-op.
# No --with-captainships: every Total / leaderboard is a live formula that
# recalculates off these cells on its own.
#
# TIME KNOB: com.alphalete.org-board-box-repull.plist (StartCalendarInterval
# Hour/Minute, machine LOCAL time — the mini is Central).
#
# Manual test without writing:  bash deploy/org_board_box_repull.sh --dry-run
# (passes through to the module; --dry-run is appended and wins.)
#
# ORG_REPULL_SECTIONS="Spectrum" (alphalete_production/watch.py, 2026-12-30): same
# steps for other sections, when Raf types Spectrum late. That caller needs the
# real exit code (75 = another run was going, try later) and it leaves no beat:
# the beat only means "the 06:52 job ran".
set -u
cd "$(dirname "$0")/.." || exit 1
SECTIONS="${ORG_REPULL_SECTIONS:-BOX,Spectrum}"
SKIP_RC=0
[ -n "${ORG_REPULL_SECTIONS:-}" ] && SKIP_RC=75

# Overlap guard: the 06:58 pass must not fight a 06:52 one still downloading,
# and it must never collide with an orchestrator fill that is running long.
if pgrep -f "automations.org_sales_board.run" > /dev/null 2>&1; then
    echo "[$(date)] box re-pull SKIPPED — an org_sales_board run is still going"
    exit $SKIP_RC
fi
# ...and not while the All Campaigns re-fill below is still going either. That
# step inserts roster rows and re-ranks three blocks of the same tab; two of
# them at once is how a rep ends up carrying someone else's campaign.
if pgrep -f "automations.all_campaigns_board.run" > /dev/null 2>&1; then
    echo "[$(date)] box re-pull SKIPPED — an all_campaigns_board run is still going"
    exit $SKIP_RC
fi

VENV_PY=".venv/bin/python3.14"
[ -x "$VENV_PY" ] || VENV_PY=".venv/bin/python"
LOG_DIR="output/logs"
mkdir -p "$LOG_DIR"

export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export _PYTHON_DEFAULT_USE_POSIX_SPAWN=1
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

LOG_FILE="$LOG_DIR/org-board-box-repull-$(date +%Y-%m-%d-%H%M%S).log"
echo "[$(date)] BOX top-off starting (extra args: ${*:-none})" > "$LOG_FILE"

# SPECTRUM rides along since 2026-12-29 (Eve): it is read off Raf's Sales Board
# (a sheet read, no Tableau), typed by hand. 12/28 had 30 there and the board's
# morning fill had copied a 0, which is what the email showed.
"$VENV_PY" -u -m automations.org_sales_board.run \
    --step daily --skip-compare --no-manifest --sections "$SECTIONS" "$@" >> "$LOG_FILE" 2>&1
ST=$?
echo "[$(date)] BOX top-off finished exit=$ST" >> "$LOG_FILE"

# CARRY BOX INTO THE ALL CAMPAIGNS TAB (Eve 2026-08-27). The 'All Campaigns Org
# Sales Board' tab is NOT a formula view of the board — all_campaigns_board.run
# READS the board's seven campaign sections and WRITES the summed day cells. It
# runs once, at order 16, right behind the 04:50 fill — i.e. ~90 minutes BEFORE
# this top-off. So every morning that tab carried the very day-behind Box this
# script exists to fix, and nothing re-read it until 14:30; Tue-Sun not even
# then, because board_catchup.sh only re-filled it on Mondays.
#
# What it looked like: Carlos at 99 units on 2026-08-27 while the board had him
# at 60 in B2B + 44 in BOX = 104. Wednesday's Box was simply not on the tab — 0
# for all four Box reps (Roshan -25, Ryan -12, Carlos -5, Abel -2), exactly the
# 44-unit gap between the board's 2278 and the tab's 2234. Box also REVISES
# earlier days when its rolling log re-merges (Carlos's Tuesday went 21 -> 14 in
# this very pull), so a tab filled before the top-off is wrong in both
# directions, not merely a day short.
#
# This hour specifically, because the 07:25 Org Board Email renders its All
# Units section LIVE off this tab (screenshot_email.capture_all_units): without
# this the morning email shipped the pre-Box numbers every single day.
#
# --enable-rollover TOO (2026-12-15): the roll is meant to be the Tuesday 05:20
# run's job, but that run waits on org_sales_board, and when Tableau is late it
# has NOT happened by 6:52. This fill then wrote into last week's board and
# raised "day <Mon> (no column on the board)" -- 11/17, 12/8, 12/15. The roll is
# a no-op unless the board is really on the wrong week, so it is safe here.
# Re-running the fill is idempotent (it rewrites the same
# completed-day cells) and NON-FATAL to $ST — 75 is this module's ordinary
# INCOMPLETE, and a stale All Units section must never be reported as a failed
# Box pull. --apply is what makes it write; a `--dry-run` test of this script
# must not, and all_campaigns_board.run has no --dry-run flag (dry IS the
# default), so pass nothing at all in that case.
if [ "$#" -eq 0 ]; then ACB_ARGS="--apply --enable-rollover"; else ACB_ARGS=""; fi
echo "[$(date)] re-filling the All Campaigns board (${ACB_ARGS:-dry-run})" >> "$LOG_FILE"
"$VENV_PY" -u -m automations.all_campaigns_board.run $ACB_ARGS >> "$LOG_FILE" 2>&1
ACB_ST=$?
echo "[$(date)] All Campaigns re-fill finished exit=$ACB_ST" >> "$LOG_FILE"

[ -n "${ORG_REPULL_SECTIONS:-}" ] && exit $ST

# DELIBERATELY SILENT on failure. A late or empty Box is the normal case this
# script was written to tolerate, and the 07:05 post must go out either way.
# Tuesdays in particular: the just-rolled week is legitimately empty in Box
# (Box runs a day behind, so Monday is not published yet) and section_pull's
# empty_week_expected() returns {} for it. Look in this log, not at an alert.
#
# ...but "it FIRED" is not the same claim as "it worked", and only the second
# one was ever meant to be silent. A heartbeat records that this ran; the
# 10-minute watcher alerts if no beat lands by 07:15 (Megan 2026-08-26). It is
# NOT a manifest and NOT an Activity row — it says nothing about the board, so
# --no-manifest keeps meaning exactly what it means above. Best-effort and
# swallowed: the beat can never change this script's exit code.
"$VENV_PY" -m automations.shared.silent_job_watch \
    --beat org_board_box_repull --exit "$ST" >> "$LOG_FILE" 2>&1 || true

exit 0
