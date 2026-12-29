"""Which OBCL column is ticked off which OwnerVille Set Status rows.

Megan 2026-09-21: "check the OBCL as things are completed for each new start"
off their OwnerVille profile. Blue Ink is NOT here — it has its own
automation. Headshot Photo is shared with the Headshot Bot (ticks ON only, so
the two can't undo each other).

This reverses the 2026-08-25 "no completion sweep" call recorded in
digi_docs/config.py and workflows/digi-docs-onboarding-quizzes.md. That call
rested on there being no verifiable source for the tick; View Progress IS
one — every step per rep shows a green check + date once OwnerVille has it.
"""
from __future__ import annotations

from automations.shared.new_start_steps import SHEET_ID  # noqa: F401
from automations.shared import campaign as _CAMP

# The OBCL columns this sweep owns. How each is judged done lives in
# ov_table.TABLE_COLUMNS (which View Progress headers must all be green).
# Onboarding Quizzes needs ALL SIX courses: ticking on FTC alone would call
# the quizzes finished while five are open — this side may be late, never wrong.
COLUMNS = ("Digi Docs", "Onboarding Quizzes", "Headshot Photo", "UID Request",
           "Owner Submit")
# Headshot Photo added 2026-09-21 (Megan): the Headshot Bot ticks it for photos
# sent through Slack; this catches ones uploaded straight into OwnerVille.

# Columns this sweep will never UN-tick, however clearly OwnerVille disagrees.
# Only one: un-ticking Owner Submit puts somebody back in a queue whose action
# is an attestation to the campaign that cannot be withdrawn. Everything else,
# Headshot Photo included, is clearable (Megan 2026-09-28: "Yes, headshots
# included").
#
# HEADSHOT PHOTO HAS A SECOND WRITER, so read this before touching it. The
# Headshot Bot ticks it every 5 minutes for photos that came through Slack, and
# the two writers had agreed to tick ON ONLY so neither could undo the other.
# With un-ticking on, a box the bot ticks and OwnerVille does not show can flip
# on a 5-minute cycle: sweep clears it, bot re-ticks, forever, burning a Sheets
# write each way. That only happens if the bot ticks WITHOUT its upload landing
# in OwnerVille's Upload Documents -- which is itself a real discrepancy worth
# seeing, not something to paper over. The gate below is how we find out: the
# dry list says how many Headshot Photo rows disagree before anything is
# cleared. If that number is large, the two sources disagree systematically and
# THAT is the bug to fix -- do not just switch un-ticking on.
NEVER_UNTICK = ("Owner Submit",)

# UN-TICKING (Megan 2026-09-28: "you can uncheck if it's not true"; LIVE from
# 2026-10-05: "flip the untick gate on").
#
# While it was False the run reported every stale tick and changed nothing. Live,
# a box the sheet claims and OwnerVille denies is cleared -- and the values
# cleared are written to output/obcl-unticks-<tab>-<stamp>.json FIRST, because
# nobody can tell from the tab what a box said an hour ago.
#
# THE ONE THING TO WATCH, and the reason this was gated at all: Headshot Photo
# has a SECOND WRITER. The Headshot Bot ticks it every 5 minutes for photos that
# came through Slack. If it ever ticks without its upload showing in OwnerVille's
# Upload Documents, that box will FLIP on a 5-minute cycle -- cleared here,
# re-ticked there, a Sheets write each way. If Headshot Photo starts appearing
# in the un-tick list every single run, that is the symptom: the two sources
# disagree systematically, and the fix is in the bot's upload, not here. Set this
# back to False while that is sorted.
UNTICK_STALE_LIVE = True

# A rep whose Campaign changed after the headshot went up: put the photo on the
# programme they are on now (run._switched_photos). Megan 2026-12-29, Brennan
# Creech: "make Lucy catch campaign switches".
PHOTO_SWITCH_LIVE = True

# HOW LONG ONE RUN MAY SPEND SEARCHING FOR PEOPLE OFF PAGE 1, in seconds
# (2026-10-24). A miss costs ~35s (three probes, 8s of polling each). On Fri
# 10/23 ~57 new starts went onto the OBCL before OwnerVille had them, and every
# hourly sweep searched all 57: 33 minutes holding Lucy 3's ONE ownerville
# session, every hour 2-7 PM. knocks_intraday waits 30 min for that session, so
# every knocks slot in those hours failed (First Knocks 2 PM Central, Trang's
# hourly boards). Past the budget the rest wait for the next run, least
# recently searched first, so everyone still gets looked up in rotation.
SEARCH_BUDGET_S = 480

# Final Status words that mean this person is not going through onboarding —
# no point spending an OwnerVille lookup on them. "Owner submitted" is skipped
# too, but separately (sweep.owner_submitted) — it's finished, not gone.
GONE_WORDS = ("quit", "terminat", "no show", "no-show", "fail", "resched",
              "declin", "not moving", "fired")

# Cell tints (backgroundColor only — never the value).
#   blue   Owner Submit only: everything else is done in OwnerVille, someone
#          needs to submit them
#   green  every box the sweep ticks (this also clears an Owner Submit blue)
# Sheets' "light blue 3" / "light green 3", the palette these tabs use by hand.
READY_BLUE = {"red": 0xCF / 255, "green": 0xE2 / 255, "blue": 0xF3 / 255}
# light red 3: NOT DONE (Megan 2026-09-21: "either done - green or not done -
# red"), whether OwnerVille shows it open or we couldn't find the person.
NOT_FOUND_RED = {"red": 0xF4 / 255, "green": 0xCC / 255, "blue": 0xCC / 255}
# light yellow 3: everything done except a background check still Pending.
BG_PENDING_YELLOW = {"red": 0xFF / 255, "green": 0xF2 / 255, "blue": 0xCC / 255}
DONE_GREEN = {"red": 0xD9 / 255, "green": 0xEA / 255, "blue": 0xD3 / 255}
# UID Request reads "RQ" -- the rep requested it, AT&T has not sent the UID
# yet. Megan 2026-11-30 first said orange, then the same night: "make the RQ in
# UID the same green color so we can see the red unsent more easily". Same
# colour as DONE_GREEN, but its own dict so the paint counts can tell them apart.
UID_RQ_GREEN = {"red": 0xD9 / 255, "green": 0xEA / 255, "blue": 0xD3 / 255}

# CHARTER CLASSROOMS, ONE WEEK'S CLASS AT A TIME (Megan, 2026-11-30: "Those
# in classroom Tiffani/MJ/Bas are being onboarded for Charter so won't need
# them", "jd is at&t", and "this should only apply for this week. the
# campaigns could be taught by different people next week").
#
# This sweep reads OwnerVille's RES-AT&T programme, so for a Charter rep its
# AT&T-only boxes can never turn green -- they sat light red as if the rep
# were behind. For a classroom listed against a chart's date:
#   * CHARTER_NA columns read "doesn't apply": painted grey, never ticked and
#     never unticked off the AT&T read (a hand tick is left as it is);
#   * Owner Submit is never pressed under RES-AT&T and its colour is left
#     alone. The press is an attestation to the AT&T campaign with no
#     unsubmit, and a Charter rep that Digi Docs also added to RES-AT&T
#     (all of Bas and Tiffani on 11/30) would otherwise be submitted there.
#
# KEYED BY THE CHART'S OWN DATE (the date row above its header), not by the
# tab and not by classroom alone: who teaches a Charter class is a fact
# about one week's class, so the same name on another week's chart is AT&T
# -- and a chart carried onto next week's tab still keeps its own date, so
# this week's Charter reps stay Charter wherever their rows sit. A week not
# listed here is all AT&T, as before.
# Digi Docs and Headshot Photo are untouched -- every rep gets those.
# SINCE 2026-11-30 THIS IS ONLY THE FALLBACK: a row's own "Campaign" cell
# decides (campaign_says_spectrum). The list still answers for a row whose
# Campaign is blank and for a tab with no Campaign column.
CHARTER_CLASSROOMS = {
    # JD ADDED 2026-12-05. Megan on 11/30 said "jd is at&t"; asked again today
    # with six JD rows carrying Campaign "Spectrum" on the chart, she said
    # *"jd for last week was spectrum"* -- so the week of 11/29 had FOUR
    # Charter classrooms, not three. Behaviour on that week was already right
    # (every row there has its own Campaign cell, and the cell wins), but this
    # list is what answers for a BLANK cell and for a tab with no Campaign
    # column at all -- so left as it was it would have onboarded a JD rep the
    # AT&T way the moment somebody left the cell empty.
    "2026-11-30": ("Tiffani", "MJ", "Bas", "JD"),
}
CHARTER_NA = _CAMP.NA_STEPS
CHARTER_NO_SUBMIT = _CAMP.NO_SUBMIT
# DIGI DOCS ON A CHARTER ROW COMES FROM CHARTER'S 4B, NEVER THE AT&T READ
# (2026-11-30: the OBCL merged "Digi Docs" and "4B Compliance" into one
# "Digi Doc / 4 B" column -- Megan: "Digi docs and 4B are the same thing").
# The RES-AT&T read must neither tick nor untick it for a Spectrum rep; the
# Charter pass (run._charter_submit) ticks it off Charter's own 4B cell.
CHARTER_OWN_READ = _CAMP.OWN_READ
# CHARTER'S OWN BOXES ARE OURS TOO (Megan 2026-12-02: "we should still update
# the tick boxes if they go green in OV"). OBCL label -> where Charter's View
# Progress shows it done: ("pill", Upload Documents pill) or ("col", header
# prefix). Spectrum rows only, tick-ON only -- a box a person ticked is never
# cleared from here. Headshot Photo has a second writer (the Headshot Bot);
# both only ever tick it on.
CHARTER_BOXES = {
    "Headshot Photo": ("pill", "photo"),
    "ID Uploaded": ("pill", "government id"),
    "BG Report Uploaded": ("pill", "background check"),
    "Privacy Notice Signed": ("pill", "privacy notice"),
    "Phone Verify": ("col", "phone verify"),
    "Email Verify": ("col", "email verify"),
    "Charter D2D Course": ("col", "charter communications"),
    "Data Security Course": ("col", "data security"),
}
# CHARTER SENT IT BACK (Megan 2026-12-02: "anytime charter comes back with a
# request we should put what they say in the 'final Status' column and not do
# anything more for them- it should also be red"). Final Status reads
# "Charter: <their note>", the cell goes red, and the dropdown comes off that
# one cell (it is strict, and would refuse the note). Once OwnerVille shows the
# rep submitted again, Final Status goes back to "Owner submitted", dropdown
# and colour restored.
SENT_BACK_PREFIX = "Charter: "
SENT_BACK_RED = {"red": 0xEA / 255, "green": 0x99 / 255, "blue": 0x99 / 255}
# WHAT OWNERVILLE SAYS ABOUT THE BACKGROUND CHECK, beside Sterling's BG Status
# (Megan 2026-12-01: "add in a column that says 'OV BG Status' because it's
# not always the same as Sterling and causes delay"). A word, not a tick --
# ov_table.ov_bg_word -- written every pass the person is read: AT&T rows off
# RES-AT&T, Spectrum rows off Charter. Three words (Megan: "NA-white /
# Pending-yellow / Passed-green"); nothing there -- a blank cell, or not on that
# programme's roster -- is NA. Charter's green means started, but reads Passed.
OV_BG_COL = "OV BG Status"
# THE OTHER THREE TABS CARRY THE COLUMN TOO, AND STAY CURRENT (Megan
# 2026-12-01, "Yes, all 4 tabs"): the rolling "D2D OBCL", "OBCL - Funnel 2
# (Tiff)" and "OBCL - Funnel 3 (Maria)", by gid (they get renamed; the gid
# stays). Written off the same rosters the pass already read for the dated
# tab -- no second trip to OwnerVille (run._ov_bg_other_tabs). Only that one
# column is ever written there.
OV_BG_OTHER_TABS = (344988760, 1607107784, 1397494961)
# HAND-SENT BUNDLES GET THEIR ATTESTATIONS TOO (Megan 2026-12-01, "Yes" to:
# "Should Lucy tick BG, drug test and service for reps whose Digi Docs were
# sent by hand?"). digi_docs ticks them only after its OWN send; the --submit
# pass now ticks whatever is still empty for an AT&T rep whose bundle is out
# (owner_submit.attest_hand_sent -- never clicks a ticked box). False = a dry
# walk that says WOULD ATTEST.
ATT_ATTEST_LIVE = True
# light gray 2: "doesn't apply to this rep".
NOT_APPLICABLE_GREY = {"red": 0xD9 / 255, "green": 0xD9 / 255, "blue": 0xD9 / 255}


def campaign_says_spectrum(value: str):
    """The row's own "Campaign" cell, which is THE answer since 2026-11-30
    (Megan: the checker "should read the new Campaign column instead" of
    the hand-kept classroom list). True = Spectrum, False = AT&T (or any
    other campaign), None = blank: no answer, so CHARTER_CLASSROOMS below
    still decides -- which is what keeps a tab without the column, or a row
    nobody has picked yet, behaving exactly as before."""
    # ONE DEFINITION, shared with the ICD Onboarding Board, which is a
    # different workbook on a different machine and was reading every
    # Spectrum rep as an AT&T rep who was behind (2026-12-05).
    return _CAMP.says_spectrum(value)


def is_charter(chart_date, classroom: str) -> bool:
    """Is this row a Charter rep in that week's class? `chart_date` is the
    date the row's chart is FOR (a date, or None when unreadable -- which is
    never Charter). Classroom match is case/space-insensitive."""
    if chart_date is None:
        return False
    key = chart_date.isoformat() if hasattr(chart_date, "isoformat") else str(chart_date)
    rooms = CHARTER_CLASSROOMS.get(key, ())
    c = " ".join((classroom or "").split()).lower()
    return bool(c) and c in {" ".join(r.split()).lower() for r in rooms}


TRUTHY = {"true", "yes", "y", "1", "x", "✓", "✔"}

# Its own browser profile: Digi Docs' 5-minute tick and the headshots tick
# drive OwnerVille on Lucy 3 too, and a shared profile wedges (2026-08-19).
BROWSER_PROFILE_DIRNAME = ".browser_profile_obcl_ov_sweep"

# The campaign every D2D new start is added under (digi_docs.config).
CAMPAIGN = "RES-AT&T"

# AUTO OWNER SUBMIT (Megan 2026-09-22) — owner_submit.py. The confirm box is an
# attestation to the campaign (Alphalete "has reviewed a criminal history
# background check ... and confirmed that it passes") with no unsubmit, so it
# ships GATED: while False, a READY person is walked up to the confirm box and
# NOT submitted — they stay BLUE on the OBCL and the log says "WOULD SUBMIT".
# Megan reviews that first dry run; only on her OK does this flip to True.
OWNER_SUBMIT_LIVE = True

# AND NOT FOR ANYBODY ELSE WITHOUT BEING SAID (2026-11-24, as the press moved
# onto the offices' own machines).
#
# `OWNER_SUBMIT_LIVE` was turned on for ALPHALETE'S OWN BOARD on 2026-09-22,
# months before an office machine could press anything. Inheriting it would
# arm, for forty offices at once, the one action in this whole chain that
# cannot be taken back: the confirm box is an attestation that a criminal
# background check was reviewed AND PASSED, and there is no unsubmit.
#
# So an office is armed one at a time, by name, here. Empty is the right
# starting value and a dry walk is the right behaviour: a READY person is
# walked up to the confirm box, nobody is submitted, they stay blue on the
# board and the log says WOULD SUBMIT -- which is how anybody checks it is
# finding the right people before it acts for them.
OWNER_SUBMIT_LIVE_OFFICES = frozenset()


def owner_submit_live(office_key: str = "") -> bool:
    """May the press really submit for this office?

    Alphalete keeps what it has had since September. Everybody else has to be
    named above, and the default answer is NO -- the gate fails closed because
    the mistake it guards against is unfixable.
    """
    key = str(office_key or "").strip().lower()
    if key in ("", "raf", "alphalete"):
        return OWNER_SUBMIT_LIVE
    return key in OWNER_SUBMIT_LIVE_OFFICES

# CHARTER (SPECTRUM) OWNER SUBMIT (Megan 2026-11-30: "we need to make sure you
# can owner submit the charter people"). Spectrum rows are looked up on THIS
# campaign, judged on Charter's own checklist (ov_table.charter_ready) and, when
# every step but Badge is done and the OBCL's BG Status says Passed, pressed
# with owner_submit.CHARTER_REQUIRED. Same attestation as AT&T -- a background
# check reviewed and PASSED, no unsubmit. LIVE since 2026-11-30 on Megan's
# "Commit, live", after six Spectrum reps were submitted by hand the same
# night on exactly this rule. False = a dry walk that says WOULD SUBMIT.
# OWNER_SUBMIT_LIVE above still has to be True as well.
CHARTER_CAMPAIGN = "Charter Communications D2D - SCI"     # OwnerVille bid 316
CHARTER_OWNER_SUBMIT_LIVE = True
# Phone Verify + Email Verify on Charter are ticked by us, not the rep (Megan
# 2026-11-30: "they are directly pulled from their resume so they are
# correct"). Live with the press above, same OK.
CHARTER_VERIFY_LIVE = True
# Charter's Background Check box ("Background Check Started on ...") is ticked
# by us for every Spectrum rep on Charter, so OwnerVille starts looking for the
# Sterling result (Megan 2026-11-30: "each time someone is added to charter -
# that this BG check gets ticked"). Not an attestation -- it starts the check,
# it says nothing about the result. False = the sweep says WOULD START only.
CHARTER_BG_START_LIVE = True

# THERE IS NO UID REQUEST GATE, and this note is here so nobody adds one back.
# A press was written on 2026-11-15 and thrown away the same day: OwnerVille's
# AT&T UID REQUEST section has NO BUTTON in it. Its own words --
#   REQUIRED ACTION: "Sales Rep has not submitted ATTUID information. Form is
#                     available by logging into Candidate Roadmap Portal"
#   COMPLETED:       "...will be sent to AT&T once the rep has been activated
#                     for SaraPlus. ATTUID may take up to 30 days to return"
# The rep submits the form themselves and the send fires off SaraPlus
# activation. uid_request.py is a READER of whose move it is, nothing more.


# WHERE THE BROWSER PROFILE LIVES. Moved here from `run.py` on 2026-11-24: it
# is a path, and it was the only thing several callers wanted out of the
# heaviest module in this package -- `run` imports gspread, so reaching for
# this constant dragged the whole sweep (and Google) onto an office machine
# that has neither. `run` re-exports it, so every existing caller is unchanged.
import pathlib as _pathlib                                  # noqa: E402

PROFILE_DIR = (_pathlib.Path(__file__).resolve().parents[2]
               / "automations" / "uploaded" / BROWSER_PROFILE_DIRNAME)
