"""Read the week's new starts out of the D2D OBCL workbook.

Source path (spell it out, per house rule):
  workbook  https://docs.google.com/spreadsheets/d/1Ez-mbROADd5aCWbLak6kQkNapb-BEk9W81n2ln6DVB4
  tab       "D2D OBCL <M>.<D>"  (the tab whose A1 holds the Monday start date)
  header    row 2
  columns   B "2ND Round Interviewer", D "Name", E "Last Name", H "Phone",
            J "Final Status"
  rows      3..end, one per scheduled new start

Tab and column are BOTH found by label, never by index -- Aisha renames the tab
every week and inserts columns mid-season.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Dict, List, Optional

from automations.recruiting_report import fill
from automations.shared import new_start_eligibility as eligibility
from automations.shared import obcl_tabs
from automations.shared.workbooks import ALL_IN_ONE_RAF

SHEET_ID = ALL_IN_ONE_RAF

# The rolling all-history tab (every new start ever), as opposed to the dated
# weekly tabs. No longer read here — its only user was phone_book(), removed
# 2026-08-23 (see the tombstone below). Kept for reference.
ROLLING_TAB = "D2D OBCL"

HEADER_ROW = 2  # 1-indexed; row 1 is the week date banner
INTERVIEWER_HEADER = "2ND Round Interviewer"
FIRST_NAME_HEADER = "Name"
LAST_NAME_HEADER = "Last Name"
PHONE_HEADER = "Phone"
STATUS_HEADER = "Final Status"
# The columns that ACTUALLY carry a decline. "Final Status" is the one this
# module read for months and it is empty on every row — the live signal is
# "Friday Confirmation" (red "Declined" / "Failed Background") with
# "BG Status : Last Checked" beside it. Aisha's weekly screenshot is a picture
# of THIS tab, so the sheet has always held it; we were reading the wrong
# column (Megan 2026-09-13: "the OBCL is what she's taking a screenshot of so
# it's def on there"). Both are optional — an older tab may not have them.
CONFIRMATION_HEADER = "Friday Confirmation"
BG_STATUS_HEADER = "BG Status : Last Checked"

# DROPPED_STATUSES REMOVED 2026-09-26. "Not actually starting Monday" is a
# FAMILY-WIDE rule and lives in automations/shared/new_start_eligibility
# (`not_starting`). This module used to carry its own set of six exact Final
# Status values while Blue Ink and Digi Docs used a longer substring list, so
# somebody Terminated / Quit / Backed Out / Adverse Action was skipped for
# documents while their interviewer was still counted as owing them a text.
#
# Don't reintroduce a bare list here: the old code tested every status cell
# against every list, which let a Final Status word block on a Friday
# Confirmation cell. `not_starting` checks each column against its own rule.


class NewStart:
    """One scheduled new start."""

    def __init__(self, interviewer: str, name: str, phone: str, status: str,
                 row: int, confirmation: str = "", bg_status: str = ""):
        self.interviewer = interviewer
        self.name = name
        self.phone = phone
        self.status = status
        self.row = row
        self.confirmation = confirmation
        self.bg_status = bg_status

    @property
    def self_assigned(self) -> bool:
        """The interviewer cell holds the NEW START'S own name.

        Nobody is their own 2nd-round interviewer. The OBCL tab carries a
        second block below the real table (rows 68+ on the 9/7 tab) where each
        person is listed against themselves; read as real assignments they
        became interviewers nobody could tag, and 8 new starts were posted in
        Slack as "needs a manual reach-out" (2026-09-06).
        """
        from automations.new_start_followup.roster import _norm
        a, b = _norm(self.interviewer or ""), _norm(self.name or "")
        if not a or not b:
            return False
        # Either direction, because the two cells spell it differently:
        # 'Anibal Delgado' against 'Anibal Delgado Rivadeneira'.
        return a == b or a.startswith(b) or b.startswith(a)

    @property
    def drop_reason(self) -> str:
        """Why they are not starting (naming the column), or "" if they are.

        The shared family rule, so this module, Blue Ink, Digi Docs and the
        Slack/Skool email all agree about who counts. Each column is checked as
        the column it is -- the old code folded all three together and tested
        every value against every list, which let a Final Status word block on
        a Friday Confirmation cell and vice versa.
        """
        return eligibility.not_starting(final_status=self.status,
                                        bg_status=self.bg_status,
                                        friday=self.confirmation)

    @property
    def dropped(self) -> bool:
        """Not actually starting Monday, so their interviewer owes no text."""
        return bool(self.drop_reason)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return "NewStart({!r}, {!r}, {!r})".format(self.interviewer, self.name, self.status)


def upcoming_monday(today: Optional[dt.date] = None) -> dt.date:
    """The Monday these new starts begin.

    The cycle runs Fri->Sun for the FOLLOWING Monday, so from any of Fri/Sat/Sun
    (and Mon itself, for a same-day re-run) we want the next Monday on or after
    today.
    """
    today = today or dt.date.today()
    ahead = (0 - today.weekday()) % 7  # 0 = Monday
    return today + dt.timedelta(days=ahead)


def find_week_tab(sheet, monday: dt.date):
    """The OBCL tab for `monday`, matched on the date in its title.

    Raises if there's no tab for that week -- silently falling back to the
    newest tab would text last week's leaders about last week's new starts.

    The title parse is shared (automations/shared/obcl_tabs). The copy that used
    to live here read month/day only, with '.' as the sole separator, so
    "D2D OBCL 9.28.26" parsed as month 28 / day 26 and the tab went invisible --
    this function would then raise on a week that was sitting right there. It
    never misfired only because no month is 28; the day a year appears in a tab
    name it would have stopped the Saturday roll call (found 2026-09-26).
    """
    by_title = {ws.title: ws for ws in sheet.worksheets()}
    want = obcl_tabs.for_week(by_title, monday)
    if want:
        return by_title[want]
    seen = ", ".join(sorted(t for _, t in obcl_tabs.dated(by_title))) or "(none)"
    raise RuntimeError(
        "No OBCL tab for the week of {}. Expected a tab named 'D2D OBCL {}.{}'. "
        "Tabs found: {}".format(monday.isoformat(), monday.month, monday.day, seen)
    )


def _col(header_row: List[str], label: str) -> int:
    """Index of `label` in the header row. Tolerates stray whitespace/newlines
    (column K's header is literally '\\nBG Status : Last Checked ')."""
    norm = [re.sub(r"\s+", " ", (h or "")).strip().lower() for h in header_row]
    want = re.sub(r"\s+", " ", label).strip().lower()
    if want in norm:
        return norm.index(want)
    raise RuntimeError(
        "OBCL column {!r} not found. Headers on row {}: {}".format(
            label, HEADER_ROW, [h for h in header_row if h]
        )
    )


def read_new_starts(monday: Optional[dt.date] = None, sheet_id: str = SHEET_ID):
    """-> (monday, tab_title, [NewStart, ...]) for the week starting `monday`."""
    monday = monday or upcoming_monday()
    sheet = fill.open_by_key(sheet_id)
    ws = find_week_tab(sheet, monday)
    grid = ws.get_all_values()
    if len(grid) < HEADER_ROW + 1:
        raise RuntimeError("OBCL tab {!r} is empty.".format(ws.title))

    header = grid[HEADER_ROW - 1]
    i_int = _col(header, INTERVIEWER_HEADER)
    i_first = _col(header, FIRST_NAME_HEADER)
    i_last = _col(header, LAST_NAME_HEADER)
    i_phone = _col(header, PHONE_HEADER)
    i_status = _col(header, STATUS_HEADER)

    def _optional_col(label):
        """Newer columns — absent on an older tab, and their absence must not
        take the read down."""
        try:
            return _col(header, label)
        except RuntimeError:
            print("[obcl] no {!r} column on this tab.".format(label))
            return -1

    i_conf = _optional_col(CONFIRMATION_HEADER)
    i_bg = _optional_col(BG_STATUS_HEADER)
    if i_bg < 0:
        # Shortened to plain "BG Status" by hand on 2026-11-30 (Megan: "I want
        # the headers to just match including the shortened BG status one").
        i_bg = _optional_col("BG Status")

    def cell(row: List[str], idx: int) -> str:
        return (row[idx] if idx < len(row) else "").strip()

    starts = []
    for n, row in enumerate(grid[HEADER_ROW:], start=HEADER_ROW + 1):
        interviewer = cell(row, i_int)
        first = cell(row, i_first)
        last = cell(row, i_last)
        if not interviewer and not first:
            # END OF THE TABLE, not a row to skip. The 9.7 tab runs to row 65
            # and then, after one blank row, carries a leftover block where
            # each person is listed against THEMSELVES in the interviewer
            # column. Walking past the blank read those as real assignments:
            # 27 names — last week's people, and leaders like Tadana
            # Manyangadze who aren't new starts at all — were posted to Raf as
            # "new starts needing a leader assigned" (Megan 2026-09-06).
            # A blank row is a boundary everywhere else in this repo; it is one
            # here too. Verified on the 9.7 tab: the first blank is row 66, and
            # the real table above it has none.
            break
        if interviewer.lower() == INTERVIEWER_HEADER.lower():
            # A repeated header row pasted into the data area (week of 8/24) —
            # not a person, and it leaked into the posted "unable to tag" list.
            continue
        name = " ".join(p for p in (first, last) if p)
        starts.append(
            NewStart(
                interviewer=interviewer,
                name=name,
                phone=cell(row, i_phone),
                status=cell(row, i_status),
                row=n,
                confirmation=cell(row, i_conf) if i_conf >= 0 else "",
                bg_status=cell(row, i_bg) if i_bg >= 0 else "",
            )
        )
    warn_if_charts_disagree(grid, starts, ws.title)
    return monday, ws.title, starts


def warn_if_charts_disagree(grid, starts, tab_title: str) -> List[str]:
    """Shout if the shared chart parser sees people this walk stopped short of.

    THE DIVERGENCE, stated plainly. Two rules for the same tab live in this
    repo, each put there by a real incident:

      * here, a BLANK ROW ENDS the table. The 9.7 tab carried a leftover block
        below one blank, and walking past it posted 27 names to Raf as new
        starts needing a leader -- last week's people and leaders who were never
        new starts (2026-09-06).
      * in `shared.obcl_charts` (and `blueink_docs.roster`), a blank row only
        PAUSES a chart; it resumes on the next row carrying a real email in that
        chart's own Email column. Deleting the person on row 17 of a 38-row
        lineup leaves a gap that looks exactly like the end, and 21 people below
        it went missing from the headshot bot (2026-09-14).

    Both rules are right about the tab they were written for, and on the live
    9.28 tab they agree exactly (63 people, one chart), so there is nothing to
    reconcile today. What is NOT acceptable is the two silently differing on
    some future Monday: this report would simply text fewer leaders and say
    nothing. So the difference is reported, not resolved -- fill and red-flag,
    per the house rule. Changing this walk to span gaps means re-arguing the
    9/6 incident, and that is Megan's call, not a quiet refactor's.
    """
    notes: List[str] = []
    try:
        from automations.shared import obcl_charts as oc
        charts = oc.find_charts(grid, first_label=FIRST_NAME_HEADER,
                                last_label=LAST_NAME_HEADER)
    except Exception as exc:  # noqa: BLE001 — a diagnostic must never break the read
        print("[obcl] couldn't cross-check the chart parser ({}).".format(exc))
        return notes

    last_seen = max((s.row for s in starts), default=HEADER_ROW)
    missed = []
    for ch in charts:
        name_col = oc.column(ch, FIRST_NAME_HEADER)
        if not name_col:
            continue
        for r in range(ch["start_row"], ch["end_row"] + 1):
            if r <= last_seen or r > len(grid):
                continue
            row = grid[r - 1]
            first = (row[name_col - 1] if name_col - 1 < len(row) else "").strip()
            if first:
                missed.append((r, first))
    if missed:
        notes.append(
            "[obcl] WARNING: the chart parser sees {} row(s) on {} BELOW the "
            "blank this walk stopped at (row {}). The two readers of this tab "
            "disagree about who is on it -- Blue Ink / Digi Docs / the headshot "
            "bot would include these people and this report will not."
            .format(len(missed), tab_title, last_seen + 1))
        for r, first in missed[:10]:
            notes.append("           row {}: {}".format(r, first))
        if len(missed) > 10:
            notes.append("           ... and {} more".format(len(missed) - 10))
    for line in notes:
        print(line)
    return notes


# phone_book() REMOVED 2026-08-23 (Megan): the Phone column on the OBCL is
# the NEW START'S number, not the interviewer's. The old "leaders were new
# starts once, so their number is on the rolling tab" name-match was a
# foot-gun — a name collision or stale row texts a brand-new hire a leader
# chase message. NEVER text a number read off this sheet. Leader numbers come
# only from the machine-local overlay (roster.load_phones — hand-entered, or
# filled from Lucy 1's Contacts via contacts.py).


def counts_by_interviewer(starts: List[NewStart]) -> Dict[str, int]:
    """How many new starts each interviewer owes a text, dropped ones excluded."""
    out = {}  # type: Dict[str, int]
    for s in starts:
        if s.dropped or s.self_assigned or not s.interviewer:
            continue
        out[s.interviewer] = out.get(s.interviewer, 0) + 1
    return out
