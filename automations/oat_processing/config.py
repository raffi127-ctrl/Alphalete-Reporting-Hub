"""Config for OAT Processing — the one place to edit the knobs.

Nothing secret lives here: the ApplicantStream session/credentials are reused
from `automations.applicant_tracker` (same site, same login). Only the OAT-
specific behaviour knobs live here so they're easy to find and change.
"""
from __future__ import annotations  # Lucy 2 / mini run Python 3.9

import os

# --- Office ---------------------------------------------------------------- #
# Carlos's office. On Lucy 2 this is the machine's own account, so the office
# picker (#searchMC) can always see it. Overridable for a test office.
OFFICE_ID = os.environ.get("OAT_OFFICE_ID", "11580")
OFFICE_HINT = "CARLOS HIDALGO"

# --- Decision thresholds (from Carlos's Loom) ------------------------------ #
# Reissue / duplicate window: an applicant who applied again within this many
# days is a duplicate and can't be reissued to the call list. Carlos said
# "applied within the last month or whatever the rule is" — 30 days is the
# working value; change here if the ATS rule differs.
REISSUE_WINDOW_DAYS = int(os.environ.get("OAT_REISSUE_WINDOW_DAYS", "30"))

# Re-text cutoff after a past interview / no-show: if their last interview was
# MORE than this many days ago we may text them again; within it we remove for
# duplicate without texting. Carlos: "as long as it's been over a week, we're
# good to text them again ... within the week, we just remove them."
RETEXT_MIN_DAYS = int(os.environ.get("OAT_RETEXT_MIN_DAYS", "7"))

# ARM auto re-text: when True, a quiet (>RETEXT_MIN_DAYS) applicant is auto-texted
# the FOR LUCY re-engagement message via the SMS widget, then removed
# ('re-texted & removed'). When False, they're only FLAGGED (no send). Armed full
# by Megan 2026-07-28 after the real-send validation (Stephany). Sends real SMS.
RETEXT_ARMED = os.environ.get("OAT_RETEXT_ARMED", "1") == "1"

# --- Phone-lookup branch (LIVE 2026-07-28) --------------------------------- #
# No-phone applicant → open their Indeed resume via the AS 'View resume' link
# (a signed employers.indeed.com URL, no login needed — Megan's method) and pull
# the real phone, fill it in, and Send to AI. Proven on Nevaeh (+1 817 550 4383).
# When False, no-phone applicants are just flagged to the human queue.
AUTOMATE_PHONE_LOOKUP = os.environ.get("OAT_AUTOMATE_PHONE_LOOKUP", "1") == "1"
# READ-ONLY DIAGNOSTIC (2026-09-18). Dumps what resume surfaces the ApplicantStream
# panel itself offers — the "Attachment" / "PDF Quick View" tabs and their file
# URLs — for each applicant the walk touches. Reads nothing else, clicks nothing,
# changes nothing, and works in a --dry-run (which is the point: the weekend quiet
# window blocks live passes, and this question needs answering before Sunday).
#
# WHY: lookup_resume_phone only ever opens the INDEED "View resume" link, the path
# that has been bot-blocked since August. Megan's screenshot of Elisa Sanchez
# (office 11280) shows the resume sitting in AppStream's OWN attachment viewer with
# "Cell: 972-482-9544" on it — same origin, no Indeed login, no Cloudflare. If that
# file is reachable, most "needs a number" applicants are readable without Indeed
# at all. This probe is how we learn the real markup instead of guessing selectors.
ATTACHMENT_PROBE = os.environ.get("OAT_ATTACHMENT_PROBE", "0") == "1"

# Where flagged no-phone applicants get surfaced for a human. Default is a local
# CSV under output/ (dry-run friendly, no external side effects). A Slack post
# or a Sheet tab can be wired later.
NO_PHONE_FLAG_CSV = os.environ.get(
    "OAT_NO_PHONE_FLAG_CSV", "output/oat-no-phone-queue.csv")

# --- Safety --------------------------------------------------------------- #
# A hard cap on how many applicants one run will act on. The OAT queue can be
# large; keep runs short (and mistakes small) by processing a bounded batch.
# --limit N on the CLI overrides this downward.
# WEEKEND PREFILL (Carlos 2026-12-13: "friday, saturday and sunday morning ...
# pulling the applicants phone number & email ... saving it and that way come
# sunday you can push through things faster"). Set by the office push while the
# weekend quiet window is on. The walk then SENDS, REMOVES and TEXTS NOBODY: it
# only reads the resume of each applicant with no number on file and writes what
# it finds to output/phone-lookups.csv, the list Sunday's walk types from before
# it would open a resume. Anyone it cannot read stays on the flagged list, which
# the account sweep looks up on Indeed.
PREFILL_ONLY = False
MAX_PER_RUN = int(os.environ.get("OAT_MAX_PER_RUN", "60"))
# THE WALK STOPS ITSELF BEFORE THE WRAPPER KILLS IT (2026-09-20).
#
# deploy/applicant_push.sh caps a tick at MAX_RUN_S (1200s) and SIGKILLs the walk
# — a blunt guard so a wedged pass cannot swallow every later tick, since launchd
# keeps one instance per label. That guard cannot tell a wedge from a walk that is
# simply doing a lot of work, and on Raf's first live day (11280, 385 deep) it
# killed productive walks over and over: each tick sent real applicants, then died
# at 20:00 with exit 124, which the streak logic published as FAILED while the
# wedge-watcher on the next line read `state=healthy evidence='✅ sent to ai'`.
#
# Worse than the noise: a killed walk never reaches its bookkeeping, so it writes
# NO flagged snapshot and NO walk-diag row. The to-do post then reads "no walk yet
# today" for an office that worked for twenty minutes.
#
# So the walk now owns a deadline of its own, comfortably under the wrapper's, and
# ends the way a capped walk already ends: stop looping, mark the snapshot PARTIAL
# (it did not cover the queue), write the diag row, return 0. The wrapper's kill
# stays as the backstop for a walk that is genuinely stuck.
MAX_WALK_SECONDS = int(os.environ.get("OAT_MAX_WALK_SECONDS", "900"))
# An ABSOLUTE deadline (unix epoch) set by deploy/applicant_push.sh from the same
# clock its SIGKILL uses. MAX_WALK_SECONDS alone starts counting when the WALK
# does and cannot see the minutes spent launching Chrome and logging in — which
# is exactly how the first version of this still got killed mid-applicant. The
# walk stops at whichever of the two comes first. 0 = not set (a hand-run).
WALK_DEADLINE_EPOCH = float(os.environ.get("OAT_WALK_DEADLINE_EPOCH", "0") or 0)

# MAX_PER_RUN counts APPLICANTS WE ACTUALLY WORK, not applicants we look at.
# WHY (2026-09-03): a settled applicant — resume already read today and it
# carried no number, or no reachable SMS thread — is a page-turn, not work; the
# handler logs "already checked today ... skip re-read" and returns. Counting
# those against the cap meant a queue whose front is mostly settled could never
# be walked to its end. Measured that day in Atef's office (23467): the queue
# held 104, every one of 74 walks stopped at exactly 60, and ~50 of those 60
# slots were settled skips — so the SAME dead-end 60 were re-confirmed every ten
# minutes and applicants 61-104 were never looked at once, all day. Carlos's
# office (46-49 in queue) fit under the cap and was fine, which is why this hid.
# The walk now spends its 60 on real work and pages past settled cases for free.
#
# MAX_TOUCH_PER_RUN is the backstop that keeps that free paging bounded: the
# most applicants one walk will READ, however little work they turn out to need.
# Set it above the biggest queue we expect, not near it — the point is to reach
# the end. The wrapper's own MAX_RUN_S kill is the real time guarantee.
MAX_TOUCH_PER_RUN = int(os.environ.get("OAT_MAX_TOUCH_PER_RUN", "300"))

# How many consecutive blank/already-seen reads end the walk. A send or a remove
# re-renders the ATS list, and for a moment the "current applicant" reads back
# blank or as the person we just handled — so the strikes that follow a MUTATION
# are measuring a re-render, not an empty queue.
#
# WHY (2026-09-04): with the queues finally walked end to end, the small-queue
# case exposed this. Seven walks in Carlos's office ended
# "no fresh applicants (4 blank/seen reads) — end of queue after 1 processed"
# against a queue of 8 — the walk sent one person and mistook the re-render for
# the end. The pager was fine (zero "no next control" all day). Eleven of that
# day's twenty-nine walks did 1-4 people instead of 8. Not fatal — the next tick
# ten minutes later picked up the rest, which is why the queue still drained —
# but most of a pass was wasted.
#
# The budget is raised ONLY after a mutation, deliberately. The tight default
# guards a genuinely empty queue, and the allowlist case needs a much bigger one
# because Rafael's office (11280) fronts its 777-email queue with nameless
# AD-receipt records the walk must page through.
END_OF_QUEUE_STRIKES = int(os.environ.get("OAT_END_OF_QUEUE_STRIKES", "3"))
POST_MUTATION_STRIKES = int(os.environ.get("OAT_POST_MUTATION_STRIKES", "8"))
# Settle time between blank reads while the list is re-rendering after a mutation.
POST_MUTATION_SETTLE_MS = int(os.environ.get("OAT_POST_MUTATION_SETTLE_MS", "700"))

# --- How long a CONFIRMED-empty resume stays settled ----------------------- #
# The no-number cache is keyed by DATE, so it resets every midnight and the whole
# flagged backlog gets its resume reopened again each morning — the same dead ends,
# every day, forever, until a human clears them. In Carlos's office that is ~26
# people x ~12s, re-paid daily, out of a walk budget that is already the thing
# deciding how fast a NEW applicant gets called.
#
# A resume we actually OPENED and found no number on is the one case where the
# answer keeps: resumes do not grow a phone number overnight. So that verdict now
# carries across days, and re-checks on this cadence instead of tomorrow morning.
#
# This applies ONLY to confirmed-empty reads. A BLOCKED read — Cloudflare, the
# Indeed sign-in wall, a tab that never opened — is OUR failure and we never saw
# the resume, so it stays day-scoped and retries tomorrow exactly as before.
# Held at 1 day for a few hours on 2026-09-13 while the "no view-resume link"
# verdict was suspect, and restored once it was proven false and fixed. The
# verdict this window governs is now only ever reached after the resume ACTUALLY
# OPENED and carried no number — a fact that does not change overnight, so
# re-reading it tomorrow is pure waste. A week is the compromise: long enough to
# stop the daily re-read of the whole settled backlog, short enough that a resume
# uploaded later is still picked up.
SETTLED_RECHECK_DAYS = int(os.environ.get("OAT_SETTLED_RECHECK_DAYS", "7"))

# --- Multi-office namespacing (2026-08-26) --------------------------------- #
# The push works more than one office now (Carlos 11580, Atef 23467 — see
# automations/applicant_push/offices.py). Every per-day artefact this module
# writes is keyed by DATE ALONE — the activity CSV, the flagged snapshot the
# noon/4pm post reads, the no-number cache, the blocked-read cache — so two
# offices sharing them would overwrite each other's queue state and post each
# other's applicants. This suffix is appended to those filenames.
#
# EMPTY for 11580 ON PURPOSE: Carlos's files keep their exact existing names, so
# nothing already in flight (today's caches, today's thread) moves underneath him.
FILE_SUFFIX = os.environ.get("OAT_FILE_SUFFIX", "")
# Same reason for the Sheet tab each walk appends its proof row to.
WALK_DIAG_TAB = os.environ.get("OAT_WALK_DIAG_TAB", "OAT Walk Diag")

# --- Remove the truly uncontactable (Carlos 2026-08-27) ------------------- #
# When the resume lookup proves an applicant has NO reachable number — the resume
# opened and carries none, or there is no resume at all and the panel is blank —
# remove them with the "Incorrect / Insufficient Contact Info" reason rather than
# leaving them to circle the queue. Filing them as a DUPLICATE (the old catch-all)
# was actively misleading: the removal reason is the only record of why someone
# was dropped, and "duplicate" on an applicant who simply had no number makes the
# ad look like it produced a repeat rather than an unusable applicant.
#
# NEVER fires on a BLOCKED resume read — that is our failure, not the applicant's,
# and it retries (see _is_blocked_detail / _mark_nophone_blocked).
#
# NOTE this replaces the flag-for-human path for CONFIRMED-empty resumes, which is
# what feeds Megan's noon/4pm "needs a number pulled from Indeed" post. Those
# applicants had no number to pull, so the post gets shorter and truer; blocked
# reads still flag exactly as before.
# 2026-08-28, LATER THE SAME DAY — Carlos reversed this: "you don't remove
# people with no contact info you leave them there." A missing number is not a
# reason to drop someone; they stay in the queue so a human can chase the number
# (and so a later resume read, now with OCR, can still find it). Default OFF.
REMOVE_NO_PHONE = os.environ.get("OAT_REMOVE_NO_PHONE", "0") == "1"


# Sending an applicant the await text when the ATS will not let us override them
# is a MESSAGE TO A REAL PERSON from an office's own SMS thread, so it is not a
# global behaviour. Carlos, 2026-08-29: "the texting thing when overriding isn't
# an option, let's do for Atef and I only moving forward." Every other office
# flags the applicant for a human instead of texting them. Default OFF so an
# office added later never texts anyone until its row opts in.
ALLOW_RETEXT = os.environ.get("OAT_ALLOW_RETEXT", "0") == "1"

# Audit offices only: a resume page that never opens (blocked read, every retry
# exhausted) removes the applicant as Incorrect/Insufficient Contact Info
# instead of leaving them to linger. OFF for Carlos's and Atef's offices, whose
# rule stays "our failure must never cost an applicant their record".
REMOVE_BLOCKED_READ = os.environ.get("OAT_REMOVE_BLOCKED_READ", "0") == "1"

# A FORMER REP who reapplies is pushed again once enough time has passed
# (Megan 2026-10-26: "more than 9 months later they can be pushed through").
# Applies when EVERY matching duplicate is "Brought On Board" and entered more
# than this many months ago; the walk then uses "Overwrite Old Applicants
# (Send to AI)". Newer, or any other status, is left for a person.
FORMER_REP_REPUSH_MONTHS = int(os.environ.get("OAT_FORMER_REP_REPUSH_MONTHS", "9"))

# Carlos 2026-12-14, his own office: "if it gives you the option to override
# then we should override unless the error says open and it was sent to ai that
# day which you could tell by reading the info that comes up at the top when you
# try and send it to AI." On = when Send to AI answers with the duplicate table
# and an Overwrite button, overwrite and send -- no 9-month wait, any status --
# EXCEPT when a row there is "Open" entered today (the AI already has them).
# Off here; the office computer turns it on for his office
# (icd_alerts/resume_push._point_walk_here).
OVERRIDE_WHEN_OFFERED = False

# Carlos 2026-12-13. Off here; the office computer turns them on for his office
# (icd_alerts/resume_push._point_walk_here).
#   REMOVE_NO_CONTACT_CONFIRMED: remove an applicant for no contact info when the
#     resume AND the Indeed account were both seen without a number (one a week).
#   UNSENT_RETRY_QUEUE_MAX: a send that failed twice today is tried again on every
#     pass once the queue is this small.
REMOVE_NO_CONTACT_CONFIRMED = False
UNSENT_RETRY_QUEUE_MAX = 10
