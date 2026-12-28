"""The onboarding board each ICD gets — one sheet per office, one tab a week.

Megan, 2026-11-08: "automate onboarding for every ICD so that things stop
getting missed." Alphalete keeps an OBCL by hand; no other office has one. This
is that board, seeded from the one thing every ICD does have — their
ApplicantStream training calendar — and filled by the automations that already
run.

The sheet is the record, so it can be opened, shared and fixed by hand like any
other. Nobody is expected to open it: the ICD sees it in the Lucy extension.

WHAT MUST NEVER HAPPEN HERE
  * a hand-typed cell overwritten. The ICD's edits beat anything automatic, and
    a seed that runs twice must leave their work exactly as it found it.
  * a tick taken OFF. A tick is evidence something happened (the OwnerVille
    sweep's rule, carried over). Things go on, never off.
  * a terminated row deleted. Hidden, yes -- deleted, no. Somebody has to be
    able to ask what happened to a person months later.
  * a row for somebody the ICD marked off coming back on the next seed. The
    calendar will still say they showed up for training; the board remembers
    that they left.

COLUMNS come from the real OBCL, read off it rather than invented -- see
resources/icd-onboarding-board-spec.md for who fills each one.
"""
from __future__ import annotations

import datetime as dt
import re
import unicodedata
from typing import Dict, Iterable, List, Optional, Sequence

from automations.shared import campaign as _CAMP

# The board every ICD gets. Taken from the real OBCL rather than invented, and
# cut to what travels: Alphalete's own workflow columns (#, 2ND Round
# Interviewer, Start Time, Badge, Telemapper / Skool / Slack / Upline Slack /
# SaraPlus / Friday Confirmation) are left off until an office asks for one. An
# empty column nobody fills is a column everybody learns to ignore. Location
# came back on 2026-11-11 because Megan asked for it -- that is the route.
# One tab per office, weeks stacked — so the week is a column, and the
# extension's week picker filters on it. Tabs-per-week would put 52 a year into
# somebody's own workbook (Megan, 2026-11-08: "add a tab to their metrics
# sheet?").
WEEK = "Week of"

#: WHICH SITTING THEY ARE SCHEDULED FOR, off the ApplicantStream calendar
#: (Megan, 2026-12-07: "their start time is on applicant stream, whatever
#: time they're scheduled"). IDENTITY, not a step: it is a fact about the
#: person read straight off the page, and nobody does it.
#:
#: It is also the join the office's orientation table needs -- Campaign,
#: Classroom and Location all hang off this one value
#: (`icd_onboarding.orientation`). Without it every row keeps a blank
#: Campaign, `shared.campaign.steps_for` gives it the AT&T ten, and the
#: seven Charter boxes are never asked of a Spectrum rep: 22 people x 7
#: columns on Raf's board on 2026-12-07, never ticked rather than ticked
#: late.
START_TIME = "Start Time"

#: THE DAY THIS PERSON STARTS, which is not the week's Monday. A week's
#: board holds people who start on different days, and until 2026-12-28 the
#: Apex record took the Monday for all of them -- a hire date that is wrong
#: for anybody who began later in the week, on a payroll record with no undo.
START = "Start"

IDENTITY: Sequence[str] = (WEEK, "Name", "Last Name", "Email", "Phone",
                           START, START_TIME)


# The ICD's own column, and the only one on the chart that needs a person.
# It also decides which printed sheet somebody lands on.
CLASSROOM = "Classroom"

# WHICH APPLICANTSTREAM FUNNEL A ROW CAME FROM, blank for the office's own.
# A new launch recruits on its own account and onboards in the host's
# OwnerVille, so one board carries people from several funnels and a leader
# reading the week cannot tell whose is whose. The seed writes this and the
# board draws a labelled divider above each funnel's block (Megan 2026-11-20:
# "if we're feeding multiple accounts into one OBCL the OBCL should have
# dividers that are labeled with that account name since they are all going
# into the 1 OV").
FUNNEL = "Funnel"

# A DIVIDER ROW carries the week, so it filters with the block it labels, and
# puts its text where a person's name is NOT -- `sheet.rows_of` keeps only
# rows with a Name or Last Name, so every reader, tick and seed steps straight
# over this and it can never be mistaken for a new start.
DIVIDER_AT = CLASSROOM


def divider_row(week_text: str, label: str) -> dict:
    """The labelled row that goes above one funnel's block."""
    return {WEEK: week_text, DIVIDER_AT: "\u2500\u2500 %s \u2500\u2500" % label}


def is_divider(row) -> bool:
    """A divider is a row with no person on it but a label in DIVIDER_AT."""
    get = row.get if hasattr(row, "get") else (lambda k, d="": d)
    if str(get("Name", "") or "").strip() or str(get("Last Name", "") or "").strip():
        return False
    return "\u2500" in str(get(DIVIDER_AT, "") or "")


# THE OTHER COLUMN A PERSON OWNS. Apex wants a gender and an ECO
# machine has nowhere to read one from: on Raf's office it comes off the sales
# board, and an ICD does not have one (Megan, 2026-11-10: "we are going to have
# to add gender to the OBCL as there won't be a sales board to read for ECO
# machines"). Pre-filled where it is clear, since
# 2026-11-18 (Megan). It is still a column a person OWNS: `gender_suggest`
# fills only the blanks whose first name is unambiguous, tints them SUGGESTED
# so an admin can see what was guessed, and never touches a cell anybody has
# typed in. Everything else stays blank on purpose -- a guess here goes onto a
# payroll record, so "no idea" has to look different from an answer. The
# ambiguous list is the load-bearing half.
GENDER = "Gender"

# AND A THIRD: WHERE THEY ARE (Megan, 2026-11-11: "this should also have a
# column for location that can be manually entered in"). Alphalete's own OBCL
# has had one all along; it was left off here until an office asked, and one
# has. Hand-typed like the other two -- an office's locations are its own and
# no system we read holds them.
LOCATION = "Location"

# WHAT THEY WERE HIRED TO SELL (Megan, 2026-12-05: "we also added onboarding
# for spectrum so that needs added in here now").
#
# Spectrum onboarding landed on the D2D OBCL between 11/30 and 12/02 and this
# board knew none of it, so a Spectrum rep read as an AT&T rep who was behind:
# Onboarding Quizzes and UID Request sat light red forever, because they are
# AT&T's steps and he will never do them.
#
# He IS still owner submitted -- on Charter's campaign, which is
# `presses.press_owner_submit`'s second walk. Owner Submit therefore stays
# one of his steps; only the two AT&T-only ones come off.
#
# HAND-PICKED, like Classroom and Location, and for the same reason: nothing
# we read holds it. A funnel is who RECRUITED them (Raf's own account, or
# Algemar Kennel El Paso) and both campaigns recruit on the same funnels, so
# `FUNNEL` cannot answer it.
#
# BLANK IS NOT AT&T. A row nobody has picked is left alone rather than
# onboarded the AT&T way: `shared.campaign.says_spectrum` answers None, and
# every caller here treats None as "no answer yet".
CAMPAIGN = _CAMP.COLUMN

# DID THEY TURN UP. The board is seeded from who is SCHEDULED to start that
# week (Megan, 2026-11-15: *"those are the ones that are actually starting in
# the office that week that we're going to be onboarded"*), so the row is there
# before Monday and showing up is a fact about a row rather than the thing that
# creates one.
#
# NOT A STEP, and deliberately not in STEPS: it is nothing anybody works
# through, so it is not a column on the printed chase sheet and not part of
# "4 of 9 done". It is also NOT a removal -- nobody is marked off the board by
# a machine for being absent on their first morning, because they may walk in
# on the Tuesday. "No Show" stays one of the reasons a PERSON picks.
SHOWED_UP = "Showed Up"

# The onboarding steps, in the order a person works through them. Every one is
# filled by an automation that already exists -- see the spec for which.
STEPS: Sequence[str] = (
    "Contact Added",
    "BG Status",
    # WHAT OWNERVILLE SAYS ABOUT THE BACKGROUND CHECK, kept apart from what
    # Sterling says. Two columns, not one, because they disagree for a while
    # and the difference is the whole point: Sterling is the truth and
    # onboarding carries on from its Passed, while OwnerVille catches up later
    # and is what actually un-greys the Owner Submit button.
    #
    # IT SITS BESIDE BG STATUS, NOT BESIDE OWNER SUBMIT (Megan, 2026-12-10:
    # "move the ov bg status to the right of BG status"). It went in on
    # 2026-11-11 "to the left of ownersubmit", which put the two background
    # check columns at opposite ends of the row -- the comparison the second
    # column exists for was a scroll apart. Adjacent, "who is waiting on the
    # lag rather than on a result" is one glance.
    "OV BG Status",
    "Digi Docs",
    "Onboarding Quizzes",
    "Blue Ink",
    "Headshot Photo",
    "UID Request",
    # CHARTER'S OWN TICK BOXES (Megan, 2026-12-02: "we should still update the
    # tick boxes if they go green in OV"). SPECTRUM ROWS ONLY -- an AT&T rep
    # reads "doesn't apply" on every one of them, exactly as a Spectrum rep
    # does on the two above (`shared.campaign.CHARTER_STEPS`).
    #
    # STEPS, where OV_GATES deliberately is not, and the difference is that
    # these are CAMPAIGN-SCOPED: no AT&T rep's "4 of 10 done" changes, and no
    # AT&T classroom's printed sheet gains a column. A Spectrum rep counts out
    # of their own list, which `steps_for` has returned per row since the
    # Campaign column arrived.
    #
    # Each name is the column the D2D OBCL chart already carries, read off it
    # rather than invented -- the same rule the rest of COLUMNS followed.
    *_CAMP.CHARTER_STEPS,
    "Owner Submit",
    "Added to APEX",
)

# WHAT OWNERVILLE IS HOLDING OWNER SUBMIT ON, and nobody could see.
#
# Megan, 2026-11-24, choosing all of them over just the drug test. Four of
# OwnerVille's gates had no column anywhere on the board -- login created,
# background check, drug test, service -- so a row whose every visible tick
# was green could be correctly stuck with nothing on screen saying why, and
# the only way to answer "why hasn't this person been owner submitted?" was to
# open OwnerVille by hand. `ov_table.missing_for_owner_submit` has known the
# answer since 2026-09-28; it just had nowhere to put it.
#
# THREE, NOT FOUR. "background check" is already on the board as
# `OV BG Status`, read verbatim off that same cell by
# `ov_table.bg_status_text`. A second column for it would be one OwnerVille
# cell under two names, which is worse than the gap it closes.
#
# NOT STEPS, deliberately, for the same reason SHOWED_UP is not one: nobody
# works through these. They are OwnerVille reporting on itself. In STEPS they
# would change every office's "4 of 10 done" to a denominator of 13 overnight
# and put three columns on the PRINTED chase sheet, whose key reads "a blank
# cell is one to tick off here" -- and nobody ticks a drug test on paper.
OV_GATES: Sequence[str] = ("Login Created", "Drug Test", "Service")

# Spliced in just BEFORE Owner Submit, which is the thing they gate, so the
# row reads in the order the hold happens. `sheet.ensure_columns` appends to
# the right on a board that already exists, so an existing office gets them at
# the far end instead -- the same way `Funnel` arrived. Position never matters:
# everything here is found by label ([[feedback_no_hardcoded_columns]]).
_BEFORE = tuple(STEPS[:STEPS.index("Owner Submit")])
_FROM = tuple(STEPS[STEPS.index("Owner Submit"):])

# THERE IS STILL NO FINAL STATUS COLUMN, and Charter's send-back did not
# change that. Megan, 2026-11-08: "I don't think that we need a final status on
# this" -- row state belongs to the panel, not to a box on the chart, and
# `test_there_is_no_final_status_column` has pinned it since.
#
# SO WHERE DOES A SEND-BACK GO? Into OWNER SUBMIT'S OWN CELL, as an ask
# (`ASK_PREFIX`), which is what that mechanism was built for: "a step that
# cannot be done until a person decides something writes what it is waiting
# for into its own column, because that column is where the leader is already
# looking". Charter asking for a correction is precisely that, it blocks
# exactly that step, and the real date lands on top of it the moment the rep
# is finally submitted -- so nothing has to clear it and no cell can go stale.
#
# What the chart needs a column for, the board already had a place for.
CHARTER_STEPS: Sequence[str] = _CAMP.CHARTER_STEPS

# GENDER IS NOT ON THE BOARD (Megan, 2026-11-24: "gender now is just assumed
# based on name and does not belong on the OBCL. It'll only come into play on
# the Apex fill"). It is the one column here nobody in the office needs to
# look at: it is not a step, nothing waits on it, and the only thing that ever
# reads it is the Apex record. So it is guessed from the first name AT THE
# MOMENT IT IS TYPED into Apex, where somebody is sitting there and can fix it,
# instead of being a column that has to be checked on a board.
#
# THE NAME STAYS, and so does `gender_suggest`: Apex calls the same guesser.
# What goes is the column, the pre-fill and the two-colour "how sure is it"
# tinting -- all of which existed to make the answer confirmable on the board,
# which is the part that is no longer wanted.
#
# NOTHING IS DELETED. `ensure_columns` only ever appends, so a board that
# already has a filled-in Gender column keeps it and its answers; it simply
# stops being written and stops being read
# ([[feedback_dont_touch_user_data]]).
COLUMNS: Sequence[str] = (tuple(IDENTITY)
                          + (FUNNEL, CAMPAIGN, CLASSROOM, LOCATION)
                          + (SHOWED_UP,) + _BEFORE + tuple(OV_GATES)
                          + _FROM)

# The columns a PERSON owns. No system we read holds any of them, so whatever
# ends up here is somebody's own answer rather than a fact we fetched.
#
# No automation writes them, and since 2026-11-24 that is true again: Gender
# was the one exception (pre-filled from the first name) and it has left the
# board entirely, so Classroom and Location are back to being the only two,
# both hand-only with no source to read. Anything that writes one of these
# still goes through `by_hand.write`, which is where the guards live.
BY_HAND: Sequence[str] = (CAMPAIGN, CLASSROOM, LOCATION)

# Which columns a machine may write. Classroom and Gender are the ICD's;
# identity is the seed's.
#
# NOT the same list as STEPS, and the difference is the point: `SHOWED_UP` and
# the `OV_GATES` are written by a machine and are not work anybody does, so
# they are writable without being counted in "4 of 10 done" or printed on the
# chase sheet. Reading this as "the steps" is what broke when the gates were
# added -- `fillers` checks every source column against THIS, because the
# question it asks is "may a machine write here", not "is this a step".
TICKS: Sequence[str] = tuple(STEPS) + (SHOWED_UP,) + tuple(OV_GATES)

# MOST steps are a TICK: written once, never changed, because the date is
# evidence that something happened and nothing is entitled to say it did not.
#
# BG Status is different. It is a STATE, and the useful thing on the board is
# which answer came back -- including the ones that are not an answer yet
# (Megan, 2026-11-09: "a status could also be Sent but not taken", "or not
# sent"). So it ADVANCES: Sent -> Taken - Pending -> Review -> Complete ->
# Passed/Failed/Unperformable, and never goes backwards. Blank means not sent.
# Both background-check columns ADVANCE rather than tick: the useful thing is
# which answer is showing, including the ones that are not an answer yet.
UID_REQUEST = "UID Request"
# RQ, OwnerVille's "Requested" with no number back from AT&T yet (Megan
# 2026-11-20: "once the uid request shows 'requested' our obcl should say
# 'RQ'; when it has a number like this it should just green check").
UID_RQ = "RQ"
# UID Request IS A STATUS, not a tick, and it has to be: `fillers.plan` writes
# a tick ONCE and never again, so a cell left reading RQ would still read RQ
# the day AT&T granted the number. Ranking it lets the date replace it, and
# only in that direction -- RQ can never pull a granted UID back.
STATUS_STEPS: Sequence[str] = ("BG Status", "OV BG Status", SHOWED_UP,
                               UID_REQUEST)
NOT_SENT = "Not sent"

# WHAT APPLICANTSTREAM SAID ABOUT THE FIRST MORNING (Megan, 2026-11-16, asked
# what should stop a send off this board: *"1 would be if they are marked no
# show in app stream"*). The training calendar's Show Up control is a radio,
# and a recruiter CHECKING No is a person stating they did not come -- which is
# a different thing from the control being untouched, and the only one of the
# two that may stop anything.
#
# So `Showed Up` carries an answer rather than a tick. Three states:
#   blank      nobody has said yet. They may still walk in on the Tuesday, and
#              nothing is allowed to read this as "did not come".
#   No Show    ApplicantStream was marked No. They are not starting.
#   a date     they turned up, and that beats an earlier No Show, because the
#              Tuesday walk-in is exactly the case the board exists to survive.
#
# Hence the ranking below rather than the background-check one: a date outranks
# No Show, and No Show outranks blank, and nothing ever goes backwards.
NO_SHOW = "No Show"


def showed_up_rank(text) -> int:
    """0 nobody has said · 1 marked No in ApplicantStream · 2 they turned up."""
    want = str(text or "").strip().lower()
    if not want:
        return 0
    return 1 if want == NO_SHOW.lower() else 2


def uid_rank(text) -> int:
    """blank 0 < RQ 1 < granted 2.

    Anything that is neither blank nor RQ is the UID itself (the board writes
    a date when OwnerVille shows a number), so it outranks RQ and nothing
    outranks it. One-way on purpose: a later read that has gone back to
    "Requested" must not erase a granted UID.
    """
    said = str(text or "").strip()
    if not said:
        return 0
    return 1 if said.upper() == UID_RQ else 2


def status_top(column: str = "") -> int:
    """The rank at which this column's scale stops advancing.

    NOT THE MAXIMUM. The background-check scale has a terminal BAND, not a
    single top value: Passed, Failed and UnPerformable all end the story, and
    UnPerformable outranks the other two only so that a second search passing
    cannot bury it (parse.RANK, 2026-12-16). Reading the maximum here made
    "Passed" unsettled, which would re-ask about every cleared check for ever.
    """
    if column == SHOWED_UP:
        return 2
    if column == UID_REQUEST:
        return 2
    from automations.bg_check_sync import parse
    return parse.RANK[parse.PASSED]


def status_settled(text, column: str = "") -> bool:
    """True when this status can no longer advance.

    A FILLED STATUS IS NOT A FINISHED ONE (Megan, 2026-12-10: people who were
    owner submitted still showed a pending OwnerVille check). "Taken -
    Pending" is the normal FIRST thing a background check says, and a reader
    that treats any non-empty cell as settled stops asking about exactly the
    people whose answer has not arrived yet -- so the cell freezes on the
    least informative value it will ever hold, and the row keeps it for ever.

    Score FAIL counts as unsettled on purpose: it sits below the terminal
    three because a Score PASS after adjudication still wins.

    Only a status we can RANK is ever called unsettled. Text this scale does
    not know says nothing about whether it will change, and treating it as
    unsettled would re-ask about a cell holding junk on every run, for ever.
    """
    said = str(text or "").strip()
    if not said:
        return False
    r = status_rank(said, column)
    if not r:
        return True
    return r >= status_top(column)


def status_rank(text, column: str = "") -> int:
    """How far along a status is. 0 = blank, or a word we do not know.

    For the two background-check columns the ranking is bg_check_sync's own, so
    the board and the OBCL agree about what counts as further along. `Showed
    Up` has its own three states and is ranked by `showed_up_rank`; pass the
    column name to get it, because "11/16/2026" means nothing to the
    background-check ranking and would score 0 there.
    """
    if column == SHOWED_UP:
        return showed_up_rank(text)
    if column == UID_REQUEST:
        return uid_rank(text)
    from automations.bg_check_sync import parse
    want = str(text or "").strip().lower()
    if not want or want == NOT_SENT.lower():
        return 0
    for name, rank in parse.RANK.items():
        if name.lower() == want:
            return rank
    return 0

# ROW STATE, not a column on the chart. Megan, 2026-11-08: "I don't think that
# we need a final status on this" -- terminating is something the ICD DOES in
# the panel (click them off, show/hide for the week), not a box anybody fills
# in. It still has to live somewhere for the row to stay hidden next time, so
# it sits past the chart's columns, written by the panel and nobody else.
TERMINATED_AT = "Terminated"

# WHY THEY CAME OFF. Megan, 2026-11-11: "when it's clicked we make them have a
# reason why". A date alone says somebody was removed and nothing about what
# happened, and the person who needs to know is reading the row weeks later.
# Kept beside the date rather than inside it, so TERMINATED_AT stays a plain
# date that everything already reading it still understands.
REMOVED_WHY = "Removed Because"

# The answers offered. A pick list first, because words that mean the same
# thing to everybody beat fifty spellings of "quit" that nothing can count
# later (Megan, 2026-11-11). The panel also offers "Other", which lets
# somebody type one -- so this is the list that is OFFERED, never a list of
# what is allowed, and anything read back may be a typed reason instead.
# "Failed BG" is here because it is the common one -- it is NOT how a failed
# check gets recorded, which is the BG Status column's job; this is only why
# the person left the board.
# "DECLINED Before Start" is somebody who told us no between being hired and
# their first day -- not a no-show, who simply never turned up, and not a
# termination, which is us (Megan, 2026-12-09).
REMOVAL_REASONS: Sequence[str] = ("Terminated", "Failed BG",
                                  "DECLINED Before Start", "No Show",
                                  "Did not show to day 1 Classroom",
                                  "Left Classroom")

# THE ONE REASON A MACHINE WRITES, and the only one (Megan, 2026-11-24: "if
# they're checked no, it'll still appear on the OBCL, but it'll be in the show
# removal section, and then it should just say no show to first day").
#
# WHY A MACHINE MAY WRITE THIS WHEN IT MAY WRITE NO OTHER REASON. The relay's
# own rule is that taking somebody off the board is a PERSON'S call, and this
# does not break it: a recruiter ticking No on the ApplicantStream radio IS a
# person saying they did not come. The machine only carries that answer across
# so nobody has to click the same fact in twice. A BLANK still means nobody has
# said yet and marks nobody off, which is the rule the whole board lives by.
#
# AND IT LIFTS ITSELF. A date arriving later outranks No Show (showed_up_rank),
# because somebody marked absent on Monday who walks in on Tuesday is the case
# this board exists to survive -- so the removal is undone on the same pass
# that writes their day. Nothing a PERSON typed is ever overwritten or cleared.
#
# NOT one of REMOVAL_REASONS on purpose: that list is what a person is OFFERED
# in the panel, and it already carries "Did not show to day 1 Classroom" for
# somebody picking by hand. Two near-identical options in one pick list is how
# a count stops meaning anything.
NO_SHOW_REASON = "No show to first day"

# THE SECOND REASON A MACHINE MAY WRITE, and it is held to the same rule.
#
# Megan, 2026-11-25: "if they aren't owner submitted in OV by the time they
# should be getting the drug test we can move them to terminated on our OBCL
# extension for that week for 'Onboarding Not Completed'".
#
# WHY THIS IS NOT THE MACHINE DECIDING SOMEBODY HAS LEFT. Owner Submit is the
# end of onboarding: it is what the whole board is working towards, and it is
# the office's OWN press. Three weeks after somebody started, an unpressed
# Owner Submit is not a lag -- every gate in front of it has had time, and the
# office has had three weeks to press it. So the board is recording a fact
# about ITSELF ("this onboarding never finished"), not a judgement about a
# person's employment, which is why the reason says exactly that and no more.
#
# IT IS WHAT MAKES THE BOARD ANSWER "IS THIS PERSON STILL HERE". Until now the
# board recorded how onboarding ENDED and never moved again, so on one real
# cohort it reported two departures where the office's sales board reported
# eight. Somebody who drifts away in week two is never owner submitted, and
# this is what turns that silence into a row the board can see.
#
# THE ADMIN STILL OVERRULES IT. Nothing a person typed is overwritten, the row
# stays on the board in the removal section, and un-terminating is a cell
# edit. Megan, in the same breath: "the person running it should be able to
# uncheck them to not send if they know they were terminated."
NOT_COMPLETED_REASON = "Onboarding Not Completed"

GREEN = {"red": 0.71, "green": 0.87, "blue": 0.66}

# WHAT A CLEARED CELL LOOKS LIKE. Clearing a value has to take the green with
# it, or the row keeps the one thing an admin reads at a glance -- a green
# block -- while the cell behind it is empty. Sheets has no "unset" through
# this API, so the fill is written back as plain white.
NO_FILL = {"red": 1.0, "green": 1.0, "blue": 1.0}

# A SUGGESTION, NOT AN ANSWER. Gender is pre-filled from the first name where
# that is clear (Megan, 2026-11-18: "Lucy fills in a suggestion; the admin
# accepts it or changes it"), and the tint is how an admin tells the two apart
# at a glance: tinted means a machine put it there and nobody has looked,
# plain means a person owns it. Same two-state idiom as Blue Ink's column.
#
# Deliberately NOT green: green on this board means a step is done, and a
# guess waiting to be checked is the opposite of done. Amber reads as "look at
# me" without reading as an error.
SUGGESTED = {"red": 1.0, "green": 0.90, "blue": 0.70}

# THE SECOND TINT: a guess we are NOT confident in (Megan, 2026-11-19:
# "this should guess all"). Every blank now gets a value, because a blank had
# to be typed anyway and saved the admin nothing -- but a name we are sure of
# and a coin flip must not look the same on a payroll record. Amber is "look at
# me"; this pink is "you have to decide this one". An admin who checks nothing
# else should check these.
UNSURE = {"red": 0.98, "green": 0.80, "blue": 0.82}


def _fold(text) -> str:
    raw = unicodedata.normalize("NFKD", str(text or ""))
    raw = "".join(c for c in raw if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", raw.lower())


# A SURNAME IS NOT ONE WORD AND A NAME IS NOT WRITTEN THE SAME TWICE.
# Sterling files a legal name, the board carries what AppStream was given,
# and the two disagree in a way exact matching cannot survive (2026-12-10):
#
#   board "<first> <A>"    vs  Sterling "<first> <A> <B>"   -- Passed, lost
#   board "<first> <A>"    vs  Sterling "<first> <A>-<B>"   -- Passed, lost
#   board "<first> <A> II" vs  Sterling "<first> <A>"       -- Passed, lost
#
# (Shapes, not names: this repository is public.)
#
# Three people showed a blank background check on a board while a Passed
# result sat in the inbox. So a person is matched on the SET of ways their
# name can be written: the whole surname, and each part of it on its own,
# with Jr/Sr/II/III dropped. Two people match when those sets overlap.
#
# This can only ever make a match where exact matching made none, and it
# refuses to choose: a name that reaches two different rows is no match at
# all, because a background check filed against the wrong person is worse
# than one that waits for somebody to place it.
NAME_SUFFIXES = frozenset({"jr", "sr", "ii", "iii", "iv", "v"})


def name_keys(first, last) -> frozenset:
    """Every fold this person's name could reasonably be written as."""
    f = _fold(first)
    parts = [t for t in re.split(r"[^A-Za-z0-9]+", str(last or "")) if t]
    kept = [t for t in parts if _fold(t) not in NAME_SUFFIXES] or parts
    folded = [_fold(t) for t in kept if _fold(t)]
    if not f and not folded:
        return frozenset()
    keys = {f + "".join(folded)}
    if len(folded) > 1:
        # "Pena Garcia" also answers to "Pena" and to "Garcia", because the
        # board may hold either half.
        for t in folded:
            keys.add(f + t)
    return frozenset(k for k in keys if k)


def name_keys_of(full) -> frozenset:
    """`name_keys` for a name that arrives as one string."""
    parts = str(full or "").split()
    if not parts:
        return frozenset()
    return name_keys(parts[0], " ".join(parts[1:]))


def row_index(rows) -> dict:
    """{key: [position, ...]} over rows, for `row_at`."""
    idx: dict = {}
    for i, r in enumerate(rows or ()):
        for k in name_keys(r.get("Name", ""), r.get("Last Name", "")):
            idx.setdefault(k, []).append(i)
    return idx


def row_at(idx: dict, rows, full_name):
    """The ONE row this name means, or None if it means none or several."""
    hits = set()
    for k in name_keys_of(full_name):
        for i in (idx or {}).get(k, ()):
            hits.add(i)
    if len(hits) == 1:
        return rows[next(iter(hits))]
    return None


# The one tab this adds to an office's existing metrics workbook.
TAB = "Onboarding"


# BOTH LIVE IN automations.shared.onboarding_week SINCE 2026-11-11, so an
# office computer can have them: office_admin.fdot needs week_start_of and
# cannot import this package, whose siblings read Google Sheets. Re-exported
# here, which is where everything already looks for them.
from automations.shared.onboarding_week import (  # noqa: E402
    week_label, week_start_of)


# Older name. Kept pointing at the same function rather than deleted, so an
# unconverted caller gets the Sunday instead of silently working a week that
# is one day out from everybody else's.
monday_of = week_start_of


def tab_name(week_start: dt.date) -> str:
    """Kept so older callers still read: the tab no longer varies by week."""
    return TAB


def person_key(row: Dict) -> str:
    """Email where there is one, else name. Email is proof; a name is a guess.

    The same rule the training-calendar reader de-duplicates on, so a person
    cannot be one row there and two here.
    """
    email = _fold(row.get("email") or row.get("Email"))
    if email:
        return "e:" + email
    return "n:" + _fold("%s%s" % (row.get("first_name") or row.get("Name") or "",
                                  row.get("last_name") or row.get("Last Name") or ""))


def name_key(row: Dict) -> str:
    """The folded name, for recognising somebody whose EMAIL was mistyped.

    Never instead of `person_key` -- only after it. Two different people
    genuinely sharing a name within one week is rare; a typo is not.
    """
    return _fold("%s%s" % (row.get("first_name") or row.get("Name") or "",
                           row.get("last_name") or row.get("Last Name") or ""))


OWN_DAY = "_own_day"


def seed_rows(people: Iterable[Dict], started: Optional[dt.date] = None) -> List[Dict]:
    """Training-calendar people -> board rows, identity columns only.

    Deliberately fills nothing else. Every other column belongs to whichever
    automation owns that step, and writing a blank here would be this module
    claiming to know something it does not. FUNNEL is identity too -- it says
    which ApplicantStream account the row came from, not how far along it is.
    """
    out = []
    for p in people:
        first = str(p.get("first_name") or "").strip()
        last = str(p.get("last_name") or "").strip()
        if not first and not last:
            continue
        out.append({
            WEEK: week_label(started) if started else "",
            "Name": first,
            "Last Name": last,
            "Email": str(p.get("email") or "").strip(),
            "Phone": str(p.get("phone") or "").strip(),
            "Start": (p.get("started") or started).strftime("%m/%d/%Y")
                     if (p.get("started") or started) else "",
            # BLANK WHEN THE CALENDAR DID NOT SAY. A guessed sitting picks a
            # campaign, and a wrong campaign hides seven boxes.
            START_TIME: str(p.get("start_time") or "").strip(),
            # WHOSE DAY THIS IS. True only when the person's OWN start day was
            # read -- off the training calendar -- and False when it is the
            # week's Sunday standing in for a day nobody could read. Not a
            # board column: `_line` drops any key the layout has no column
            # for, so it never reaches a cell. `merge` needs it, because
            # correcting a real start day with a placeholder is worse than
            # leaving it alone, and the names-only pass carries the
            # placeholder for everybody ([[feedback_empty_means_proven_zero]]).
            OWN_DAY: bool(p.get("started")),
            # Which funnel brought them. Identity, not a step: it is a fact
            # about where the row came from, and it is what the divider above
            # their block is labelled with.
            FUNNEL: str(p.get(FUNNEL) or "").strip(),
        })
    return out


def for_week(rows: List[Dict], week_start: dt.date) -> List[Dict]:
    """Just this week's rows. The tab holds every week the office has had."""
    want = week_label(week_start)
    return [r for r in rows if str(r.get(WEEK) or "").strip() == want]


def marked_off(row: Dict) -> bool:
    """Has somebody taken this row off the board?

    THE ONE PLACE THIS IS ASKED. Every writer has to skip these rows, and
    before 2026-12-08 each one spelled the test itself -- which is how three
    of them ended up not spelling it at all. `fillers.plan` had it, so a tick
    was planned for the right person and then written by name onto EVERY row
    carrying that name, marked off or not: Raf's board, 2026-12-08, where one
    new start's duplicate rows had been marked off the day before and all nine
    took `Showed Up` and `Contact Added` anyway.

    The removal section is part of the board and is meant to be INERT -- the
    row is still there to answer what happened to somebody months later, and
    nothing a machine does should change it again (see `mark_removed`).
    """
    return bool(str(row.get(TERMINATED_AT) or "").strip())


def live(rows: Iterable[Dict]) -> List[Dict]:
    """The rows a machine may still write to: everything not marked off.

    NOT folded into `for_week`, on purpose. The panel, the chase sheet and
    `merge` all need the marked-off rows -- `merge` specifically, because a
    row somebody took off the board is what stops the seed adding them back.
    Only the WRITERS narrow to this.
    """
    return [r for r in rows if not marked_off(r)]


def weeks_on(rows: List[Dict]) -> List[str]:
    """Every week the tab holds, newest first -- what the picker offers."""
    seen = {str(r.get(WEEK) or "").strip() for r in rows}
    seen.discard("")
    def key(label):
        try:
            return dt.datetime.strptime(label, "%m/%d/%Y")
        except ValueError:
            return dt.datetime.min
    return sorted(seen, key=key, reverse=True)


def merge(existing: List[Dict], fresh: List[Dict]) -> Dict:
    """What a re-seed should do, without touching a sheet.

    Returns {"add": [rows], "keep": n, "left": [keys], "moved": [...]} --
      * add  : people on the calendar who are not on the board yet
      * keep : rows already there, which are NOT rewritten
      * left : rows the ICD marked terminated, which stay marked
      * moved: rows whose START DAY the calendar now gives differently

    A person the ICD marked off does NOT come back, even though the calendar
    still says they showed up for training. That is the whole reason the board
    exists: the calendar cannot know they left.

    A MOVED START IS THE ONE CORRECTION THIS MAKES. Everything else about a row
    already on the board is left alone, but the start day is read by things
    that act on it: Blue Ink goes out two days before it and the welcome email
    names the day in words, so a row still carrying last week's day mails a
    real person a date that has passed (Megan, 2026-11-23, choosing this over
    a fresh row: "update Start and Week only"). Nothing else on the row is
    offered -- not a tick, not a step column, not a note.

    Only ever from the person's OWN day (`OWN_DAY`). The scheduled-row read
    gives no date and falls back to the week's Sunday, which every names-only
    pass carries for everybody; writing that back would wipe the real day the
    calendar walk found and replace it with a placeholder.
    """
    seen, by_name = {}, {}
    for r in existing:
        seen[person_key(r)] = r
        nk = name_key(r)
        if nk:
            by_name.setdefault(nk, r)
    add, left, moved = [], [], []
    for r in existing:
        if str(r.get(TERMINATED_AT) or "").strip():
            left.append(person_key(r))

    def _moved(held, r):
        """Record a start day the calendar now gives differently, or nothing."""
        if not r.get(OWN_DAY):
            return                      # the week's Sunday, not their day
        day = str(r.get("Start") or "").strip()
        if not day or day == str(held.get("Start") or "").strip():
            return
        # A terminated row is not corrected: it is a record of somebody who
        # left, and the calendar is not entitled to edit that.
        if str(held.get(TERMINATED_AT) or "").strip():
            return
        moved.append({"row": held, "was": str(held.get("Start") or "").strip(),
                      "Start": day, WEEK: week_label(week_start_of(
                          dt.datetime.strptime(day, "%m/%d/%Y").date()))})

    for r in fresh:
        if person_key(r) in seen:
            _moved(seen[person_key(r)], r)
            continue
        # THE NAME IS A SECOND LOOK, because an email can be mistyped. One
        # new start is on two of Raf's funnels as `...@icloud.co` and
        # `...@icloud.com`, one letter apart, so keying on the address alone
        # made her two people and put her on the board twice -- one row
        # carrying eight finished steps and the other none. Fixed in the
        # seed's own loop first, which was the wrong layer: the duplicate is
        # between the calendar and the rows ALREADY THERE, and this is what
        # decides that (2026-11-21).
        if name_key(r) and name_key(r) in by_name:
            _moved(by_name[name_key(r)], r)
            continue
        add.append(r)
    return {"add": add, "keep": len(existing), "left": left, "moved": moved}


def visible(rows: List[Dict], *, show_terminated: bool = False) -> List[Dict]:
    """What the extension shows. Terminated rows are HIDDEN, never dropped.

    Megan asked for a show/hide for the week, so the rows stay in the sheet and
    this decides what is on screen -- the difference between hiding somebody
    and losing the record of them.
    """
    if show_terminated:
        return list(rows)
    return [r for r in rows if not str(r.get(TERMINATED_AT) or "").strip()]


ASK_PREFIX = "NEEDS: "
# ASKED FOR, NOT YET DONE. The panel writes this the moment somebody requests
# a step, so the request survives a refresh and a second person looking at the
# same board sees it is already in hand. It is an ASK, not an answer: the real
# date lands on top of it when the step actually runs.
QUEUED_PREFIX = "QUEUED: "
NOT_ANSWERS = (ASK_PREFIX, QUEUED_PREFIX)


def is_ask(text) -> bool:
    """Is this cell an ASK rather than an answer?

    A step that cannot be done until a person decides something writes what it
    is waiting for into its own column, because that column is the only
    surface the leader reads. `fillers.ALERT_PREFIX` is ASK_PREFIX, and
    `fillers.is_alert` is this function -- defined here because both the
    planning side and the WRITING side have to agree, and board.py is the one
    module fillers and sheet can both import.
    """
    return str(text or "").strip().startswith(NOT_ANSWERS)


def answered(text) -> bool:
    """Does this cell hold a real answer? An ask does not count.

    THIS IS WHAT STOPS AN ASK WEDGING A STEP SHUT. The ask was always meant to
    be written over by the real date "the moment the step actually runs"
    (fillers, 2026-11-15), and `plan` honoured that -- but `tick_plan` and
    `write_step` both decided "already done" on the cell being non-empty, so
    they planned the write and then refused it. Measured 2026-11-22: plan
    asked for the date, write_step wrote 0. Anybody carrying a NEEDS: cell
    could never have that step ticked at all.
    """
    return bool(str(text or "").strip()) and not is_ask(text)


def tick_plan(rows: List[Dict], column: str, names: Iterable[str]) -> List[int]:
    """Which row numbers to tick for `column`, 0-based into `rows`.

    ON ONLY. A row already ticked is left alone rather than rewritten, and a
    row NOT in `names` is never cleared -- a tick is evidence that something
    happened, and nothing here is entitled to say it did not. A cell holding
    only an ASK is still outstanding -- see `answered`.

    AND NEVER A ROW SOMEBODY MARKED OFF -- `marked_off`. `names` is a list of
    PEOPLE, and two rows can carry one name, so "who did we decide about" and
    "which cells get written" are not the same question.
    """
    if column not in TICKS:
        raise ValueError(
            "%r is not a column a machine may write. The steps are: %s"
            % (column, ", ".join(TICKS)))
    want = {_fold(n) for n in names}
    out = []
    for i, r in enumerate(rows):
        if marked_off(r):
            continue                  # the removal section is inert
        who = _fold("%s%s" % (r.get("Name", ""), r.get("Last Name", "")))
        if who in want and not answered(r.get(column)):
            out.append(i)
    return out


UNASSIGNED = "No classroom yet"


def is_spectrum(row: Dict):
    """Is this row a Spectrum rep? True / False / None if nobody has picked.

    None is the answer that matters: a blank Campaign cell is no answer, and
    nothing here is allowed to read it as AT&T. Every caller treats None the
    way it treated the world before the column existed.
    """
    return _CAMP.says_spectrum(row.get(CAMPAIGN))


def steps_for(row: Dict) -> List[str]:
    """The steps THIS person actually has, which is not always all of them.

    A Spectrum rep never does Onboarding Quizzes or UID Request -- they are
    AT&T's, and on the D2D OBCL they read "doesn't apply" rather than sitting
    light red as though he were behind (`shared.campaign.NA_STEPS`). Counting
    them against him is the same mistake in arithmetic: "6 of 10 done" for
    somebody who has finished everything there is.

    IT CUTS BOTH WAYS since 2026-12-05: an AT&T rep does none of Charter's
    tick boxes, so those do not count against him either. Each row's
    denominator is its own campaign's list.

    Only when the campaign cell SAYS Spectrum. Blank keeps the AT&T ten,
    which is what every row was before the column existed.
    """
    return _CAMP.steps_for(STEPS, row.get(CAMPAIGN))


def remaining(row: Dict) -> List[str]:
    """The steps this person still has outstanding, in the order they come.

    A step counts as done only if there is something in its cell. A blank is a
    gap, never a quiet zero -- the whole point of the board is that things stop
    getting missed, and a step nobody can see is a step nobody chases.
    """
    return [c for c in steps_for(row)
            if not str(row.get(c) or "").strip()]


def classroom_of(row: Dict) -> str:
    return str(row.get(CLASSROOM) or "").strip() or UNASSIGNED


def room_key(name: str) -> str:
    """What makes two typed classrooms THE SAME ROOM.

    Megan, 2026-11-09: "classrooms would be a free type field and then group
    the same ones together for a print." Free typing means the same room is
    typed four ways in a week -- "Tuesday AM", "tuesday am", " Tuesday AM ",
    "Tuesday  AM" -- and grouping on the raw string prints four sheets for one
    classroom, each holding part of the register. Checked: it did.

    So case and spacing are ignored for GROUPING. The spelling is not changed:
    whichever way it was typed first is what gets printed, because the ICD's
    own wording is the heading the leader recognises.
    """
    return " ".join(str(name or "").split()).strip().lower()


def _printed_steps(row: Dict) -> Dict[str, str]:
    """{step: the cell, or "NA" where this campaign does not have it}."""
    mine = set(steps_for(row))
    out = {}
    for c in STEPS:
        said = str(row.get(c) or "").strip()
        out[c] = said or ("" if c in mine else _CAMP.NA)
    return out


def sheets(rows: List[Dict], *, show_terminated: bool = False) -> List[Dict]:
    """One printed sheet per classroom. Megan, 2026-11-08: "one printed sheet
    per classroom ... breaks it down super simple of what's remaining for who."

    Returns [{classroom, people: [{name, remaining, done, total}], ...}],
    classrooms in name order with the unassigned pile LAST -- it is a job to do,
    not a classroom, and it should not head the stack of printouts.

    Anybody finished is still listed, with nothing remaining. Dropping them
    would make the sheet say somebody left rather than somebody is done.
    """
    out: Dict[str, List[Dict]] = {}
    shown: Dict[str, str] = {}          # group key -> the spelling to print
    for r in visible(rows, show_terminated=show_terminated):
        left = remaining(r)
        room = classroom_of(r)
        key = room_key(room)
        shown.setdefault(key, room)
        out.setdefault(key, []).append({
            "name": ("%s %s" % (r.get("Name", ""), r.get("Last Name", ""))).strip(),
            "remaining": left,
            "done": len(steps_for(r)) - len(left),
            "total": len(steps_for(r)),
            "terminated": bool(str(r.get(TERMINATED_AT) or "").strip()),
            # Every step, not only the outstanding ones. The printed sheet is a
            # GRID like the OBCL it came from, so it needs the full row -- a
            # leader reading down a column wants to see the ticks as well as
            # the gaps.
            #
            # A STEP THIS PERSON DOES NOT HAVE READS "NA", never blank. Keyed
            # by the full STEPS so the grid stays rectangular across a mixed
            # classroom, but a blank cell on this sheet means "one to tick off
            # here" -- so leaving AT&T's quizzes blank on a Spectrum rep, or
            # Charter's seven boxes blank on an AT&T rep, prints seventeen
            # columns of work that nobody owes. Grey "NA" is what the chart
            # itself shows (`obcl_ov_sweep.config.NOT_APPLICABLE_GREY`).
            #
            # A cell somebody TICKED BY HAND is shown as it is, even on a step
            # that does not apply: their answer is not overwritten by ours
            # ([[feedback_dont_touch_user_data]]).
            "steps": _printed_steps(r),
            # OwnerVille's own gates, apart from the steps so that nothing
            # counting `steps` starts counting these: they are the answer to
            # "why is Owner Submit still grey", not work anybody does.
            "gates": {c: str(r.get(c) or "").strip() for c in OV_GATES},
        })
    nokey = room_key(UNASSIGNED)
    named = sorted((k for k in out if k != nokey), key=lambda k: shown[k].lower())
    order = named + ([nokey] if nokey in out else [])
    return [{
        "classroom": shown[k],
        "people": sorted(out[k], key=lambda p: (-len(p["remaining"]), p["name"])),
        "outstanding": sum(len(p["remaining"]) for p in out[k]),
        "everyone_done": all(not p["remaining"] for p in out[k]),
    } for k in order]


def print_text(pages: List[Dict]) -> str:
    """The sheets as plain text — for a preview, and for reading a diff.

    Each person's outstanding steps are a BULLETED CHECKLIST, one per line, so
    somebody can tick them off on paper (Megan, 2026-11-08). A comma-separated
    run of nine steps is not something anybody checks off.
    """
    out = []
    for p in pages:
        out.append(p["classroom"].upper())
        out.append("=" * len(p["classroom"]))
        for who in p["people"]:
            band = band_of(who)
            if not who["remaining"]:
                out.append("  %s — DONE" % who["name"])
            else:
                out.append("  %s   (%d of %d done)  [%s]"
                           % (who["name"], who["done"], who["total"], band.upper()))
                out.extend("     [ ] %s" % s for s in who["remaining"])
            out.append("")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


# How far along somebody is, as a word AND a colour. The word matters: these
# get printed, and a sheet that only says it in colour says nothing on a mono
# printer or to anyone who cannot pick the shades apart.
#
#   done   — nothing left
#   close  — 1-2 steps to go
#   behind — 3 or more, and the reason somebody is chasing
BANDS = (("done", 0), ("close", 2), ("behind", 10 ** 6))

BAND_COLOUR = {
    "done":   {"ink": "#1e6b34", "wash": "#E6F4EA"},
    "close":  {"ink": "#7a5a00", "wash": "#FFF6DB"},
    "behind": {"ink": "#8a1c13", "wash": "#FDECEA"},
}


APEX_STEP = "Added to APEX"


def band_of(person: Dict) -> str:
    """'done' / 'close' / 'behind' for one person on a sheet.

    APEX DOES NOT DECIDE WHETHER SOMEBODY IS FINISHED. Adding new starts to
    Apex is an admin pressing a button, which Megan does Thursday or Friday
    (2026-12-09: "Apex doesn't happen until Thursday or Friday, so they
    wouldn't have been sent yet or checked"). Counted here it is outstanding
    for EVERY person EVERY week until that button is pressed, so nobody could
    read 'done' on a Mon-Wed -- which is how a board holding 14 finished
    people came to say "0 fully done".

    It stays in `remaining`, so the printed sheet still carries its checkbox
    and "outstanding" still counts it. It is only kept from deciding the band,
    and `board.js` keeps the same rule so the screen and the sheet agree --
    `test_the_bands_match_the_printout` is what holds the two together.
    """
    left = len([s for s in (person.get("remaining") or ())
                if s != APEX_STEP])
    for name, upto in BANDS:
        if left <= upto:
            return name
    return "behind"


# How a step's cell reads on the grid. The OBCL carries dates and words in
# these cells, not just a tick -- "Passed" in BG Status is the thing somebody
# wants to see -- so a short value is printed as-is and a date becomes a tick.
def cell_text(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    dated = len(text) == 10 and text[2] == "/" and text[5] == "/"
    return "✓" if dated or text.upper() == "TRUE" else text


# How each step is HEADED on the printed sheet and in the panel. Spelled out,
# never abbreviated (Megan, 2026-11-09: "we need it to say 'contact added / BG
# status / UID requested / Added to Apex'") -- the leader reading down a column
# has to know what they are ticking, and "UID" or "APEX" on its own does not
# say it. The column NAMES on the sheet stay as the OBCL writes them, because
# they are what every tick is looked up by; this is only what gets printed.
SHORT = {
    "Contact Added": "Contact Added",
    "BG Status": "BG Status",
    "Digi Docs": "Digi Docs",
    "Onboarding Quizzes": "Onboarding Quizzes",
    "Blue Ink": "Blue Ink",
    "Headshot Photo": "Headshot Photo",
    "UID Request": "UID Requested",
    "Owner Submit": "Owner Submit",
    "Added to APEX": "Added to Apex",
}

PRINT_CSS = """
 @page { margin: 10mm; size: landscape; }
 body { font: 10pt/1.3 -apple-system, Helvetica, Arial, sans-serif; color: #111; }
 .sheet { page-break-after: always; }
 .sheet:last-child { page-break-after: auto; }
 h1 { font-size: 18pt; margin: 0 0 2pt; }
 .sub { color: #555; font-size: 9.5pt; margin-bottom: 9pt; }
 table { border-collapse: collapse; width: 100%; }
 th, td { border: 0.8pt solid #999; padding: 4pt 5pt; }
 thead th { background: #0f5c4d; color: #fff; font-size: 8.5pt; font-weight: 700;
            text-align: center; line-height: 1.15; vertical-align: bottom; }
 thead th.nm { text-align: left; width: 22%; }
 tbody td { height: 20pt; text-align: center; font-size: 10pt; }
 tbody td.nm { text-align: left; font-weight: 600; white-space: nowrap; }
 tbody tr:nth-child(even) td { background: #FAFAFA; }
 /* A ticked cell is washed green and a blank one is left empty to be ticked by
    hand -- the leader is holding a pen, so the box has to be enterable. */
 td.on { background: #E6F4EA !important; color: #1e6b34; font-weight: 700; }
 td.val { font-size: 8.5pt; font-weight: 600; }
 /* How far along somebody is, read off the name cell: it still says it in a
    word, so the sheet works out of a black-and-white printer. */
 td.nm span { font-weight: 400; font-size: 8pt; letter-spacing: .04em;
              text-transform: uppercase; margin-left: 5pt; }
 .b-done   td.nm { border-left: 4pt solid #1e6b34; }
 .b-close  td.nm { border-left: 4pt solid #7a5a00; }
 .b-behind td.nm { border-left: 4pt solid #8a1c13; }
 .t-done { color: #1e6b34; } .t-close { color: #7a5a00; } .t-behind { color: #8a1c13; }
 .key { font-size: 8.5pt; color: #555; margin: 8pt 0 0; }
 .key span { margin-right: 14pt; }
 .sw { display: inline-block; width: 9pt; height: 9pt; border-radius: 2pt;
       vertical-align: -1pt; margin-right: 4pt; }
"""


def print_html(pages: List[Dict], *, week: str = "") -> str:
    """One printable page per classroom, laid out like the OBCL it came from.

    Megan, 2026-11-09: *"I want it to mimic Raf's OBCL in look — that should be
    what a printed page the leader that's running the classroom gets to do a
    checklist."* So it is a GRID: a row per person, a column per step, ticks in
    the cells and blanks left open to be filled in by hand. The OBCL is the
    thing leaders already read; a sheet shaped like it needs no explaining.

    Landscape, because nine step columns beside a name do not fit down a
    portrait page at a size anybody can read across a classroom.
    """
    def esc(t):
        return (str(t).replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;"))

    parts = ["<!doctype html><meta charset='utf-8'>",
             "<title>Onboarding%s</title>" % (" — " + esc(week) if week else ""),
             "<style>%s</style>" % PRINT_CSS]
    for p in pages:
        parts.append("<div class='sheet'>")
        parts.append("<h1>%s</h1>" % esc(p["classroom"]))
        bits = [esc(week)] if week else []
        bits.append("%d people" % len(p["people"]))
        bits.append("%d still to do" % p["outstanding"] if p["outstanding"]
                    else "everything done")
        parts.append("<div class='sub'>%s</div>" % " · ".join(bits))
        parts.append("<table><thead><tr><th class='nm'>Name</th>")
        parts.extend("<th>%s</th>" % esc(SHORT.get(c, c)) for c in STEPS)
        parts.append("</tr></thead><tbody>")
        for who in p["people"]:
            band = band_of(who)
            parts.append("<tr class='b-%s'>" % band)
            parts.append("<td class='nm'>%s<span class='t-%s'>%s</span></td>"
                         % (esc(who["name"]), band,
                            "done" if band == "done"
                            else "%d/%d" % (who["done"], who["total"])))
            for c in STEPS:
                text = cell_text((who.get("steps") or {}).get(c, ""))
                klass = "on" if text == "✓" else ("on val" if text else "")
                parts.append("<td class='%s'>%s</td>" % (klass, esc(text)))
            parts.append("</tr>")
        parts.append("</tbody></table>")
        parts.append(
            "<div class='key'>"
            "<span><i class='sw' style='background:#1e6b34'></i>done</span>"
            "<span><i class='sw' style='background:#7a5a00'></i>close — 1-2 left</span>"
            "<span><i class='sw' style='background:#8a1c13'></i>behind — 3+</span>"
            "<span>A blank cell is one to tick off here.</span>"
            "</div>")
        parts.append("</div>")
    return "\n".join(parts)
