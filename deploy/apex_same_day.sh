#!/bin/bash
# Hourly 9am-7pm machine-local — hand the people who showed up TODAY to their
# office's own computer, which types them into Apex.
# launchd: com.alphalete.apex-same-day.
#
# Megan, 2026-12-28: "we need to just get it where they get added the same day
# they show up".
#
# WHY THE SAME DAY. The add used to run Thursday or Friday of somebody's first
# week. Anybody let go in between reached Apex already terminated in
# OwnerVille, and Apex keeps that record read-only -- maintained through
# TeleMapper, no Status buttons -- so there was no setting them Active from
# here afterwards. On the week of 12/14 that left most of a cohort stuck.
#
# OPENS NOTHING HERE. One board read and one relay job; the browser work
# happens on the office's own box (apex_week -> eco_run.run_week).
#
# RUNS AFTER THE OBCL SWEEP, which is what ticks `Showed Up` in the first
# place (com.alphalete.obcl-ov-sweep, hourly 9am-7pm). Same hours, ten past,
# so a tick is picked up within the hour it was made.
#
# MODE is the knob: "dry" logs who it WOULD hand over; "live" hands them over.
#
# LIVE since 2026-12-29 (Megan: "turn it live and catch up monday's 42 -- we
# want them added same day"). It ran dry from 12/28 and read Monday's board
# correctly -- "the board says 42 turned up on 2026-12-28" -- which is the
# proof that was wanted before it touched payroll.
#
# These are payroll records with no undo. Back to "dry" is one word, and is
# the right move the moment a run looks wrong.
#
# SUPERSEDED 2026-12-30 -- THE OFFICE BOX RUNS THIS ITSELF NOW.
# Megan: "This is only supposed to be running on Raf's eco machine." The whole
# pass (its own clock, its own board read through the relay, its own typing)
# is automations/apex_new_starts/same_day_local.py, called from the agent's
# tick in icd_alerts.office_jobs.maybe_run. Nothing has to be awake but the
# office's own computer.
#
# MODE IS "dry" AND MUST STAY THAT WAY while the box runs its own pass. The
# two keep SEPARATE records of who has been handed over -- this one in
# output/apex_new_starts/same_day.json, the box in its own config dir -- so
# both running live would add the same person twice. These are payroll
# records with no undo.
#
# Kept, not deleted: it is still the way to hand a day over from a Lucy by
# hand if an office box is down, with --live typed deliberately.
#
# Manual: bash deploy/apex_same_day.sh
MODE="dry"
set -u
cd "$(dirname "$0")/.." || exit 1
mkdir -p output/logs

VENV_PY=""
for _cand in .venv/bin/python .venv/bin/python3.9 .venv/bin/python3; do
    if [ -x "$_cand" ]; then VENV_PY="$_cand"; break; fi
done
if [ -z "$VENV_PY" ]; then
    echo "[$(date)] no venv python — cannot read the board" \
        >> output/logs/apex-same-day.skip.log
    exit 1
fi

export NO_PROXY='*'
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

# Never overlap: two passes would hand the same person over twice.
if pgrep -f "automations.apex_new_starts.same_day" > /dev/null 2>&1; then
    echo "[$(date)] apex same-day add already running — skipping" \
        >> output/logs/apex-same-day.skip.log
    exit 0
fi

ARGS=()
[ "$MODE" = "live" ] && ARGS+=(--live)

LOG_FILE="output/logs/apex-same-day-$(date +%Y-%m-%d-%H%M%S).log"
echo "[$(date)] Apex same-day add starting (mode=$MODE)" > "$LOG_FILE"
"$VENV_PY" -u -m automations.apex_new_starts.same_day \
    ${ARGS[@]+"${ARGS[@]}"} "$@" >> "$LOG_FILE" 2>&1
ST=$?
echo "[$(date)] Apex same-day add finished exit=$ST" >> "$LOG_FILE"

# Heartbeat (one overwritten row) so a pass that stops firing is noticed.
"$VENV_PY" -m automations.shared.silent_job_watch \
    --beat apex_same_day --exit "$ST" >> "$LOG_FILE" 2>&1 || true

# Hub Activity row — the heartbeat alone is invisible to the missed-run
# watcher, which reads the Activity log. [[feedback_launchd_reports_must_publish]]
# Eleven fires a day would drown the card, so: ONE success row per day; a
# FAILED row only after FAIL_STREAK bad passes in a row, then a recovery row.
FAIL_STREAK=2
_DAY="$(date +%Y-%m-%d)"
_PUB_STAMP="output/logs/.apex-same-day-published-$_DAY"
_STREAK_FILE="output/logs/.apex-same-day-failstreak-$_DAY"
_OUTAGE_FILE="output/logs/.apex-same-day-outage-$_DAY"
_publish() {   # $1 = success|failed
    "$VENV_PY" -c "from automations.day_orchestrator import hub_publish; hub_publish.publish_done('apex_same_day','New Starts → Apex (same day)','$1')" >> "$LOG_FILE" 2>&1
}
if [ "$ST" -ne 0 ]; then
    _n=$(cat "$_STREAK_FILE" 2>/dev/null || echo 0)
    case "$_n" in ''|*[!0-9]*) _n=0 ;; esac
    _n=$((_n + 1)); echo "$_n" > "$_STREAK_FILE"
    if [ "$_n" -ge "$FAIL_STREAK" ] && [ ! -f "$_OUTAGE_FILE" ]; then
        echo "[$(date)] failure streak $_n — publishing FAILED to the Hub" >> "$LOG_FILE"
        _publish failed && touch "$_OUTAGE_FILE" || true
    fi
else
    if [ -f "$_OUTAGE_FILE" ]; then
        _publish success && rm -f "$_OUTAGE_FILE" && touch "$_PUB_STAMP" || true
    elif [ ! -f "$_PUB_STAMP" ]; then
        _publish success && touch "$_PUB_STAMP" || true
    fi
    rm -f "$_STREAK_FILE"
fi

exit 0
