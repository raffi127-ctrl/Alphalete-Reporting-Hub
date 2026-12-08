"""Who, where and when for the monthly owner rep audit.

THE FLOW (Rafael 2026-09-19, design Eve 2026-10-01, cadence + escalation Eve
2026-10-02):

  day 1      Lucy DMs every owner we have OwnerVille Office Access to a
             numbered list of their reps who are ACTIVE in OwnerVille, still
             have an AO Slack account, AND had no sale in 30 days (Tableau
             order log, sellers.py; Eve 10/12): "which of these are gone?"
             The goal is a clean SLACK (Eve 2026-10-12: "nosotros necesitamos
             limpiar slack, como kash tenga su ownerville es un problema de
             él"). Kash's office alone has 631 active OwnerVille reps -- the
             Slack cross is what makes the list answerable.
  any day    owner answers with numbers -> Lucy repeats the names and asks for
             the word REMOVE. Only REMOVE acts: the rep is deactivated in the AO
             Slack workspace. OwnerVille is left to the owner.
             No approval from Eve -- "el dueño es quien sabe" (Eve 10/1).
  day 4      owners with no reply (or a reply Lucy couldn't read) get ONE
             reminder, to the owner -- and Evelyn gets a DM with the same
             owners, so she can write to them herself before the close
             (Eve 2026-10-12: "me mandes un aviso a mí para poder escribirle
             personalmente").
  day 8      CLOSE: the month's summary in #l10-alphalete, and the lists still
             pending are posted in the same thread TAGGING EVELYN, so she can
             chase those owners in person (Eve 10/2: "que vuelva a mí cuando
             ellos no respondan"). Monthly, not every Sunday (Eve 10/2).

Replies that land after the close are still processed. The thread keeps ONE
results post, edited in place each run with a red ❗ only on what changed since
the last run; each run then leaves one line tagging Evelyn, "updates on 12/8
✅/❌", because an edit doesn't notify anyone (Eve 2026-12-08: the old
"Update: N more owners answered" replies made the thread unreadable).
"""
from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
STATE_DIR = REPO_ROOT / "output" / "owner_rep_audit"

CHANNEL = "C075PCEL92M"          # #l10-alphalete (informative, Rafael reads it)
EVELYN = "U088E2KJEV8"           # day-4 DM + tagged on the owners who didn't answer

# Days of the month. The cycle starts on the first run on/after SEND_DAY.
SEND_DAY = 1

# The first month a LIVE run acts (Eve 2026-10-12: rehearse with Kash now,
# start for real on November 1st). Before it, a --live run without --test-to
# prints one line and exits 0, so the job can sit on the scheduler early
# without DMing 26 owners mid-month -- or tripping over the rehearsal's
# test-mode state file for October.
# Eve 2026-11-30: paused 11/3, back on; November is skipped, first real
# round December 1st.
FIRST_LIVE_MONTH = "2026-12"
REMIND_DAY = 4
CLOSE_DAY = 8

THREAD_TITLE = "AO Workspace: Terminations in other Offices - {month}"
SUMMARY_HEAD = "Monthly owner check"           # first line of the edited reply
PENDING_HEAD = "Still waiting on these owners"  # first line of the Evelyn tag

# Offices never DMed. Raf's own office (11280) is the login itself -- his reps
# are Eve's to clean, not an owner's to confirm.
SKIP_OFFICES = {"11280"}

# Owner name -> Slack member id, when the name match in the AO workspace is
# ambiguous or the owner's Slack name differs. Fill from Slack: profile ->
# three dots -> Copy member ID.
OWNER_SLACK = {
    "Akashdeep Rai": "U046XBPN0G2",   # Kash Rai in Slack (rehearsal 10/12)
}

# The one word that makes Lucy act. Anything else ("ok", "all good", a
# sentence) removes nobody.
CONFIRM_WORD = "REMOVE"
