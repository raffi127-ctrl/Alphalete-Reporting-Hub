#!/bin/bash
# Keep THIS office's onboarding board up to date for the CURRENT week.
# launchd: com.alphalete.icd-onboarding.
#
# THE CLOCK IS BANDED (Megan, 2026-11-24): every 15 minutes 8am-noon, every 30
# noon-3pm, hourly the rest of the day, machine-local. The agent fires on the
# band's own minutes and `--if-due` below decides -- launchd has no "every N
# minutes between these hours". One definition of the bands, in
# automations/icd_onboarding/cadence.py; both this and an office's own machine
# (icd_onboarding.eco_job) ask it.
#
# Megan, 2026-11-09: "OBCL should just always be active for that current week -
# updating every hour 6am-8pm." So it takes no arguments: the week is today's,
# and the office is whichever one this machine is enrolled for. A key typed
# into a plist is a key that goes stale the day an office is re-enrolled.
#
# SENDS NOTHING. It reads the office's own sources and writes its own board.
#
# MODE is the knob below: "dry" prints what it WOULD tick (log only); "write"
# writes.
#
# Manual: bash deploy/icd_onboarding.sh
MODE="write"
set -u
cd "$(dirname "$0")/.." || exit 1
mkdir -p output/logs

VENV_PY=""
for _cand in .venv/bin/python .venv/bin/python3.9 .venv/bin/python3; do
    if [ -x "$_cand" ] && "$_cand" -c "import patchright" >/dev/null 2>&1; then
        VENV_PY="$_cand"; break
    fi
done
if [ -z "$VENV_PY" ]; then
    echo "[$(date)] no venv python with patchright — cannot read OwnerVille" \
        >> output/logs/icd-onboarding.skip.log
    exit 1
fi

export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
export NO_PROXY='*'
export NO_COLOR=1
export PYTHONPATH="$(pwd)"

# Never overlap: two runs would drive the same OwnerVille profile, and the
# second would find it held and read nothing.
if pgrep -f "automations.icd_onboarding.run" > /dev/null 2>&1; then
    echo "[$(date)] icd_onboarding already running — skipping" \
        >> output/logs/icd-onboarding.skip.log
    exit 0
fi

ARGS=(--if-due)
# A BOX MAY BE HELD DRY ON ITS OWN. Raf's ECO machine runs the whole board as
# a shakedown before any of it writes (Megan 2026-12-06); this script also runs
# on Lucy 1, 2 and 3, whose boards are LIVE, so the knob cannot be MODE above.
# `icd_onboarding.eco_job.writes()` reads a marker in this machine's own config
# dir and answers True when there is none, so the Lucys are untouched.
MODE_WHY=""
if [ "$MODE" = "write" ] && ! "$VENV_PY" -c         'import sys; from automations.icd_onboarding import eco_job as E; sys.exit(0 if E.writes() else 1)'         >/dev/null 2>&1; then
    MODE="dry"
    MODE_WHY=" (held dry by onboarding-board.dry on this machine)"
fi
[ "$MODE" = "write" ] && ARGS+=(--write)

LOG_FILE="output/logs/icd-onboarding-$(date +%Y-%m-%d-%H%M%S).log"
echo "[$(date)] onboarding board starting (mode=$MODE$MODE_WHY)" > "$LOG_FILE"
# Hard cap (perl alarm = portable timeout; macOS ships no `timeout`). launchd
# never starts a job whose last run is still alive, so ONE hung pass silences
# this box for good: 2026-11-24 13:30 Lucy 1 hung in "sterling" and nothing ran
# for 20h. 60 min is far past a normal pass; a killed one exits 142.
RUN_CAP_S=3600
perl -e 'alarm shift; exec @ARGV' "$RUN_CAP_S" \
    "$VENV_PY" -u -m automations.icd_onboarding.run ${ARGS[@]+"${ARGS[@]}"} "$@" >> "$LOG_FILE" 2>&1
ST=$?
[ "$ST" -eq 142 ] && echo "[$(date)] KILLED at the ${RUN_CAP_S}s cap — a step hung" >> "$LOG_FILE"
echo "[$(date)] onboarding board finished exit=$ST" >> "$LOG_FILE"

# Heartbeat (one overwritten row) so a run that stops firing is noticed.
# --beat-machine, not --beat: this ONE script runs on Lucy 1, 2 and 3, each
# doing its own share of the board (run.STEPS_BY_MACHINE). On a single shared
# id, one box still beating kept the row green while the other two were not
# running at all -- which is exactly how Contact Added and BG Status sat at 0
# for days without a word (2026-11-11).
"$VENV_PY" -m automations.shared.silent_job_watch \
    --beat-machine icd_onboarding --exit "$ST" >> "$LOG_FILE" 2>&1 || true

# Hub Activity row — the heartbeat alone is invisible to the missed-run watcher
# ([[feedback_launchd_reports_must_publish]]). Fifteen fires a day would drown
# the card, so: ONE success row per day; a FAILED row only after FAIL_STREAK bad
# passes in a row, and a recovery success after that. Same shape as
# deploy/obcl_ov_sweep.sh.
FAIL_STREAK=2
_DAY="$(date +%Y-%m-%d)"
_PUB_STAMP="output/logs/.icd-onboarding-published-$_DAY"
_STREAK_FILE="output/logs/.icd-onboarding-failstreak-$_DAY"
_OUTAGE_FILE="output/logs/.icd-onboarding-outage-$_DAY"
_publish() {   # $1 = success|failed
    "$VENV_PY" -c "from automations.day_orchestrator import hub_publish; hub_publish.publish_done('icd_onboarding','ICD Onboarding Board','$1')" >> "$LOG_FILE" 2>&1
}
# A tick --if-due turned away did no work: it must not count as a clean pass.
# 2026-11-26: failure-icd_onboarding stayed open on "ran clean, but nothing can
# confirm it DELIVERED" -- an off-band no-op exited 0, published the recovery
# success, and had written no manifest (only a real --write pass does).
if [ "$ST" -eq 0 ] && grep -q "^not due yet" "$LOG_FILE" 2>/dev/null; then
    exit 0
fi
case " $* " in
  *" --dry-run "*) : ;;
  *)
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
    ;;
esac

exit 0
