"""Which of these does a HUMAN have to open, and which is Lucy already handling?

WHY THIS EXISTS (Megan 2026-08-26)
----------------------------------
#claudecorrections-and-requests is now a clean list — one thread per problem,
✅ when it's fixed. What it still doesn't say is the only thing Megan and Eve
actually need off it in the morning: *which of these is mine?*

Everything in that channel already survived the orchestrator's automatic repair
(MAX_RUN_RETRIES=3 whole-report, MAX_AUTO_RETRIES=2 on just the failed parts,
a 90s flake retry, circle-backs every ~25 min to the noon backstop). So the list
mixes two completely different things that look identical while scrolling:

  * a report that is mid-retry and will very likely fix itself by 9am, and
  * a report whose Tableau view was DELETED, where re-running is not a fix and
    every retry is just noise until somebody changes code.

Megan: "put some type of emoji on the ones that Eve and I need to look at
personally so we know which ones to go to first." That is this module. It reads
every OPEN incident, decides which of three states it is in, and puts exactly
ONE reaction on the parent so the answer is visible from the channel list
without opening anything:

    :red_circle:           NEEDS YOU — re-running will not fix this one.
    :pending:              Lucy is on it. Nothing for you to do yet.
    :large_purple_circle:  Waiting on a source that hasn't landed.

IT ONLY SORTS. IT NEVER FIXES.
------------------------------
This module has no write access to anything but reactions, one thread line, and
the marker text on a parent that is ALREADY resolved (see close_stranded below:
it re-badges "open" to "resolved" on posts that already carry the ✅, and can do
nothing to a post that doesn't). It does not edit code, does not re-run reports,
does not post to any other channel. That is deliberate and it is the whole reason it was safe to build:
these reports publish as Lucy to ~11 Slack channels and to owner iMessage
chats, so an unattended thing that "fixes" a report and re-publishes it doesn't
fail quietly — it puts wrong numbers in front of owners under Megan's name. The
retry loop that DOES re-run things is bounded and lives in the orchestrator,
where it has always been. Triage is the read-only layer on top.

THE LINE IT POSTS IS THREE FACTS, IN PLAIN WORDS (Megan 2026-08-26: "the
responses need to be very simple and very clear about what is going on and stop
with all the fluff and confusion"). Every line this module writes answers, in
this order and nothing else:

    what is wrong · who has it · what you do

No emoji in the text (the reactions are the emoji layer — Megan 2026-08-18), no
mechanism footers, no hedging, no restating the report's own error. If a fact
doesn't change what the reader does next, it does not go in the line.

ONE LINE PER STATE CHANGE, NOT PER PASS. The line is posted when an incident
ENTERS a state and never again while it stays there, so a problem sitting open
for three days costs the thread three lines at most, not one per triage run.
State lives in output/state/incident_triage.json, keyed by incident key.

IT ALSO FINISHES STRANDED MARKERS (Megan 2026-08-26). chat.update only touches
your OWN posts, so an incident opened by Lucy and fixed from a laptop keeps its
reply and its ✅ while the marker edit is refused — the thread is closed and the
parent says `open` forever. Triage has always DETECTED that state (it has to, or
it would grade a fixed post and put a red circle on it) and only ever counted
it. Now it closes what Lucy owns and names the rest. Bookkeeping only: nothing
here decides a post is resolved, it just records a resolution that already
happened.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from automations.shared import incident_thread as inc

REPO_ROOT = Path(__file__).resolve().parents[2]
STATE_PATH = REPO_ROOT / "output" / "state" / "incident_triage.json"

# ---------------------------------------------------------------- buckets ----

NEEDS_YOU = "needs_you"
LUCY = "lucy"
WAITING = "waiting"

# One reaction per post, ever — _apply() strips the other two, or a post ends up
# wearing two answers. The constant itself lives in incident_thread beside the
# other two so incident_sweep can clear it without importing this module.
NEEDS_YOU_REACTION = inc.NEEDS_HUMAN_REACTION
BUCKET_REACTION = {
    NEEDS_YOU: NEEDS_YOU_REACTION,
    LUCY: inc.WORKING_REACTION,          # :pending:
    WAITING: inc.WAITING_REACTION,       # :large_purple_circle:
}
_ALL_REACTIONS = tuple(BUCKET_REACTION.values())

# ------------------------------------------------------------- signatures ----
#
# Matched against the lowercased tail of the report's own orchestrator log. Order
# matters: CODE_CHANGE is asked FIRST, because several of these also emit a
# generic timeout on the way down and would otherwise read as transient.
#
# Each entry is (pattern, plain-English reason). The reason is written for
# somebody who does not read tracebacks — it says what BROKE, not what the
# exception was called.

_CODE_CHANGE: Sequence[Tuple[str, str]] = (
    # THE 2ND-ROUND SAFETY BRAKE (2026-12-14). The evening contacts pass exits 1
    # when it holds an office's removals, and its log is full of OwnerVille
    # lookups that say "TimeoutError" -- so the 12/13 thread read "It timed
    # out" about a pass that finished in 35 minutes. Re-running holds the same
    # office again; the fix is a release by hand (--release-brake).
    ("removals held this pass",
     "The safety brake held an office's removals (too many people at once). "
     "Re-running holds it again; the office is released by hand."),
    ("this office's removals are on hold",
     "The safety brake held an office's removals (too many people at once). "
     "Re-running holds it again; the office is released by hand."),
    # Slack refusing OUR request for a reason in our own setup. Listed first so
    # a stray "503"/"timed out" elsewhere in the tail can't outrank it.
    # 2026-11-08: the Sunday knock run died on 'channel_not_found' (a room held
    # on Megan's user id) and the thread said "The source was briefly down" --
    # i.e. wait, when the fix was ours to make.
    ("'channel_not_found'",
     "Slack can't find the channel it posts to — the room it's set up for is "
     "wrong or gone."),
    ("'not_in_channel'",
     "Lucy isn't a member of the Slack channel it posts to."),
    ("'is_archived'",
     "The Slack channel it posts to was archived."),
    ("'invalid_auth'",
     "The Slack login it uses is no longer valid."),
    ("'token_revoked'",
     "The Slack login it uses was revoked."),
    ("'account_inactive'",
     "The Slack account it posts as was deactivated."),
    ("'missing_scope'",
     "The Slack login it uses isn't allowed to do this."),
    ("view not found",
     "The Tableau view this pulls from is gone or was renamed."),
    ("no such view",
     "The Tableau view this pulls from is gone or was renamed."),
    ("worksheet not found",
     "The Tableau worksheet this pulls from is gone or was renamed."),
    ("custom view",
     "The saved Tableau view it uses was deleted."),
    ("label not found",
     "The sheet changed — a row label it looks for is not there any more."),
    ("could not find column",
     "The sheet changed — a column it looks for is not there any more."),
    ("no sunday column",
     "The week columns in the sheet don't match what it expects."),
    ("worksheetnotfound",
     "That tab is missing from the workbook."),
    ("keyerror",
     "The data came back in a different shape than the code expects."),
    ("attributeerror",
     "The page or file changed shape — the code hit an error."),
    ("indexerror",
     "The data came back shorter than the code expects."),
    ("no such element",
     "The web page changed — a button or field it clicks is gone."),
    ("selector",
     "The web page changed — something it clicks is not where it was."),
    ("403",
     "This machine is not allowed into that source any more."),
    ("permission denied",
     "This machine is not allowed into that source any more."),
    ("404",
     "The page or file it downloads is gone."),
    # Not a code change, but the same answer: re-running changes nothing until
    # a PERSON does something. slack_skool_email refuses to mail last week's
    # new starts when the newest D2D OBCL tab isn't dated today (run.py
    # _wrong_week). 2026-10-12 it did exactly that — newest tab was 10.5 — and
    # triage said "the reason isn't in the log" with the reason sitting in it.
    ("this week's lineup hasn't been built yet",
     "There's no D2D OBCL tab for this week, so nothing was sent. No new "
     "starts this week? Nothing to do. If there are, build the tab and re-run "
     "it from its Hub card."),
)

# A re-run genuinely IS the fix for these, and the orchestrator is already doing
# it. Nothing here should ever wear the red circle before the backstop.
_TRANSIENT: Sequence[Tuple[str, str]] = (
    ("appstream session expired", "The ApplicantStream login timed out."),
    ("no live token", "The ApplicantStream login timed out."),
    ("0 rqst token", "The ApplicantStream login timed out."),
    ("turnstile", "The Ownerville login went stale."),
    ("ownerville session is stale", "The Ownerville login went stale."),
    ("invalid_grant", "A Google login token expired."),
    ("token has been expired", "A Google login token expired."),
    ("refresherror", "A Google login token expired."),
    ("timed out", "It timed out."),
    ("timeout", "It timed out."),
    ("connection reset", "The connection dropped."),
    ("connectionerror", "The connection dropped."),
    ("read timed out", "The connection dropped."),
    ("429", "The source rate-limited us."),
    ("quota exceeded", "The source rate-limited us."),
    ("temporarily unavailable", "The source was briefly down."),
    # 502/503 by their HTTP wording only, never the bare digits (same rule as
    # 500 below): a Sunday knock log is full of office numbers and epoch
    # timestamps, and a bare "503" there called our own crash a source blip
    # (2026-11-08).
    ("[502]", "The source was briefly down."),
    ("[503]", "The source was briefly down."),
    ("502:", "The source was briefly down."),
    ("503:", "The source was briefly down."),
    ("httperror 502", "The source was briefly down."),
    ("httperror 503", "The source was briefly down."),
    ("502 server error", "The source was briefly down."),
    ("503 server error", "The source was briefly down."),
    ("status 502", "The source was briefly down."),
    ("status 503", "The source was briefly down."),
    ("status code 502", "The source was briefly down."),
    ("status code 503", "The source was briefly down."),
    ("bad gateway", "The source was briefly down."),
    ("service unavailable", "The source was briefly down."),
    ("currently unavailable", "The source was briefly down."),
    # Google's APIs answer a routine blip with 500 "Internal error encountered"
    # (Sheets and Slack both), and 500 was the one of the three not listed —
    # so it fell past every signature to the no-signature branch and got told
    # "the reason isn't in the log" with the reason quoted in the post above.
    # Bracketed/suffixed rather than bare: a naked "500" matches 1500, 4500 and
    # any timestamp that happens to contain it.
    ("[500]", "The source was briefly down."),
    ("500:", "The source was briefly down."),
    ("internal error encountered", "The source was briefly down."),
    ("internal server error", "The source was briefly down."),
)

# The source simply hasn't landed yet. Not a failure at all before the backstop.
_WAITING_ON: Sequence[Tuple[str, str]] = (
    ("waiting on", "The data it needs hasn't been posted yet."),
    ("not ready", "The data it needs hasn't been posted yet."),
    ("no board posted", "Nobody has posted today's board yet."),
    ("source not ready", "The data it needs hasn't been posted yet."),
    ("no new emails", "No email has come in for it yet."),
    ("nothing to do", "There was nothing for it to do today."),
    # The ORCHESTRATOR'S OWN wording for a deliberate hold (run.py: exit 75 ->
    # "ran, held with a note"), not the bare word. `held` alone matched three
    # unrelated things that all print it in normal output — a lock that "has
    # held" a profile, tableau_patchright's "the profile was held by an ORPHAN
    # Chrome" (the case that most needs a person), and, on 2026-08-27, the
    # recruiter-retention fill's routine success line "same week (counts held)".
    # Any of those painted a real failure purple and told the channel there was
    # nothing to do. Match the phrase the hold path actually writes.
    ("ran, held with a note",
     "It ran, but held back one part it wasn't sure about."),
)

# INCIDENTS THAT ARE NOTICES, NOT WORK (Megan 2026-08-26). A `drop-tableau-stale-`
# key is not a broken report — it is an upstream Tableau feed serving older data
# than it should. Its own alert says so in as many words: "the report that pulled
# it ran and sent normally: nothing dropped, nothing to re-run … If the view looks
# right, the feed behind it is genuinely behind and there is nothing on our side
# to change. Do not re-run … that id is the SOURCE, not a report."
#
# It nonetheless sat open for days (nothing on our side can close it), so the age
# rule below would have painted it red — telling two people that a working report
# needs a code fix, and sending them to open a thread whose own text says there
# is nothing to do. That is the precise way a red circle stops being believed, so
# this check runs BEFORE the age rule rather than after it.
# SPLIT ON WHETHER ANYTHING ALREADY SHIPPED (Megan 2026-09-15). The rule above
# was right about the CAUSE and wrong about the CONSEQUENCE. "The report that
# pulled it ran and sent normally" is true of the process and false of the
# output: the report did send — it sent STALE NUMBERS. On 2026-09-15 the Box
# feed sat at 9/12 while box_order_log posted `THIS 9.14-9.20 paid=0` to two of
# Carlos's channels, the Box tracker went to 13 channels, and the tracker text
# reached 36 people across two iMessage groups. This thread said "Nothing to
# do." Carlos caught it himself at 9:04am, which is the one review path that is
# supposed to be a backstop, not the primary detector.
#
# The feed catching up does NOT repair what already went out — only a re-send
# does, and a re-send is a person's call. So the verdict now turns on one
# question the state file can already answer: has a report pulled off this
# source today?
#   · nobody has yet  -> genuinely nothing to do. WAITING, as before.
#   · somebody has    -> what they delivered is as old as the data was, and
#                        someone has to decide whether to re-send it.
# The 2026-08-26 intent is preserved exactly where it applies: a stale feed
# nothing has consumed still never goes red and never sits in NEEDS_YOU.
_TABLEAU_DOWN_LINE = ("*Nothing to do.* Tableau isn't loading. This closes when "
                      "it does, and any report still missing is listed then.")
_NO_ACTION_PREFIXES = ("drop-tableau-stale-",)
_NO_ACTION_LINE = ("*Nothing to do.* An upstream Tableau feed is serving older "
                   "data than it should, and nothing has been built on it yet. "
                   "It clears when the feed catches up.")
_STALE_HELD_LINE = (
    "*Nothing to do.* An upstream Tableau feed is serving older data than it "
    "should. {reports} pulled it and HELD its post instead of sending old "
    "numbers, so nothing went out and there is nothing to re-send. It posts on "
    "its own once the feed catches up.")
_STALE_ALREADY_SENT_LINE = (
    "*Needs one of you.* An upstream Tableau feed served older data than it "
    "should — and {reports} already ran off it, so what went out carries the "
    "old numbers. The feed catching up does NOT fix what was already "
    "delivered; only re-sending does. Check what those reports posted or "
    "texted today and re-send the ones that matter.")
# A PINNED-FILTER NOTICE SHIPPED NOTHING (2026-09-16, again 09-17). The same
# `drop-tableau-stale-…-filters` key also carries box_order_log's "could not
# confirm the view is unpinned" alert (state kind `unconfirmed-filter`). Its
# "hit by:" list names reports that ABORTED before exporting — window._hook
# raises unless ALPHALETE_BOX_ALLOW_UNCONFIRMED is set — so the re-send line
# above told people to re-send something that never went out, under a parent
# post that says "nothing was sent". It still needs a person: the saved view has
# to be opened and fixed, and re-running alone repeats the same abort.
_PINNED_FILTER_LINE = (
    "*Needs one of you.* The pull stopped before exporting because the view's "
    "ID filters could not be confirmed as (All) — so nothing went out and "
    "there is nothing to re-send. Someone has to open the saved view, check "
    "the date range has rows and both ID filters read (All), save it, then "
    "re-run {reports}.")

# INCIDENTS THAT ARE FINDINGS, NOT FAILURES (Megan 2026-09-02). A `finding-` key
# means the run did its WHOLE job and is reporting what it noticed on the board —
# vantura_board_audit's stalled trainees, the cancel-rate's unfilled ICDs.
# notify.py already posts these correctly ("the run itself was fine … nothing to
# re-run and nothing is missing"), and then the generic branches below
# contradicted it inside its own thread: "It failed and the reason isn't in the
# log" (6), "It did not finish" (4). Both are false, and they sat directly under
# a post that had just said the opposite — which teaches people that the triage
# line is noise.
#
# It IS a person's, so NEEDS_YOU stays right; only the sentence was wrong. Like
# the notices above this runs BEFORE the age rule, because a finding also stays
# open for days by its nature: nothing re-runs it, and a re-run would not clear
# it — the audit only ever detects, it never edits the board.
_EXPECTED_MISS_LINE = (
    "*Nothing to do.* The report ran and posted — what is missing is expected: "
    "a terminated ICD, an OwnerVille access request that hasn't been granted "
    "yet, or an owner with no Sheet tab. Re-running will not change it; it "
    "fills itself on the next run once the access lands.")

# HELD ON A BEHIND ORDER LOG, NOT FAILED (2026-09-29). office_metrics.runner
# labels a section that shared/order_log_hold.py held (Tableau's D2D Order Log
# not caught up -> no understated numbers, exit 75) as
# "❌  Order Log  (⏳ HELD — Order Log data behind …)". Nothing here matched it,
# so joseph_metrics' held Order Log + Cancels went "the reason isn't in the
# log", then "Needs one of you … Re-running will not fix it" at noon — for a
# run that did exactly what it should and posts itself once Tableau catches up.
# Only when EVERY ❌ line is such a hold: one real failure next to a hold is
# still a failure. Before the age rule, like the other notices — a feed can
# stay behind past midnight, and the tableau-stale incident owns that alarm.
_ORDER_LOG_HELD = "⏳ held — order log data behind"

_ORDER_LOG_HELD_LINE = (
    "*Nothing to do.* Tableau's Order Log hasn't caught up, so these sections "
    "were held instead of posting short numbers. They post on their own on a "
    "later run once Tableau has the data.")


def _only_order_log_holds(tail: str) -> bool:
    missed = [l for l in (tail or "").splitlines() if "❌" in l]
    return bool(missed) and all(_ORDER_LOG_HELD in l for l in missed)

# THE ALERT ALREADY SAID A PERSON HAS TO DO IT (2026-09-24). Some incidents
# are not a guess at all: the producer knows the fix is somebody signing in or
# ticking a box, and stamps `needs-human` on its own marker (see
# incident_thread._MARK_RE). Triage's job on those is to agree, loudly, and
# not to send the reader anywhere the thread has not already sent them.
#
# It has to run BEFORE everything, including the age rule. Not for the bucket
# — the age rule reaches NEEDS_YOU too — but for the WORDING and the DAY it
# arrives: "Open since yesterday" is a fact about the clock, and what this
# reader needs on the first morning is that no clock changes this one.
#
# What went wrong without it: `blueink_session`, opened 07:46 on Lucy 2, was
# graded here at 08:15 with no local log to read and came out LUCY — "*Lucy
# has this.* … She re-runs it about every 25 minutes until noon. Nothing for
# you to do unless it is still here after that." Nothing was re-running it,
# nothing could: the account is Google SSO and no code in this repo types a
# password. The line sat directly under a reply saying "it needs a human",
# which is both the contradiction this module keeps getting patched for and,
# here, a week of new starts with no packet if anyone believed it.
#
# No re-run command in the line, deliberately: for these there ISN'T one, and
# the steps are already in the thread the reader is standing in.
_NEEDS_HUMAN_LINE = ("*Needs one of you.* No re-run fixes this one — somebody "
                     "has to do it at the machine. The steps are in this "
                     "thread.")

_FINDING_PREFIXES = ("finding-",)
_FINDING_LINE = ("*Needs one of you.* The run itself was fine — this is what it "
                 "FOUND, and it is fixed on the board, not in the code. "
                 "Re-running will not clear it: the audit only detects, it never "
                 "edits. What it found is listed in this thread.")

# A BLANK THAT IS THE RIGHT ANSWER (2026-09-19). captainship-cancel-rate's
# `unfilled_icd` finding posts "ran fine — every tab filled … Not a break and
# nothing to re-run", and _FINDING_LINE then put a red circle on it and said
# "*Needs one of you.* … it is fixed on the board". There is nothing on the
# board to fix: an owner with no sales left in the window has no rate, and the
# report's own remediation says a person only looks if the SAME ICD stays blank
# for several days. So that is the rule here — nothing to do until the incident
# has been open BLANK_ICD_DAYS days, then it is a person's.
# Recognised by the manifest kind when this machine has it, and by report id
# when it doesn't (triage grades other machines' incidents too).
_BLANK_OK_KINDS = ("unfilled_icd",)
_BLANK_OK_REPORTS = ("captainship-cancel-rate", "captainship_cancel_rate")
BLANK_ICD_DAYS = 3
_BLANK_OK_LINE = ("*Nothing to do.* Every tab filled; the ICDs named here just "
                  "have no sales left in that window, so a blank is the right "
                  "answer. Only worth a look if the same ICD is still blank "
                  "after {} days.".format(BLANK_ICD_DAYS))
_BLANK_STUCK_LINE = ("*Needs one of you.* The same ICDs have been blank since "
                     "{opened}. Check they're still on the Captain's Bonus "
                     "Teams filter in the Metrics view, or add an alias if they "
                     "were renamed. Re-running will not change it.")


def _blank_is_ok(rid: str) -> bool:
    if rid in _BLANK_OK_REPORTS:
        return True
    try:
        from automations.shared import run_manifest
        m = run_manifest.read_manifest(rid) or {}
        return m.get("kind") in _BLANK_OK_KINDS
    except Exception:  # noqa: BLE001 — no manifest here = the ordinary finding path
        return False


# After this hour a "waiting on the source" is no longer waiting, it is a
# no-show — the orchestrator has stopped retrying and it is a person's problem.
BACKSTOP_HOUR = 12

# An incident that has been open across a DAY boundary has already had a full
# morning of automatic retries thrown at it and lost. Whatever it is, the loop
# is not going to solve it on day two.
STALE_DAYS = 1

# Same day, but it has already failed again after its automatic retries — the
# retry budget for the morning is spent (MAX_RUN_RETRIES=3 in the orchestrator).
SPENT_REPEATS = 3


# ------------------------------------------------------------------ state ----

def _load_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text())
    except Exception:  # noqa: BLE001 — a lost state file costs one repeated line
        return {}


def _save_state(st: dict) -> None:
    try:
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        STATE_PATH.write_text(json.dumps(st, indent=2, sort_keys=True))
    except Exception as e:  # noqa: BLE001
        print("  - couldn't save triage state ({}: {})".format(
            type(e).__name__, str(e)[:60]))


# ------------------------------------------------------------- inspection ----

def report_id(key: str) -> str:
    """`failure-b2b_metrics` -> `b2b_metrics`. Unprefixed keys pass through."""
    for p in ("failure-", "drop-", "standalone-", "finding-"):
        if key.startswith(p):
            return key[len(p):]
    return key


def _log_tail(rid: str, day: dt.date, n: int = 80) -> str:
    """Lowercased tail of that report's orchestrator log for `day`, or "".

    Same file the failure alert reads (output/logs/orch-<date>-<id>.log), so a
    verdict here and the reason in the alert can never disagree about the facts.

    TRIED UNDER BOTH SPELLINGS OF THE ID (Megan 2026-09-12). The log is named
    after the SCHEDULE key (`orch-<date>-alphalete_production.log`, run.py:
    `f"orch-{target}-{r.report_id}.log"` where report_id is the config key), but
    a `drop-` incident key carries the DASHED MANIFEST id — section_drop_alert
    says so itself: "this side has the dashed manifest id, notify.py the
    underscore registry one". So `drop-alphalete-production` looked for a file
    that has never existed under that name, read "" for the tail, missed every
    signature, and fell to branch (6): "It failed and the reason isn't in the
    log." It was in the log. It was even in the post directly above the line —
    `daily_production_el: APIError: [500]` — which is how a triage line teaches
    people to stop reading triage lines. Worse, _CODE_CHANGE could never fire
    for a dropped section either: a deleted Tableau view sat in :pending: until
    noon instead of going red at 4am.
    """
    for name in _log_id_spellings(rid):
        p = REPO_ROOT / "output" / "logs" / f"orch-{day.isoformat()}-{name}.log"
        try:
            return "\n".join(
                p.read_text(errors="replace").splitlines()[-n:]).lower()
        except Exception:  # noqa: BLE001 — absent under this spelling; try next
            continue
    # A report on its OWN LaunchAgent never goes through the orchestrator, so it
    # has no orch- file — its wrapper writes `<dashed-id>-<date>[-HHMMSS].log`
    # (deploy/bg_check_sync.sh: bg-check-sync-2026-10-01-100003.log). Without
    # this, bg_check_sync's 2026-10-01 Sheets 429 — sitting in that file —
    # came out as "there's no log for it on this machine". Newest run wins.
    logs = REPO_ROOT / "output" / "logs"
    for name in _log_id_spellings(rid):
        stem = name.replace("_", "-")
        try:
            found = sorted(logs.glob(f"{stem}-{day.isoformat()}*.log"),
                           key=lambda f: f.stat().st_mtime)
            if found:
                return "\n".join(found[-1].read_text(errors="replace")
                                 .splitlines()[-n:]).lower()
        except Exception:  # noqa: BLE001 — unreadable; try next spelling
            continue
    return ""  # no log under any spelling — caller decides what that means


def _log_id_spellings(rid: str) -> Tuple[str, ...]:
    """`rid` first, then the schedule key it resolves to. Order matters only in
    the freak case where both files exist; the incident's own id wins then."""
    resolved = schedule_key(rid)
    return (rid,) if not resolved or resolved == rid else (rid, resolved)


# THE TWO AUTOMATIC PATHS, READ FROM schedule_config RATHER THAN ASSUMED.
#
# Both the :pending: line and the :large_purple_circle: line promise the reader
# that something will pick the report up on its own. For most of the schedule
# that is simply not true, and saying it costs a whole morning of fill:
#
#   * a failed run is re-attempted ONLY when `source_type == "tableau"`
#     (day_orchestrator/run.py: `if r.source_type == "tableau" and
#     rs.attempts < MAX_RUN_RETRIES`). An appstream/sheets/email report that
#     fails is TERMINAL on attempt one — nothing re-runs it, ever.
#   * a report held before it ran is re-checked every pass, but only if it has
#     a readiness probe to re-check, i.e. a non-empty `data_sources`.
#
# With neither, "Lucy runs it automatically when it lands" is a false all-clear:
# the day just ends with the tab unfilled. Found 2026-08-27 on
# recruiter_retention_daily (source_type appstream, data_sources []), which the
# channel told two people to ignore at 10:15.
_CFG_PATH = REPO_ROOT / "automations" / "day_orchestrator" / "schedule_config.json"
_CFG_CACHE: Optional[dict] = None


def _reports() -> dict:
    global _CFG_CACHE
    if _CFG_CACHE is None:
        try:
            _CFG_CACHE = json.loads(
                _CFG_PATH.read_text(encoding="utf-8")).get("reports") or {}
        except Exception:  # noqa: BLE001 — unreadable config: claim nothing
            _CFG_CACHE = {}
    return _CFG_CACHE


# THE INCIDENT'S ID AND THE SCHEDULE'S ID ARE NOT THE SAME STRING.
#
# schedule_config is keyed with underscores (`alphalete_production`); a `drop-`
# key carries the dashed manifest id (`alphalete-production`). A raw
# `_reports().get(rid)` therefore MISSED ON EVERY `drop-` INCIDENT, took the
# unknown-id branch below, and answered "yes, something re-runs this" for all
# 409 reports — 275 of which nothing re-runs. That is the exact false all-clear
# _if_it_reruns was built to stop (recruiter_retention_daily, 2026-08-27); it
# just never fired for the half of the channel that arrives as a dropped
# section. Resolve through the same canon + alias map incident_thread uses to
# decide which thread a report's alerts share, so the two layers can't disagree
# about which report an id names.
#
# The EXACT spelling always wins; the alias map is only consulted when the id is
# not a registered report at all (a manifest-only or per-owner id), so a variant
# that IS in the schedule is never resolved up to its base.
#
# Memoised against the identity of the reports dict, not unconditionally:
# _reports() is itself cached in prod, so this builds once — but a caller (or a
# test) that swaps the config in must not keep answering out of the old index.
_KEY_INDEX: Tuple[int, Dict[str, str]] = (0, {})

# THREADS FILED UNDER A CUSTOM KEY, and the report each one belongs to.
#
# Some producers open one thread per KIND of problem with a key of their own
# (incident_thread.candidate_keys lists them). Those keys canon to nothing in the
# schedule, so reruns_itself took the unknown-id branch and promised a retry.
# 2026-10-08: `applicant-tracker-gaps` (3 of 16 offices missed at 4:49am) got
# "Lucy has this … re-runs it about every 25 minutes until noon". Nothing did —
# applicant_sync is appstream with no probe, and a 'partial' run isn't even a
# failure the loop could retry — and Megan found it still open three hours on.
#
# Value: (schedule key, the `lucy rerun` instruction that actually fixes it). The
# second part exists because the bare key would hand people a command that
# errors (applicant_sync REQUIRES the phase).
_CUSTOM_KEYS: Dict[str, Tuple[str, str]] = {
    "applicant-tracker-gaps": (
        "applicant_sync",
        "`lucy rerun applicant_sync morning --office <id>` for each office "
        "above (add `--skip-call-list` if its Call List already landed)"),
}

# REPORTS ON THEIR OWN LAUNCHAGENT THAT AREN'T IN THE SCHEDULE AT ALL.
#
# A shell wrapper can publish a run (hub_publish) without a schedule_config
# entry, so its `failure-` key took the unknown-id branch and promised a retry.
# 2026-10-10: the 1am recruiting_chain failed on one Indeed office and got
# "Lucy has this … re-runs it about every 25 minutes until noon". Nothing re-ran
# it — the orchestrator's loop only retries schedule entries, and the chain's
# next pass is the 1pm refresh. So an unscheduled `failure-` id now answers
# "nothing re-runs it" UNLESS it is listed here as firing again on its own
# through the morning (checked against the plists 2026-10-10).
_UNSCHEDULED_RERUNS = frozenset({
    "bg_check_sync",   # com.alphalete.bg-check-sync: every hour 08:00-21:00
    "headshots",       # com.alphalete.headshots-tick: every 5 minutes
})

# …and what to tell people for the ones that don't. `lucy rerun <id>` would
# error on these (registry.resolve_report knows only schedule keys), so the
# line points at the card's own re-run button unless a better route is named.
_UNSCHEDULED_FIX: Dict[str, str] = {
    "recruiting_chain": (
        "Nothing re-runs it before 1 PM. The 1 PM refresh redoes Indeed + Ad "
        "Sales only — if Funnel Board is the step that failed, re-run it from "
        "the Funnel Board card."),
}


def schedule_key(rid: str) -> Optional[str]:
    """The schedule_config key `rid` names, whatever spelling it arrives in, or
    None when it names nothing in the schedule (a source, a manifest-only id)."""
    global _KEY_INDEX
    if rid in _CUSTOM_KEYS:
        return _CUSTOM_KEYS[rid][0]
    reports = _reports()
    if _KEY_INDEX[0] != id(reports):
        _KEY_INDEX = (id(reports), {inc._canon(k): k for k in reports})
    idx = _KEY_INDEX[1]
    c = inc._canon(rid)
    return idx.get(c) or idx.get(inc._root(c))


def _failed_for_good_today(rid: str, day: Optional[dt.date]) -> bool:
    """Has the orchestrator already closed `rid` as FAILED today?

    Its tableau retry is MID-PASS only: up to MAX_RUN_RETRIES for a flake,
    MAX_TIMEOUT_RETRIES (2) for a timeout kill, then terminal FAILED and the
    loop never comes back. Read straight from output/day_state/<date>.json —
    the orchestrator's own record — so this can't drift from run.py's caps.
    Unreadable/absent state answers False (keep the old, optimistic verdict)."""
    from automations.day_orchestrator import state as day_state
    try:
        raw = json.loads(day_state._state_path(
            (day or dt.date.today()).isoformat()).read_text())
    except Exception:  # noqa: BLE001 — no state on this machine today
        return False
    rs = (raw.get("reports") or {}).get(schedule_key(rid) or rid) or {}
    return rs.get("status") == day_state.FAILED


def reruns_itself(rid: str, *, partial: bool = False,
                  held: bool = True, failed: bool = False,
                  day: Optional[dt.date] = None) -> bool:
    """Will anything re-run `rid` today without a person asking?

    `partial` is the `drop-` case — the report ran and MISSED a part, so it is
    INCOMPLETE rather than FAILED, and a third automatic path opens:
    `_retry_incomplete_parts` presses the Hub's "retry failed only" button for
    any manifest-verified report (twice, after everything else has run). That
    one never touches a terminal FAILED report, which is why it is not credited
    to a `failure-` key.

    Unknown ids (a `drop-` key naming a source, a manifest id) answer True: this
    only ever DOWNGRADES a promise, and inventing work for an id we can't even
    find in the schedule is the more expensive mistake.

    EXCEPT a `failure-` key (`failed`): that id DID close a run of its own, so it
    is a report — one on its own LaunchAgent, which the orchestrator's loop never
    retries. See _UNSCHEDULED_RERUNS.
    """
    r = _reports().get(schedule_key(rid) or rid)
    if not isinstance(r, dict):
        if failed:
            return inc._canon(rid) in {inc._canon(x)
                                       for x in _UNSCHEDULED_RERUNS}
        return True
    if r.get("source_type") == "tableau":
        # 2026-10-10: new_owners_scan timed out 2x by 07:24, the orchestrator
        # logged "not retrying again", and at 08:15 the thread still said
        # "Lucy has this … re-runs it about every 25 minutes until noon".
        # Tableau's retry is mid-pass; once FAILED, nothing comes back for it.
        return not (failed and _failed_for_good_today(rid, day))
    # `data_sources` is a readiness probe: it re-checks a report HELD before it
    # ran. It does nothing for one that RAN and errored — that is terminal
    # FAILED on attempt one unless it is tableau. org_active_headcount_email
    # (source_type api, two slack: probes) died on a Drive 502 on 2026-10-06
    # and this said "Lucy has this … re-runs it every 25 minutes"; nothing did,
    # and the ticket sat on :pending: all morning. `held` is False for that case.
    if held and r.get("data_sources"):
        return True
    # A REPORT WITH ITS OWN LAUNCHAGENT re-runs itself, and nothing above can
    # see that. The two signals here describe the orchestrator's retry loop, so
    # a report that lives on its own agent — `weekdays []`, its real cadence in
    # a plist — reads as "nobody will touch this", and the thread told the room
    # "Nothing re-runs it on its own" while com.alphalete.new-start-thread-replies
    # was re-running it every 30 minutes (2026-09-20 08:15; the queue tab shows
    # that agent's own `rerun new_start_thread_replies` land at 10:30:07 and
    # exit 0). That line asks a person for work that is already happening, which
    # is the same false alarm as a watcher guessing a cadence it was never told.
    #
    # Declared, not inferred: the plist lives on a machine this code can't read,
    # and the prose in `_note` is not a contract. `own_agent` names the label,
    # the same way standalone_weekdays names the days.
    if r.get("own_agent"):
        return True
    return partial and (r.get("verify") or {}).get("type") == "manifest"


def _stale_state(key: str, day: dt.date) -> dict:
    """Today's tableau_freshness state for a `drop-tableau-stale-` key, or {}."""
    for prefix in _NO_ACTION_PREFIXES:
        if key.startswith(prefix):
            slug = key[len(prefix):]
            break
    else:
        return {}
    try:
        from automations.shared import tableau_freshness as _tf
        path = _tf.STATE_DIR / "{}-{}.json".format(slug, day.isoformat())
        state = json.loads(path.read_text())
    except Exception:  # noqa: BLE001 — triage must never raise on a bad read
        return {}
    return state if isinstance(state, dict) else {}


def _stale_hit_reports(key: str, day: dt.date) -> list:
    """Which reports already PULLED off a stale source today, newest state wins.

    `tableau_freshness` records this as it goes: each report that hits a source
    running behind appends itself to that day's state file, which is the same
    list the alert prints as "hit by: …". An empty list means the freshness
    check noticed the lag before anything consumed it — the one case where the
    notice really is nothing to do.

    Best-effort on purpose. This decides WORDING, so a missing or unreadable
    state file must degrade to the quiet verdict, never raise inside triage.

    Minus anything that HELD (2026-10-28): box_order_log pulled the stale Box
    feed, refused to post on its own gate, and still counted here as "already
    sent". A report that held delivered nothing, so there is nothing to re-send.
    """
    st = _stale_state(key, day)
    held = {str(r) for r in st.get("held") or [] if r}
    return sorted(str(r) for r in st.get("reports") or [] if r and r not in held)


def _stale_held_reports(key: str, day: dt.date) -> list:
    """Reports that pulled a stale source today and then held their post."""
    return sorted(str(r) for r in _stale_state(key, day).get("held") or [] if r)


def _match(tail: str, table: Sequence[Tuple[str, str]]) -> Optional[str]:
    for pat, reason in table:
        if pat in tail:
            return reason
    return None


class Verdict:
    """What one incident is, in the two words the channel needs."""

    __slots__ = ("key", "bucket", "reason", "ts", "line")

    def __init__(self, key: str, bucket: str, reason: str, ts: str = "",
                 line: str = ""):
        self.key, self.bucket, self.reason, self.ts = key, bucket, reason, ts
        # An explicit line, for the cases where the bucket's stock wording would
        # promise something untrue (see _NO_ACTION_PREFIXES).
        self.line = line

    def __repr__(self) -> str:  # pragma: no cover — debugging only
        return f"<{self.key} {self.bucket}: {self.reason}>"


def _expected_miss_text(client, channel: str, key: str, ts: str,
                        day: dt.date) -> str:
    """The thread's own text, for a dropped section whose log is not HERE.

    Only `drop-` incidents can carry an expected miss (section_drop_alert's
    owner_expected / icd_expected kinds), and only when this machine has no
    log saying so is the thread worth a Slack call. Lowercased; "" on any
    trouble -- a lookup that breaks triage is worse than the old guess."""
    if not key.startswith("drop-") or not ts or client is None:
        return ""
    if "expected, no action" in _log_tail(report_id(key), day):
        return ""
    try:
        resp = client.conversations_replies(channel=channel, ts=ts, limit=5)
        msgs = resp.get("messages") or []
        return "\n".join(str(m.get("text") or "") for m in msgs).lower()
    except Exception:  # noqa: BLE001
        return ""


def _comes_round_again(key: str, rid: str) -> bool:
    """A report with its own all-day agent. Three misses in a day is rule 3's."""
    r = _reports().get(schedule_key(rid) or rid)
    return (key.startswith("failure-") and isinstance(r, dict)
            and bool(r.get("own_agent")))


def classify(key: str, *, day: Optional[dt.date] = None,
             opened: str = "", repeats: int = 0,
             now_hour: Optional[int] = None,
             needs_human: bool = False,
             post_text: str = "") -> Verdict:
    """Sort one open incident into NEEDS_YOU / LUCY / WAITING.

    The order of the questions is the whole design, and it is biased: an
    incident lands in NEEDS_YOU only when the automatic path is provably out of
    road. Guessing "needs a human" too eagerly sends Megan and Eve to open a
    thread that would have closed itself by 9am, and a red circle that turns out
    to be nothing is exactly how people learn to stop trusting the red circle.
    """
    day = day or dt.date.today()
    now_hour = now_hour if now_hour is not None else dt.datetime.now().hour
    rid = report_id(key)
    tail = _log_tail(rid, day)

    # 0) The alert said so itself. Nothing this module can read outranks the
    #    producer on whether a re-run is even a route to the fix.
    if needs_human:
        return Verdict(key, NEEDS_YOU,
                       "It needs a person at the machine; no re-run does it.",
                       line=_NEEDS_HUMAN_LINE)

    # 0) The one "Tableau is down" post (shared/tableau_outage). It closes
    #     itself; no log, no age and no noon cut-off says more than that.
    if key == "tableau-outage":
        return Verdict(key, WAITING, "Tableau is down.",
                       line=_TABLEAU_DOWN_LINE)

    # 0a) Notices, not work. Must precede the age rule — these stay open for days
    #    by their nature, and nothing on our side can close them.
    if key.startswith(_NO_ACTION_PREFIXES):
        hits = _stale_hit_reports(key, day)
        if _stale_state(key, day).get("kind") == "unconfirmed-filter":
            return Verdict(
                key, NEEDS_YOU,
                "A pinned-filter check aborted the pull; nothing was sent.",
                line=_PINNED_FILTER_LINE.format(reports=", ".join(
                    "`{}`".format(h) for h in hits) or "the report"))
        if hits:
            return Verdict(
                key, NEEDS_YOU,
                "A feed ran behind and {} already sent off it.".format(
                    ", ".join(hits)),
                line=_STALE_ALREADY_SENT_LINE.format(
                    reports=", ".join("`{}`".format(h) for h in hits)))
        held = _stale_held_reports(key, day)
        if held:
            return Verdict(key, WAITING,
                           "A feed ran behind; {} held instead of posting.".format(
                               ", ".join(held)),
                           line=_STALE_HELD_LINE.format(reports=", ".join(
                               "`{}`".format(h) for h in held)))
        return Verdict(key, WAITING,
                       "An upstream Tableau feed is running behind.",
                       line=_NO_ACTION_LINE)

    # 0b) Findings, not failures. Must also precede the age rule: it stays open
    #     until a person corrects the board, and no re-run can close it.
    if key.startswith(_FINDING_PREFIXES) and _blank_is_ok(rid):
        age = inc._days_open(opened, day) if opened else 0
        if age >= BLANK_ICD_DAYS:
            return Verdict(key, NEEDS_YOU,
                           "The same ICDs have stayed blank for days.",
                           line=_BLANK_STUCK_LINE.format(opened=opened))
        return Verdict(key, WAITING,
                       "It ran fine; the blank ICDs have no sales in the window.",
                       line=_BLANK_OK_LINE)
    if key.startswith(_FINDING_PREFIXES):
        return Verdict(key, NEEDS_YOU,
                       "The run was fine; it found something to fix on the board.",
                       line=_FINDING_LINE)

    # 0c) An EXPECTED miss — the run finished and delivered; the parts it could
    #     not do are ones nothing on our side can do today (Megan 2026-09-05).
    #     daily_rep_breakdown's own manifest says it in as many words:
    #
    #       1 owner(s) still missing after retry sweep: expected, no action —
    #       terminated / pending access / no tab (Kim Rodriguez …)
    #
    #     and then this module posted "It did not finish. Still not fixed after
    #     the noon cut-off. Re-running will not fix it." directly underneath —
    #     about a report that ran 04:58-06:27, posted, and filled every owner
    #     but one whose office is missing from the daily-focus AppStream
    #     account (Kim moved states; she still has OwnerVille — corrected
    #     2026-09-09). Same mistake _FINDING_PREFIXES was added
    #     for, and the same cost: a triage line that contradicts the post above
    #     it teaches people the line is noise.
    #
    #     Matched on the manifest's own phrase, not on a key prefix, because the
    #     key here is an ordinary `drop-` one — what makes it a notice is what
    #     the run SAID, not which producer opened it. Before the age rule: a
    #     pending OV account stays pending for weeks, and the age rule would
    #     paint that red every morning.
    if _only_order_log_holds(tail):
        return Verdict(key, WAITING,
                       "Tableau's Order Log is behind; the sections are held.",
                       line=_ORDER_LOG_HELD_LINE)
    # The producer's own words count too, not only this machine's log
    # (2026-12-12). daily_rep_breakdown runs on Lucy 3; triage runs here, where
    # there is no orch- file for it, so the tail was "" and Kiarri McBroom's
    # "expected, no action" -- written in the very first reply of the thread --
    # went unread: "Lucy has this. ... no log for it on this machine", then at
    # noon "Needs one of you. It did not finish." about a run that finished at
    # 07:32 and posted. ONLY this check reads the post: the signature lists
    # below were written against log lines, and post wording ("re-run only the
    # missing section") would trip them.
    if "expected, no action" in ((tail or "") + "\n" + (post_text or "")).lower():
        return Verdict(key, WAITING,
                       "It ran and delivered; what is missing is expected.",
                       line=_EXPECTED_MISS_LINE)

    # 1) Open since a previous day. A full morning of retries already lost.
    age = inc._days_open(opened, day) if opened else 0
    if age > STALE_DAYS:
        return Verdict(key, NEEDS_YOU,
                       "Open since {}. Automatic retries have not fixed it."
                       .format(opened), )
    if age == STALE_DAYS:
        return Verdict(key, NEEDS_YOU,
                       "Open since yesterday. Automatic retries have not "
                       "fixed it.")

    # 2) A signature that says re-running is not the fix, whatever the clock is.
    reason = _match(tail, _CODE_CHANGE)
    if reason:
        return Verdict(key, NEEDS_YOU, reason)

    # 3) Retry budget spent today: it re-ran and failed again anyway.
    if repeats >= SPENT_REPEATS:
        return Verdict(key, NEEDS_YOU,
                       "Re-ran {} times today and failed every time."
                       .format(repeats))

    # 4) Past the backstop the loop has stopped trying, so nothing is "pending"
    #    any more — whatever is still open is a person's.
    #    Except a report on its own agent, which comes round again all day: on
    #    12/31 the 30-minute thread replies missed one pass at 4:39 PM, were told
    #    "Needs one of you" 8 seconds later, and ran clean on the next pass.
    if now_hour >= BACKSTOP_HOUR and not _comes_round_again(key, rid):
        reason = (_match(tail, _TRANSIENT) or _match(tail, _WAITING_ON)
                  or "It did not finish.")
        return Verdict(key, NEEDS_YOU,
                       "{} Still not fixed after the noon cut-off.".format(reason))

    # 5) Before the backstop: waiting on a source, or mid-retry.
    reason = _match(tail, _WAITING_ON)
    if reason:
        return _if_it_reruns(key, rid, WAITING, reason, day)
    reason = _match(tail, _TRANSIENT)
    if reason:
        return _if_it_reruns(key, rid, LUCY, reason, day)

    # 6) No signature, still early. The loop has budget left, so let it spend
    #    it — this becomes NEEDS_YOU on its own at noon via (4).
    #
    #    Which of the two sentences depends on whether there WAS a log to read.
    #    Triage grades every incident in the channel — Lucy 1's, Lucy 2's and
    #    the mini's alike, deliberately (see _open_incidents) — but it reads
    #    logs off the local disk, so for an incident opened by another machine
    #    there is no log here to have a reason in. Saying "the reason isn't in
    #    the log" there states a fact about a file this machine never had.
    return _if_it_reruns(
        key, rid, LUCY,
        "It failed and the reason isn't in the log." if tail
        else "It failed and there's no log for it on this machine.", day)


def _if_it_reruns(key: str, rid: str, bucket: str, reason: str,
                  day: Optional[dt.date] = None) -> Verdict:
    """`bucket` if something will re-run it on its own; otherwise it is a
    person's — and the line says the one command that fixes it.

    The bucket is not downgraded to spite the loop: it is downgraded because the
    stock :pending:/:large_purple_circle: wording tells the reader to walk away,
    and for a report the orchestrator never retries, walking away IS the outage.
    """
    if reruns_itself(rid, partial=key.startswith("drop-"),
                     held=(bucket == WAITING),
                     failed=key.startswith("failure-"), day=day):
        return Verdict(key, bucket, reason)
    if rid not in _CUSTOM_KEYS and not schedule_key(rid):
        fix = _UNSCHEDULED_FIX.get(rid, "Nothing re-runs it on its own — "
                                        "re-run it from its Hub card.")
        return Verdict(key, NEEDS_YOU, reason,
                       line="*Needs one of you.* {} {}".format(reason, fix))
    # The command has to carry the SCHEDULE key: `lucy rerun` resolves its
    # argument by exact dict lookup (registry.resolve_report), so the dashed
    # manifest id off a `drop-` key comes back "unknown report_id". A line that
    # hands somebody a command that errors is worse than no line.
    cmd = (_CUSTOM_KEYS[rid][1] if rid in _CUSTOM_KEYS
           else "`lucy rerun {}`".format(schedule_key(rid) or rid))
    return Verdict(key, NEEDS_YOU, reason,
                   line=("*Needs one of you.* {} Nothing re-runs it on its "
                         "own — {}.".format(reason, cmd)))


# --------------------------------------------------------------- the line ----

def line_for(v: Verdict) -> str:
    """The one line posted into the thread. Three facts, plain words, no emoji.

    Megan 2026-08-26: "very simple and very clear about what is going on and
    stop with all the fluff and confusion." So each of these is: what is wrong,
    who has it, what you do. Anything that doesn't change the reader's next
    action is not in here — including how the triage decided, which is what a
    module like this is most tempted to explain.
    """
    if v.line:
        return v.line
    if v.bucket == NEEDS_YOU:
        return ("*Needs one of you.* {} Re-running will not fix it."
                .format(v.reason))
    if v.bucket == LUCY:
        return ("*Lucy has this.* {} She re-runs it about every 25 minutes "
                "until noon. Nothing for you to do unless it is still here "
                "after that.".format(v.reason))
    return ("*Waiting on the source.* {} Lucy runs it automatically when it "
            "lands. Nothing for you to do.".format(v.reason))


# ----------------------------------------------------------------- the run ----

# Beyond this, a marker still reading `open` is not a live problem — it is a post
# the roll-over never reached (that needs Lucy, and a laptop-opened incident can
# sit there for good). Grading them would bury today's two real items under a
# week of archaeology. They are counted and named in the summary instead.
STALE_LIMIT_DAYS = 7


def _open_incidents(client, channel: str, day: dt.date,
                    prior: Optional[dict] = None
                    ) -> Tuple[List[dict], List[str], List[str], List[str]]:
    """(gradeable, already-fixed, stale) incidents, read from the CHANNEL.

    Deliberately not off the local index: that file is a per-machine cache, and
    the triage pass has to see incidents opened by Lucy 1, Lucy 2 and the mini
    alike or it will quietly grade only its own machine's failures.

    THE ✅ OUTRANKS THE MARKER TEXT (found in the first dry run, 2026-08-26).
    Six posts in the channel right now say `open` in their marker and wear a
    white check: resolve() re-badges the parent AND adds the reaction, and
    chat.update only touches your own messages — so when the fix lands from a
    different identity than the one that opened the thread, the REACTION is the
    half that survives and the marker text is the half that lies. incident_thread
    already knows this ("the reaction being the half that survives when Slack
    refuses the edit"); triage has to read it the same way round or it puts a red
    circle on six fixed threads and sends two people to open them. A red circle
    that turns out to be nothing is how people learn to stop trusting the red
    circle, so when the two signals disagree, believe the ✅.
    """
    out: List[dict] = []
    fixed: List[str] = []
    stale: List[str] = []
    gated: List[str] = []
    prior = prior or {}
    for m in inc._history(client, channel):
        text = m.get("text") or ""
        mark = inc._MARK_RE.search(text)
        if not mark or mark.group("state") != "open":
            continue
        key = mark.group("key")
        reactions = [r.get("name") for r in (m.get("reactions") or [])]
        if inc.DONE_REACTION in reactions or "RESOLVED" in text:
            fixed.append(key)
            continue
        if inc._days_open(mark.group("date"), day) > STALE_LIMIT_DAYS:
            stale.append(key)
            continue
        # A MARK THIS MODULE DIDN'T PUT THERE BELONGS TO SOMEBODY ELSE, AND IT
        # OUTRANKS US (2026-08-26, both halves found by running this for real).
        #
        #   :large_purple_circle: — notify.py sets it on an approval-gated phase
        #     waiting on a human checkmark, the same purple the Hub's approval
        #     pill shows. It already points at a person AND says which action
        #     they owe: tick the approval. Red would say "needs a code fix"
        #     about a report that is working perfectly and waiting on Megan.
        #
        #   :pending: — mark_working sets it: a PERSON is on this one right now.
        #     Eve was mid-fix on captainship_drafts_review when this pass would
        #     have stripped her mark and painted it red. That is strictly worse
        #     than doing nothing: ":pending: means somebody is on it" is the one
        #     thing stopping two people starting the same ticket (Eve
        #     2026-08-17), and "needs a person" is the vaguer claim of the two.
        #     Somebody already IS that person.
        #
        # `prior` is this module's own state, so a mark TRIAGE assigned is still
        # triage's to update — only another owner's mark is untouchable.
        _mine = (prior.get(key) or {}).get("bucket")
        _theirs = [(r, b) for r, b in ((inc.WAITING_REACTION, WAITING),
                                       (inc.WORKING_REACTION, LUCY))
                   if r in reactions and _mine != b]
        if _theirs:
            gated.append(key)
            continue
        ent = (inc._load_index() or {}).get(key) or {}
        today = ent.get("today") if isinstance(ent.get("today"), dict) else {}
        out.append({
            "key": key,
            "ts": m.get("ts") or "",
            "opened": mark.group("date"),
            # Read off the PARENT, not the index: the index is per-machine and
            # an incident opened on Lucy 2 has no entry here at all.
            "needs_human": bool(mark.group("human")),
            "repeats": int(today.get("repeats") or 0)
            if today.get("date") == day.isoformat() else 0,
            "reactions": reactions,
        })
    return out, fixed, stale, gated


def unfixed_today(client, channel: str, day: dt.date) -> List[dict]:
    """Tickets that ENDED today without anybody fixing them.

    WHY (Megan 2026-09-09). A thread that is not resolved is rolled over — one
    line saying the story continues in today's post — and the parent is stamped
    so no machine keeps finding it. That is the right lookup behaviour and it
    used to be written with the same word a real fix writes (`resolved`), so an
    unfixed problem left the board looking exactly like a fixed one. Nothing
    counted them and nothing could: from the outside the two were identical.

    `standalone-leaders-call` is the case. It said "didn't run today on the
    mini" from 2026-09-07 17:17, triage painted it red at 08:15 the next
    morning, and at 08:58 a roll-over ended it. Nobody fixed it, the Monday deck
    never went out, and the ticket simply stopped existing.

    Roll-over now writes `superseded`, and this is what reads it back. Returns
    the raw rows so a digest can print them; deliberately NOT an alert — these
    are already on the record, the point is that they stop being invisible."""
    out: List[dict] = []
    for m in inc._history(client, channel):
        text = m.get("text") or ""
        mark = inc._MARK_RE.search(text)
        if not mark or mark.group("state") != inc.SUPERSEDED:
            continue
        if mark.group("date") != day.isoformat():
            continue
        head = next((l for l in text.splitlines()
                     if l.strip() and not l.startswith("_incident")), "")
        out.append({"key": mark.group("key"), "ts": m.get("ts") or "",
                    "headline": head.strip()[:90],
                    "opened": mark.group("date")})
    return out


def _apply(client, channel: str, ts: str, bucket: str,
           existing: Sequence[str], *, dry_run: bool) -> bool:
    """Put this bucket's reaction on the parent and take the other two off.

    ONE answer per post. A post wearing both :pending: and :red_circle: is worse
    than an unmarked one — it is the state the whole reaction layer exists to
    prevent (see incident_thread._react_done on the ✅/:pending: pair).

    The ✅ is never touched here: a resolved post is not this module's business,
    and _open_incidents can't return one anyway.
    """
    want = BUCKET_REACTION[bucket]
    if want in existing and not any(
            r in existing for r in _ALL_REACTIONS if r != want):
        return False                      # already correct — no API calls
    if dry_run:
        print("    DRY-RUN — would set :{}: (currently {})".format(
            want, ", ".join(existing) or "none"))
        return True
    for r in _ALL_REACTIONS:
        if r != want and r in existing:
            inc._react(client, channel, ts, r, remove=True)
    if want not in existing:
        inc._react(client, channel, ts, want)

    # THE MARK IS READ BACK, BECAUSE ok IS NOT PROOF (Megan 2026-08-27: "this
    # failed and alerted but didn't color code emojis like we set up").
    # failure-recruiter_retention_daily was graded `waiting` at 08:15, _react
    # raised nothing, the log recorded nothing — and the post carried no circle
    # for the rest of the day. _react's only signal is the API's own ok, so a
    # mark that does not stick is invisible to everything: no error, no emoji,
    # and (before the schedule change) no second pass to notice.
    #
    # A post with no circle is worse than a wrong one. A wrong circle is read
    # and corrected; a missing one just quietly drops that incident out of the
    # morning list, which is the one thing this module exists to prevent.
    landed = inc.reactions_now(client, channel, ts)
    if landed is None or want in landed:
        return True
    inc._react(client, channel, ts, want)            # one retry, then say so
    landed = inc.reactions_now(client, channel, ts)
    if landed is not None and want not in landed:
        print("    ⚠ :{}: did NOT land on {} — Slack accepted the call and the "
              "post is still wearing {}. This incident has no answer on it."
              .format(want, ts, ", ".join(landed) or "nothing"))
        return False
    return True


def run(*, day: Optional[dt.date] = None, channel: str = inc.CHANNEL,
        dry_run: bool = False, client=None,
        now_hour: Optional[int] = None) -> Dict[str, List[str]]:
    """Triage every open incident. Returns {bucket: [keys]} for the caller/log.

    Reactions and one thread line are the ONLY things this writes to Slack.
    """
    day = day or dt.date.today()
    client = client or inc._client()

    # Only Lucy, for the same reason mark_working is Lucy-only: Slack lets you
    # remove your OWN reaction and nobody else's, so a circle added under a
    # person's token can never be taken off again when the state changes — it
    # would freeze a stale answer onto the post permanently.
    if not dry_run and not inc.is_lucy(client):
        print("[triage] not running from {} — only Lucy can take these "
              "reactions off again. Queue it on the mini (`lucy incident_triage`)."
              .format(inc.whoami(client) or "this machine"))
        return {}

    st = _load_state()
    found, fixed, stale, gated = _open_incidents(client, channel, day, st)
    out: Dict[str, List[str]] = {NEEDS_YOU: [], LUCY: [], WAITING: []}
    if fixed:
        # THESE ARE FINISHED HERE, NOT JUST COUNTED (Megan 2026-08-26). A post
        # in this state — ✅ on it, marker still `open` — is closed to a person
        # and open to every machine, so it keeps showing up in scans, keeps
        # being a candidate for a wrong circle, and keeps this line growing.
        # Triage has named them since it shipped and nothing ever went back to
        # finish the edit; six were sitting that way the day it launched.
        #
        # This pass is the right owner for it: it already walked the same
        # history (close_stranded reuses the cached scan), it already runs as
        # Lucy, and only the POSTER may chat.update — so anything Lucy opened
        # gets finished here and the rest are named for whoever owns them.
        # close_stranded is narrow and idempotent: it only ever touches a parent
        # that ALREADY carries the ✅, and it never posts, replies or resolves.
        print("  ({} already fixed — ✅ on the post, marker text never "
              "updated: {})".format(len(fixed), ", ".join(sorted(set(fixed)))))
        try:
            done = inc.close_stranded(channel=channel, client=client,
                                      dry_run=dry_run)
            if done.get("closed"):
                print("    {} marker(s) {}: {}".format(
                    len(done["closed"]),
                    "would be finished" if dry_run else "finished",
                    ", ".join(done["closed"])))
            if done.get("not_ours"):
                print("    {} belong to another machine — run `lucy "
                      "incident_close_stranded` there: {}".format(
                          len(done["not_ours"]), ", ".join(done["not_ours"])))
        except Exception as e:  # noqa: BLE001 — bookkeeping never breaks triage
            print("    - couldn't finish stranded markers ({}: {})".format(
                type(e).__name__, str(e)[:80]))
    if stale:
        print("  ({} stale marker(s) older than {} days, never rolled over: "
              "{})".format(len(stale), STALE_LIMIT_DAYS,
                           ", ".join(sorted(set(stale)))))
    if gated:
        print("  ({} already carry someone else's mark (a person on it, or an "
              "approval gate) — left alone: {})".format(
                  len(gated), ", ".join(sorted(set(gated)))))

    for item in found:
        key = item["key"]
        v = classify(key, day=day, opened=item["opened"],
                     repeats=item["repeats"], now_hour=now_hour,
                     needs_human=bool(item.get("needs_human")),
                     post_text=_expected_miss_text(client, channel, key,
                                                   item["ts"], day))
        v.ts = item["ts"]
        out[v.bucket].append(key)
        print("  {:<44} {:<10} {}".format(key[:44], v.bucket, v.reason))

        _apply(client, channel, item["ts"], v.bucket, item["reactions"],
               dry_run=dry_run)

        # The line goes in ONCE per state, not once per pass.
        prev = st.get(key) if isinstance(st.get(key), dict) else {}
        if prev.get("bucket") == v.bucket:
            continue
        if dry_run:
            print("    DRY-RUN — would say: {}".format(line_for(v)))
        else:
            try:
                inc._send(client, channel, [line_for(v)], thread_ts=item["ts"])
            except Exception as e:  # noqa: BLE001 — the reaction is the point
                print("    - couldn't post the triage line ({}: {})".format(
                    type(e).__name__, str(e)[:60]))
        st[key] = {"bucket": v.bucket, "day": day.isoformat(),
                   "reason": v.reason}

    # Forget incidents that are no longer open, so a key that comes back later
    # gets a fresh line instead of being silenced by a stale state entry.
    live = {i["key"] for i in found} | set(gated)
    for k in [k for k in st if k not in live]:
        st.pop(k, None)
    if not dry_run:
        _save_state(st)

    # ENDED WITHOUT BEING FIXED (Megan 2026-09-09). These are not open any more
    # and never were resolved — they were rolled over. Saying so out loud is the
    # whole remedy: an unfixed problem must not be able to leave the board more
    # quietly than a fixed one. Counted, never re-alerted.
    try:
        ended = unfixed_today(client, channel, day)
    except Exception as e:  # noqa: BLE001 — a count must never break the pass
        print("  - couldn't count superseded tickets ({}: {})".format(
            type(e).__name__, str(e)[:60]))
        ended = []
    if ended:
        print("\n[triage] {} ticket(s) ended today WITHOUT being fixed — the "
              "thread rolled over, nobody closed it:".format(len(ended)))
        for e in ended:
            print("   {:<44} {}".format(e["key"][:44], e["headline"]))
    out["superseded"] = [e["key"] for e in ended]

    print("\n[triage] {} need you · {} with Lucy · {} waiting on a source · "
          "{} ended unfixed".format(len(out[NEEDS_YOU]), len(out[LUCY]),
                                    len(out[WAITING]), len(ended)))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Sort the open incidents into needs-you / Lucy / waiting.")
    ap.add_argument("--dry-run", action="store_true",
                    help="print the verdicts, touch nothing in Slack")
    ap.add_argument("--date", help="YYYY-MM-DD (default: today)")
    ap.add_argument("--channel", default=inc.CHANNEL)
    ap.add_argument("--hour", type=int,
                    help="pretend it is this hour (testing the noon cut-off)")
    a = ap.parse_args(argv)
    day = dt.date.fromisoformat(a.date) if a.date else dt.date.today()
    run(day=day, channel=a.channel, dry_run=a.dry_run, now_hour=a.hour)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
