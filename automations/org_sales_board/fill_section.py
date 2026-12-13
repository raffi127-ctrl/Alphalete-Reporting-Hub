"""Generic daily-section fill engine for the Alphalete ORG Sales Board.

Every daily section on the board has the SAME shape (confirmed on the
sandbox 2026-05-31):

  <header row>   A=<Section Name>  C..I = Monday..Sunday   J = RUNNING
                 WEEK TOTALS  K = LAST WEEK'S TOTALS  L = PREVIOUS WEEK'S
  <day-num row>  C..I = day-of-month (25 26 27 28 29 30 31)
  <ICD rows>     A=rank  B=<ICD name>  C..I = per-day values  J = running
  <Totals row>   A='Totals'
  <Last Week / Prior Week / 2 Weeks Prior / 3 Weeks Prior comparison rows>

This module fills ONE section, write-once / apply-many:
  • find the section by its col-B / col-A header label (rows DRIFT — never
    hardcode; [[feedback_no_hardcoded_columns]])
  • map each pull date → the day column by matching the day-of-month row
    (handles Mon–Sun AND Frontier's Sun–Sat automatically, since we match
    the actual day number, not weekday position)
  • DAILY sections are SHEET-DRIVEN: fill every listed ICD, 0 if absent
    from the pull, never transcribe the source's name list
  • Running Week Total = a live =SUM() formula over that ICD's day cells
    (never a hardcoded number)
  • fills every COMPLETED day of the section's week — a day nobody sold on
    is a 0, not a blank, and only a source that ANSWERED (even with an empty
    week) gets zeros written for it. Today + future days stay blank

The Product Summary / RAF ORG blocks + the leaderboard are FORMULA-DRIVEN
and are NOT touched here (see run.py / the recipe).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from automations.focus_office_att.aliases import (
    alias_to_canonical,
    load_aliases,
)
from automations.alphalete_org_report.tableau_http import _norm_owner

WEEKDAY_ORDER = ["monday", "tuesday", "wednesday", "thursday",
                 "friday", "saturday", "sunday"]
WEEKDAYS = set(WEEKDAY_ORDER)
RUNNING_TOTAL_HDR = "running week totals"
TOTALS_ROW_LABEL = "totals"


# --------------------------------------------------------------- config

@dataclass(frozen=True)
class SectionSpec:
    """One daily section: its sheet header label + which pulled metric
    feeds it."""
    label: str            # col-A header on the daily section (e.g. 'Retail NL')
    metric: str           # Measure Name in the pull (e.g. 'Wireless Lines')
    # Does this section's source publish a day late? A day-behind section's
    # most recent completed day is legitimately not out yet, so it must NOT be
    # zero-filled at 4am (the 14:30 catchup brings it). None = resolve it from
    # data_gate.LAGGING_SECTIONS, which is the list that already answers this
    # question for the email gate — so a caller that knows nothing about
    # lagging sources (new_owners.hook, all_campaigns_board) still gets it
    # right. Pass True/False to override (tests do).
    day_behind: Optional[bool] = None


class EmptyPull(dict):
    """A pull that is empty because the SOURCE SAID SO — the view rendered and
    had no rows — as opposed to `{}`, which is also what a dead custom view, an
    expired session and a failed download leave behind.

    The difference decides whether a completed day is written as 0 or left
    alone, so it cannot be inferred from the value: an adapter that has SEEN
    Tableau answer "no rows for this week" returns EmptyPull(), and only then
    does a section with no sales get its zeros (Eve 2026-09-08). It is a dict,
    so every consumer — len(), .keys(), iteration, `if pull:` — behaves exactly
    as it did.
    """


class PartialPull(dict):
    """A pull that knows through WHICH DAY its source has published. Spectrum
    (2026-12-13) runs two to seven days behind, so "a completed day with no
    rows = 0" would write zeros nobody sold; days after `through` are blank."""

    def __init__(self, data, through: dt.date):
        super().__init__(data)
        self.through = through


# Retail NL + Retail Internet both come from the ONE SARA pull.
RETAIL_NL = SectionSpec(label="Retail NL", metric="Wireless Lines")
RETAIL_INTERNET = SectionSpec(label="Retail Internet", metric="Internet")


# --------------------------------------------------------------- helpers

def _col(n: int) -> str:
    """1-indexed column number → A1 letter."""
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _cell(grid: List[List[str]], r0: int, c0: int) -> str:
    """0-indexed cell read, safe past ragged row ends."""
    if 0 <= r0 < len(grid) and 0 <= c0 < len(grid[r0]):
        return (grid[r0][c0] or "").strip()
    return ""


@dataclass
class SectionAnchor:
    header_row: int                    # 1-indexed
    daynum_row: int                    # 1-indexed
    totals_row: int                    # 1-indexed ('Totals')
    day_col_by_daynum: Dict[int, int]  # day-of-month → 1-indexed col
    running_total_col: int             # 1-indexed (J)
    icd_rows: Dict[str, int]           # sheet ICD name → 1-indexed row
    first_weekday: int = 0             # weekday index (Mon=0…Sun=6) of the
    #   section's LEFTMOST day column. Almost every section runs Mon–Sun (0),
    #   but Frontier runs SUN–SAT (6): its week is a day to the left of the
    #   board's reporting week, so "yesterday" on a Monday is genuinely not on
    #   it yet. Anything asking "should this day have a column?" has to read
    #   this or it flags a healthy Sun–Sat section every Monday.

    @property
    def first_day_col(self) -> int:
        return min(self.day_col_by_daynum.values())

    @property
    def last_day_col(self) -> int:
        return max(self.day_col_by_daynum.values())


def find_daily_section(grid: List[List[str]], label: str) -> SectionAnchor:
    """Locate a daily section by its header label. The daily-section header
    is the row whose col A == label AND that carries the 'RUNNING WEEK
    TOTALS' column header — this disambiguates it from the leaderboard
    mini-section (same col-A label) and the Product Summary (col B)."""
    label_l = label.strip().lower()
    header_row = None
    for i, row in enumerate(grid):
        if (_cell(grid, i, 0).lower() == label_l
                and any(c.strip().lower() == RUNNING_TOTAL_HDR
                        for c in row)):
            header_row = i + 1
            break
    if header_row is None:
        raise ValueError(
            f"Daily section '{label}' not found (no col-A header row with a "
            f"'RUNNING WEEK TOTALS' column).")

    hdr = grid[header_row - 1]
    # Day columns = the contiguous run of weekday-named header cells.
    day_cols = [i + 1 for i, c in enumerate(hdr)
                if c.strip().lower() in WEEKDAYS]
    run_col = next((i + 1 for i, c in enumerate(hdr)
                    if c.strip().lower() == RUNNING_TOTAL_HDR), None)
    if not day_cols or run_col is None:
        raise ValueError(
            f"Section '{label}' header missing day columns or running-total "
            f"column. Header row {header_row}: {hdr}")

    # Day-of-month numbers sit in the row directly below the header.
    daynum_row = header_row + 1
    day_col_by_daynum: Dict[int, int] = {}
    for c in day_cols:
        raw = _cell(grid, daynum_row - 1, c - 1)
        if raw.isdigit():
            day_col_by_daynum[int(raw)] = c
    if not day_col_by_daynum:
        raise ValueError(
            f"Section '{label}' day-number row {daynum_row} had no integer "
            f"day cells under the weekday headers.")

    # ICD rows run from below the day-number row to the 'Totals' row.
    totals_row = None
    icd_rows: Dict[str, int] = {}
    for r in range(daynum_row + 1, len(grid) + 1):
        a = _cell(grid, r - 1, 0).lower()
        b = _cell(grid, r - 1, 1)
        if a == TOTALS_ROW_LABEL:
            totals_row = r
            break
        if b:
            icd_rows[b] = r
    if totals_row is None:
        raise ValueError(
            f"Section '{label}' has no 'Totals' row after row {daynum_row}.")

    first_weekday = WEEKDAY_ORDER.index(
        _cell(grid, header_row - 1, min(day_cols) - 1).strip().lower())

    return SectionAnchor(
        header_row=header_row, daynum_row=daynum_row, totals_row=totals_row,
        day_col_by_daynum=day_col_by_daynum, running_total_col=run_col,
        icd_rows=icd_rows, first_weekday=first_weekday)


def section_week(anchor: SectionAnchor,
                 today: Optional[dt.date] = None) -> List[dt.date]:
    """The 7 dates this section's own columns should be carrying.

    The board's reporting week is Mon–Sun and rolls on Tuesday, but a section
    can start on a different weekday — Frontier runs SUN–SAT — and then its
    week sits offset from the reporting week rather than lagging behind it. On
    Mon 8/10 the Mon–Sun sections carry 8/3–8/9 while Frontier correctly
    carries 8/2–8/8; both roll together on Tuesday.

    So: take the reporting week's Monday and shift by the section's own start
    weekday, choosing the NEAR side (Sun-start = the Sunday before, not six
    days after) so the span still straddles the same rollover.
    """
    from automations.org_sales_board import week as _wk
    monday = _wk.reporting_monday(today or dt.date.today())
    offset = anchor.first_weekday - (7 if anchor.first_weekday > 3 else 0)
    start = monday + dt.timedelta(days=offset)
    return [start + dt.timedelta(days=i) for i in range(7)]


def daynum_row_values(start: dt.date, days: int = 7) -> List[int]:
    """The day-of-month numbers a section's day-number row should carry for the
    week beginning `start`.

    LITERALS ON PURPOSE. Both tabs of the 1IpDs2 workbook shipped their
    day-number row as a chain — one literal in col C and `=<prev cell>+1`
    across D..I — and that chain CANNOT CROSS A MONTH END: 31 + 1 = 32. Every
    week that straddles one puts the whole row on day numbers no date can
    match, `find_daily_section` maps nothing, and the fill drops the day
    (Eve 2026-09-02: the week of Mon 8/31 read 31 32 33 34 35 36 37 and SEVEN
    sections dropped 9/1 — the board did not post). The chain is also why a
    human ends up typing a number over one of those cells at every month end,
    which is the OTHER failure — it freezes that day and all the ones after it
    on last week's dates ([[project_board-daynum-chain-frozen-drops-days]],
    2026-08-09).

    Seven literals, rewritten whole by the rollover every Tuesday, is what the
    Country board has always done and it has never lost a day.
    """
    return [(start + dt.timedelta(days=i)).day for i in range(days)]


def daynum_row_update(anchor: SectionAnchor, start: dt.date) -> dict:
    """`batch_update` entry rewriting `anchor`'s ENTIRE day-number row for the
    week starting `start`. Sections that MIRROR this one (`=C77`, `=D77`, …)
    follow on their own — only rows carrying their own numbers need this."""
    c0, c1 = anchor.first_day_col, anchor.last_day_col
    span = c1 - c0 + 1
    return {"range": f"{_col(c0)}{anchor.daynum_row}:"
                     f"{_col(c1)}{anchor.daynum_row}",
            "values": [daynum_row_values(start, span)]}


def missing_day_columns(anchor: SectionAnchor,
                        today: Optional[dt.date] = None) -> List[dt.date]:
    """Completed days of the reporting week with NO column on this section.

    The day-number row is a chain of `=<prev>+1` on the Org workbook's tabs, so
    a number typed over ONE of those cells freezes that day — and every day
    after it — on the previous week's dates. The fill then has nowhere to put
    those days and drops them: it logs a ⚠, writes the rest and exits 0, which
    reads as a clean run everywhere downstream (Eve 2026-08-09 — the All Units
    board lost Saturday 8/8 because its Saturday header still said '1' from the
    week of Aug 1, and the day's email carried a 6-day week).

    Today itself is in progress and never expected, so only days BEFORE today
    count. Callers turn a non-empty result into INCOMPLETE.

    Measured against the SECTION's own week, not the board's (see
    section_week). Frontier runs Sun–Sat, so on a Monday its week legitimately
    ends on Saturday and it has no column for Sunday — reading it against the
    Mon–Sun reporting week reported a dropped day every single Monday
    (Eve 2026-08-10). A frozen day-number cell still shows up: the chain then
    disagrees with the section's OWN span too.
    """
    today = today or dt.date.today()
    return [d for d in section_week(anchor, today)
            if d < today and d.day not in anchor.day_col_by_daynum]


def is_day_behind(spec: SectionSpec) -> bool:
    """Whether `spec`'s source publishes a day late (see SectionSpec)."""
    if spec.day_behind is not None:
        return bool(spec.day_behind)
    from automations.org_sales_board import data_gate as _dg
    return _dg.is_lagging(spec.label)


def zero_fill_days(anchor: SectionAnchor, spec: SectionSpec,
                   today: Optional[dt.date] = None) -> List[dt.date]:
    """Days this section OWES a number for, whatever the pull says.

    A day nobody sold on produces no rows in the pull at all, so a day list
    built from the pull has nothing to fill and the section is left BLANK on a
    day whose real answer is 0 — that is Eve 2026-09-08: Retail NL and Retail
    Internet both blank for Mon 9/7, on a Monday nobody sold retail. Blank in
    those cells is not "no sales", it is "we don't know", and it reads that way
    in the emailed picture too.

    So the day list is SHEET-DRIVEN, the same way the ICD list already is:
    every COMPLETED day of the section's own week (Frontier-style Sun–Sat
    sections included — section_week handles the offset). Today is in progress
    and never owed; a day-behind source doesn't owe yesterday either, because
    its yesterday genuinely has not published yet and a 0 there would be a
    number we made up (BOX at 4am, before the 14:30 catchup).

    The CALLER still has to prove the source answered before writing these —
    see plan_section_fill.
    """
    today = today or dt.date.today()
    cutoff = today - dt.timedelta(days=1) if is_day_behind(spec) else today
    return [d for d in section_week(anchor, today) if d < cutoff]


# ----------------------------------------------------------- name matching

# Board-local owner aliases — for ICDs whose Org-board ROW name differs from
# the Tableau owner name in a way we deliberately keep OUT of the shared ICD
# Aliases list. Akib & MJ share ONE tab on another report, so the shared
# canonical 'Boaktear Chowdhury (Akib/MJ) - Retail' conflates the two — but
# on THIS board Akib has his own row, so we map him board-locally instead of
# polluting the shared list ([[feedback_alias_list]] — exception is scoped +
# documented). Board row name -> extra Tableau owner forms to match.
BOARD_NAME_ALIASES = {
    "Akib Chowdhury": ["Boaktear Chowdhury"],
    # The rebuilt BOX tracker (B2BBOXEnergyTracker/BoxDailyTracker, 2026-06-29)
    # names this ICD "Roshan Ahmad" — the board row keeps the full "Roshan Amin
    # Ahmad" (Eve 6/29: board-local, don't touch the shared ICD Aliases list).
    "Roshan Amin Ahmad": ["Roshan Ahmad"],
}


def _candidates_for(name: str, raw_aliases: dict) -> set[str]:
    """All normalized name forms a board ICD could appear under in the
    pull: the board label, its canonical tab name, every alias of that
    canonical, and any board-local override. Lets 'Akib Chowdhury' match a
    Tableau 'Boaktear Chowdhury'."""
    canon = alias_to_canonical(name, raw_aliases)
    forms = {name, canon}
    forms.update(raw_aliases.get(canon, []))
    forms.update(BOARD_NAME_ALIASES.get(name, []))
    return {_norm_owner(f) for f in forms if f}


# ---------------------------------------------------------------- planning

@dataclass
class FillPlan:
    section: str
    updates: List[dict] = field(default_factory=list)   # gspread batch rows
    day_totals: Dict[int, int] = field(default_factory=dict)  # daynum → total
    unmatched: List[str] = field(default_factory=list)  # sheet ICDs w/ no pull
    log: List[str] = field(default_factory=list)


def plan_section_fill(
    grid: List[List[str]],
    spec: SectionSpec,
    pull: Dict[str, Dict[str, Dict[dt.date, int]]],
    raw_aliases: Optional[dict] = None,
    today: Optional[dt.date] = None,
) -> FillPlan:
    """Build the batch of cell writes for one daily section. Pure: no Sheet
    or network I/O — feed it a grid (`ws.get_all_values()`) + a parsed pull
    and it returns the planned updates so they can be previewed first."""
    raw_aliases = raw_aliases if raw_aliases is not None else load_aliases()
    today = today or dt.date.today()
    anchor = find_daily_section(grid, spec.label)
    plan = FillPlan(section=spec.label)

    # Day columns for dates that haven't happened yet (TODAY + future) must be
    # blanked, not left as-is — otherwise stale numbers from a prior run/week
    # linger in the future-day cells (Megan 2026-06-03: "wed-Sunday should be
    # cleared, it hasn't happened yet"). Only COMPLETED days (< today) carry
    # data; today itself is in-progress, so it's cleared too until it closes.
    # Reporting week (rolls Tuesday — on Monday this is last week). Future =
    # vs the REAL today, so on Monday all of last week reads as completed.
    from automations.org_sales_board import week as _wk
    week_dates = _wk.reporting_week(today)
    future_cols = [anchor.day_col_by_daynum[d.day] for d in week_dates
                   if d >= today and d.day in anchor.day_col_by_daynum]

    # Which days are present in this pull (any owner) for this metric?
    present_days: set[dt.date] = set()
    for metrics in pull.values():
        present_days.update(metrics.get(spec.metric, {}).keys())

    # Plus every completed day the section OWES a number for (zero_fill_days),
    # so a day nobody sold on lands as 0 instead of blank.
    #
    # THE GUARD, and it is the whole reason this isn't unconditional: an empty
    # `pull` is ALSO what a dead custom view, an expired Tableau session and an
    # empty crosstab look like, and painting a wall of zeros over one of those
    # is the silent-wrong failure this board keeps getting bitten by (SARA
    # returned 0 offices for three weeks in July and every cell just stayed
    # blank). One owner row parsed = the source answered = a metric with no
    # rows really is nobody selling. With nothing parsed we write NOTHING and
    # say so, and orchestrate turns that into a not-filled section.
    answered = bool(pull) or isinstance(pull, EmptyPull)
    owed_days: set[dt.date] = set()
    if answered:
        owed_days = {d for d in zero_fill_days(anchor, spec, today)
                     if d.day in anchor.day_col_by_daynum}

    # A source that says how far it has published owes nothing past that day.
    through = getattr(pull, "through", None)
    if through is not None:
        owed_days = {d for d in owed_days if d <= through}
        late = [d for d in week_dates if through < d < today
                and d.day in anchor.day_col_by_daynum]
        future_cols += [anchor.day_col_by_daynum[d.day] for d in late]
        present_days = {d for d in present_days if d in week_dates}
        if late:
            plan.log.append(
                f"  {spec.label}: source published through {through} — "
                f"{[d.isoformat() for d in late]} left blank")

    # Restrict to days that map to a column on the sheet's current week.
    fill_cols = {d: anchor.day_col_by_daynum[d.day]
                 for d in (present_days | owed_days)
                 if d.day in anchor.day_col_by_daynum}
    skipped = sorted(d for d in present_days if d.day not in anchor.day_col_by_daynum)
    if skipped:
        plan.log.append(
            f"  ⚠ {len(skipped)} pull day(s) not on the sheet's current week, "
            f"skipped: {[d.isoformat() for d in skipped]}")
    zeroed = sorted(d for d in owed_days if d not in present_days)
    if zeroed:
        plan.log.append(
            f"  {spec.label}: no {spec.metric!r} anywhere in the pull for "
            f"{[d.isoformat() for d in zeroed]} — nobody sold, filling 0 "
            + (f"(the pull parsed {len(pull)} owner(s), so the source did "
               f"answer)" if pull else
               "(Tableau rendered the view and it had NO rows — an answer, "
               "not a failed pull)"))
    if not fill_cols:
        plan.log.append(
            f"  no pull days for metric {spec.metric!r} and nothing owed "
            f"— nothing to fill"
            + ("" if pull else " (the pull parsed NO owners at all: treat this "
                               "as a source that did not answer, not as a day "
                               "with no sales)"))
        return plan

    first_l = _col(anchor.first_day_col)
    last_l = _col(anchor.last_day_col)
    run_l = _col(anchor.running_total_col)

    for name, row in anchor.icd_rows.items():
        cands = _candidates_for(name, raw_aliases)
        owner_key = next((k for k in pull if k in cands), None)
        per_day = pull.get(owner_key, {}).get(spec.metric, {}) if owner_key else {}
        if owner_key is None:
            plan.unmatched.append(name)

        no_sales = owner_key is None
        for day, col in sorted(fill_cols.items(), key=lambda kv: kv[1]):
            if day >= today:
                continue   # today/future cleared below — never write partial days
            if no_sales:
                # No sales in the pull this week — write 0 to MATCH THE VAs
                # (Eve 2026-06-04; supersedes the earlier "NS" choice). A
                # completed day with no sales is a real 0, not blank. Only day
                # DATA cells change; the running total stays a =SUM formula
                # (SUM treats 0 the same as it did the text "NS").
                plan.updates.append({
                    "range": f"{_col(col)}{row}", "values": [[0]]})
                continue
            val = int(per_day.get(day, 0))   # SHEET-DRIVEN: 0 if absent
            plan.updates.append({
                "range": f"{_col(col)}{row}",
                "values": [[val]],
            })
            plan.day_totals[day.day] = plan.day_totals.get(day.day, 0) + val

        # Blank today + future day cells (haven't happened — clear stale values).
        for col in future_cols:
            plan.updates.append({
                "range": f"{_col(col)}{row}", "values": [[""]]})

        # Running Week Total = live SUM over the day cells (never hardcoded).
        plan.updates.append({
            "range": f"{run_l}{row}",
            "values": [[f"=SUM({first_l}{row}:{last_l}{row})"]],
        })

    plan.log.append(
        f"  {spec.label}: {len(anchor.icd_rows)} ICDs × {len(fill_cols)} day(s); "
        f"day totals (by day-of-month) = "
        f"{dict(sorted(plan.day_totals.items()))}")
    if plan.unmatched and not isinstance(pull, EmptyPull):
        plan.log.append(
            f"  ⚠ {len(plan.unmatched)} sheet ICD(s) not found in the pull "
            f"(filled 0 — verify/alias): {plan.unmatched}")
    elif plan.unmatched:
        # Nobody is missing: the whole week is empty, so every ICD is "absent".
        # Saying "verify/alias" here would send someone hunting a name problem
        # that isn't there.
        plan.log.append(
            f"  {spec.label}: empty week — all {len(plan.unmatched)} ICD(s) "
            f"filled 0, no name matching needed")
    return plan


def apply_plan(ws, plan: FillPlan, *, dry_run: bool = True,
               logfn: Callable[[str], None] = print) -> FillPlan:
    """Preview or write a FillPlan. dry-run prints the planned writes; live
    sends one batch_update (USER_ENTERED so the SUM formulas evaluate)."""
    for line in plan.log:
        logfn(line)
    logfn(f"  → {len(plan.updates)} cell write(s) planned for {plan.section}")
    if dry_run:
        # Show a compact preview of the first several writes.
        for u in plan.updates[:24]:
            logfn(f"      {u['range']:>6} = {u['values'][0][0]}")
        if len(plan.updates) > 24:
            logfn(f"      … +{len(plan.updates) - 24} more")
        logfn("  (dry-run — nothing written)")
        return plan
    if plan.updates:
        ws.batch_update(plan.updates, value_input_option="USER_ENTERED")
        logfn(f"  wrote {len(plan.updates)} cell(s) ✓")
    return plan
