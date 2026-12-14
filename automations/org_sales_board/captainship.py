"""Locate + fill a captainship block on the Org Sales Board.

Each captain has a block titled "<NAME> CAPTAINSHIP" in col B, containing:
  • a weekly LEADERBOARD ("CAPTAIN TEAM" header; col C = this-week total,
    cols D+ = 12 weeks of history), ranked high→low.
  • a DAILY table ("<type> - All Units" + a Monday…Sunday header; cols C-I =
    Mon-Sun, J = running total, K = last week, L = previous).

Fill matches ICDs BY NAME (with aliases) — never by position — and is
WORKSHEET-SCOPED. We fill the daily Mon-Sun + running total and the
leaderboard's this-week total IN PLACE (no re-sort, per Megan 2026-05-31;
the go-live version will sort high→low). [[reference_org_board_sandbox_scoping]]
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from automations.focus_office_att.aliases import load_aliases

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday",
            "saturday", "sunday")


@dataclass
class CaptainAnchor:
    captain: str
    leaderboard: List[Tuple[int, str]] = field(default_factory=list)  # (row, name)
    week_total_col: int = 3          # col C (1-based)
    daily: List[Tuple[int, str]] = field(default_factory=list)         # (row, name)
    day_cols: List[int] = field(default_factory=list)  # 1-based cols for Mon..Sun
    running_col: int = 10            # col J


def _cell(grid, r, c):  # 0-based
    return (grid[r][c] if r < len(grid) and c < len(grid[r]) else "").strip()


_TEAM_TITLE = re.compile(r"\bcaptain(?:ship)?\s+team\b", re.I)


def block_title(grid, r) -> str:
    """The '<NAME> CAPTAIN(SHIP) TEAM' band of row r (0-based), or "".

    Read from col B **or col A**. Every captainship on the board writes this band
    in col B — except Khalil's, which is in col A (row ~1299, Eve 2026-08-10).
    Scanning only col B made his block invisible to discovery, and since a box's
    span runs to the NEXT title found, his entire box was absorbed into the
    captain above him (Sahil's): it filled with the right numbers only because
    the fill matches by NAME, while every attribution — rollover, roster, the new
    -rep gate — thought those reps were Sahil's.

    A bare 'CAPTAIN TEAM' (the sub-header above every leaderboard, col A) has no
    name in front of it and returns "" — it is not a block title."""
    for c in (1, 0):
        v = _cell(grid, r, c)
        m = _TEAM_TITLE.search(v)
        if m and v[:m.start()].strip():
            return v
    return ""


def find_captainship(grid: List[List[str]], captain_title: str) -> CaptainAnchor:
    title_l = captain_title.strip().lower()
    n = len(grid)
    # Match the block's title cell tolerantly: the board labels these blocks
    # inconsistently — "<NAME> CAPTAINSHIP TEAM" (Raf's, Jairo's) AND "<NAME>
    # CAPTAIN TEAM" (Carlos', Wayne's, …). Mirror discover_captainships' grafía
    # tolerance so BOTH wordings resolve to the real leaderboard block. The old
    # literal-"captainship" test skipped the top "Captain Team" block and fell
    # through to a draft table below (no leaderboard → StopIteration). The extra
    # title_l constraint keeps a bare "CAPTAIN TEAM" sub-header from matching.
    # [No hardcoded rows — find blocks by their col-B label.]
    t = next((i for i in range(n)
              if title_l in block_title(grid, i).lower()), None)
    if t is None:
        raise ValueError(f"captainship title for {captain_title!r} not found")
    # Leaderboard: first 'CAPTAIN TEAM' (col A) below the title. Single-box —
    # used by compare.py / rollover.py. Multi-box fiber captains (two stacked
    # leaderboards) go through find_captainship_boxes; this still returns the
    # FIRST box, unchanged, for the callers that want one anchor.
    cap = next(i for i in range(t, n) if _cell(grid, i, 0).upper() == "CAPTAIN TEAM")
    anchor, _dh = _build_anchor(grid, cap, captain_title)
    return anchor


def _build_anchor(grid: List[List[str]], cap_row: int, captain: str):
    """Build ONE CaptainAnchor from its 'CAPTAIN TEAM' (col A) leaderboard
    header row. Leaderboard = named rows from cap_row+2 to 'TOTALS'; daily =
    the first col-C 'Monday' header below it, its weekday columns, and named
    rows to the next 'TOTALS'. Returns (anchor, daily_header_row). Shared by
    find_captainship (first box) and find_captainship_boxes (each box of a
    multi-box fiber captain)."""
    n = len(grid)
    a = CaptainAnchor(captain=captain)
    r = cap_row + 2  # skip the sub-label row ("Fiber - All Units"/"- New Internet")
    while r < n:
        if _cell(grid, r, 0).upper() == "TOTALS":
            break
        name = _cell(grid, r, 1)
        if name:
            a.leaderboard.append((r + 1, name))
        r += 1
    lb_end = r
    dh = next((i for i in range(lb_end, n)
               if _cell(grid, i, 2).lower() == "monday"), None)
    if dh is None:
        raise ValueError(
            f"no daily 'Monday' header below the leaderboard at row {cap_row + 1}")
    a.day_cols = [c + 1 for c in range(len(grid[dh]))
                  if _cell(grid, dh, c).lower() in WEEKDAYS]
    r = dh + 2  # skip the day-number row beneath the weekday header
    while r < n:
        if _cell(grid, r, 0).upper() in ("TOTALS", "TOTAL"):
            break
        name = _cell(grid, r, 1)
        if name:
            a.daily.append((r + 1, name))
        r += 1
    return a, dh


def _classify_box(daily_header_label: str):
    """Which box a leaderboard is, read from its DAILY header's col-A label
    ('Fiber - New Internet' vs 'Fiber - All Units'). The daily header is the
    reliable signal — some leaderboard sub-labels are mislabeled (Sahil's
    New-Internet leaderboard sub-label reads 'All Units', but its daily header
    correctly reads 'New Internet')."""
    l = (daily_header_label or "").lower()
    if "new internet" in l:
        return "new_internet"
    if "all units" in l:
        return "all_units"
    return None


def find_captainship_boxes(grid: List[List[str]], captain_title: str):
    """Resolve EVERY leaderboard box under a captain's title, not just the
    first. Fiber captains carry TWO stacked boxes — 📶 New Internet (top) and
    🛜 All Units (bottom), sourced from the same crosstab with different product
    filters; every other captain has ONE. Returns [(variant, anchor), …] with
    variant ∈ {'new_internet','all_units',None}. Boxes are bounded by the NEXT
    captain's title row and classified by their daily header label, so the two
    never cross. [No hardcoded rows — find blocks by their col-B label.]"""
    title_l = captain_title.strip().lower()
    n = len(grid)
    start = next((i for i in range(n)
                  if title_l in block_title(grid, i).lower()), None)
    if start is None:
        raise ValueError(f"captainship title for {captain_title!r} not found")
    my_key = _cap_key(captain_title)
    # Span ends at the next DIFFERENT captain's title (a fiber captain names its
    # block twice — once per box — so same-key repeat titles stay in the span).
    end = n
    for i in range(start + 1, n):
        b = block_title(grid, i)
        if b:
            m = _TEAM_TITLE.search(b)
            other = b[:m.start()].strip()
            if other and _cap_key(other) != my_key:
                end = i
                break
    boxes = []
    for i in range(start, end):
        if _cell(grid, i, 0).upper() == "CAPTAIN TEAM":
            anchor, dh = _build_anchor(grid, i, captain_title)
            boxes.append((_classify_box(_cell(grid, dh, 0)), anchor))
    if not boxes:
        raise ValueError(f"no 'CAPTAIN TEAM' leaderboard under {captain_title!r}")
    return boxes


def _a1col(c: int) -> str:  # 1-based col -> letter(s)
    s = ""
    while c > 0:
        c, r = divmod(c - 1, 26)
        s = chr(65 + r) + s
    return s


def fill_captainship(ws, anchor: CaptainAnchor, today, per_for,
                     dry_run: bool = False, metric=None, keep_unfound=False) -> list:
    """Fill a captainship's daily Mon-Sun + running total and the
    leaderboard's this-week total. `per_for(name, metric)` returns that ICD's
    {date: value} dict for the given metric (team view first, org-wide fallback)
    or {} if nowhere. `metric` selects the per-box metric (e.g. 'NewInternet'
    for a fiber captain's 📶 box); None = the program's default metric, used by
    the 🛜 All Units box and every non-fiber single box. Every no-sale day is
    written as 0 (Megan: insert 0, never blank). WORKSHEET-SCOPED. Returns ICDs
    found in NO pull (filled 0)."""
    # HARD GUARD: only ever write to the sandbox copy. Megan 2026-06-14: "DO
    # NOT change anything on the real tab." Auto-discovery still READS the real
    # tab fine; this just blocks the WRITE path from touching it. Re-enable a
    # real-tab target only on her explicit say-so.
    from automations.org_sales_board.tabs import BOARD_TAB as _BOARD_TAB
    assert ws.title == _BOARD_TAB, ws.title
    from automations.org_sales_board import week as _wk
    monday = _wk.reporting_monday(today)  # rolls Tuesday — Monday = last week
    days = [monday + dt.timedelta(days=i) for i in range(len(anchor.day_cols))]
    L0, L1 = _a1col(anchor.day_cols[0]), _a1col(anchor.day_cols[-1])
    runL, wkL = _a1col(anchor.running_col), _a1col(anchor.week_total_col)
    updates, missing = [], []
    for row, name in anchor.daily:
        per = per_for(name, metric)
        if not per and keep_unfound:
            # A program did not come down this run, so "found nowhere" proves
            # nothing: this rep's sales may live in that program. Leave the row
            # as it is rather than writing 0 over real sales (2026-11-05, NDS).
            continue
        if not per:
            # No match in any pull view this week. Write 0 on COMPLETED days
            # (not "NS"), so it reads as a real zero AND matches the VA tab's 0s
            # (Eve 2026-06-25, superseding the 2026-06-03 "NS" choice). A 0 by a
            # BROKEN NAME (board spelling ≠ Tableau) is no longer conflated with
            # a real 0: the name-break guard in run_captainships flags any 0/NS
            # row whose sales sit orphaned under a near-match name. Today/future
            # stay blank — they haven't happened yet. Running total = the same
            # live =SUM as a matched row (evaluates to 0).
            missing.append(name)
            updates.append({"range": f"{L0}{row}:{L1}{row}",
                            "values": [["" if d >= today else 0
                                        for d in days]]})
            updates.append({"range": f"{runL}{row}",
                            "values": [[f"=SUM({L0}{row}:{L1}{row})"]]})
            continue
        updates.append({"range": f"{L0}{row}:{L1}{row}",
                        "values": [["" if d >= today else int(per.get(d, 0))
                                    for d in days]]})
        updates.append({"range": f"{runL}{row}",
                        "values": [[f"=SUM({L0}{row}:{L1}{row})"]]})
    # Leaderboard "this week" total: write the SAME live =SUMIF the VAs use
    # (over THIS captainship's daily table, keyed by the rep's name in col B)
    # instead of a frozen static sum. Keeps the leaderboard self-consistent with
    # the daily numbers + recomputing if a daily cell is edited, so the formula
    # regions match the VA tab (goal: automation owns the live tab). sort.py
    # auto-detects the formula in C and preserves it on re-sort. Falls back to a
    # static sum only if the daily table is empty (no range to SUMIF over).
    if anchor.daily:
        d0 = min(r for r, _ in anchor.daily)
        d1 = max(r for r, _ in anchor.daily)
        jcol = _a1col(anchor.running_col)
        for row, name in anchor.leaderboard:
            updates.append({"range": f"{wkL}{row}", "values": [[
                f"=SUMIF($B${d0}:$B${d1},B{row},${jcol}${d0}:${jcol}${d1})"]]})
    else:
        for row, name in anchor.leaderboard:
            per = per_for(name, metric) or {}
            updates.append({"range": f"{wkL}{row}",
                            "values": [[sum(int(per.get(d, 0)) for d in days)]]})
    if not dry_run:
        ws.batch_update(updates, value_input_option="USER_ENTERED")
    return missing


# --------------------------------------------------------------- registry

# Per-type parse config + org-wide all-products fallback view (for ICDs on a
# captain's SHEET roster that aren't in their TEAM view — pulled, never copied
# from the VAs). [[feedback_captainship_roster_truth]]
_V = "https://us-east-1.online.tableau.com/#/site/sci/views/"
TYPES = {
    "fiber": {
        "metric": "Total",
        "parse": dict(owner_col="Owner Name",
                      crosstab_sheet="Sales By ICD (Weekly View)",
                      total_label="Total", exclude_products=("VOICE",)),
        "org": None,   # Fiber team views covered every roster ICD
    },
    "b2b": {
        "metric": "count",
        "parse": dict(owner_col="ICD Owner Name",
                      crosstab_sheet="Sales By ICD (ATT) (V2)"),
        "org": _V + ("ATTTRACKER-B2B/D2D1-PAGERV3/"
                     "e52b4954-dc0b-4f2a-a588-d218942f23a0/LuissCaptainship"),
    },
    "nds": {
        "metric": "Total",
        "parse": dict(owner_col="Owner & Office",
                      crosstab_sheet="Sales By ICD (Weekly View)",
                      total_label="Total", strip_office=True),
        "org": _V + ("NDS-SNRES-ATT-OOFWorkbook/ProductSalesSummaryRep/"
                     "c6d0a461-f8ac-49ed-bb38-27a807328a70/"
                     "ALLPRODUCTS-EXPANDEDREPS"),
    },
}

# Program search-order HINT per captainship: which program's crosstab to try
# FIRST when matching an ICD. Only a preference — per_for() falls back across
# ALL programs, so a captainship missing from this map (e.g. a brand-new one
# Megan just added to the board) still fills correctly; the hint just avoids a
# wasted first lookup. Keyed by normalized title (uppercase, possessive
# stripped: "CHAN'S" → "CHAN"). [[feedback_captainship_roster_truth]]
TYPE_HINTS = {
    "RAF": "fiber", "WAYNE": "fiber", "STARR": "fiber",
    "CHAN": "fiber", "TONY": "fiber", "SAHIL": "fiber",
    "CARLOS": "b2b", "EVELIZ": "b2b", "LUIS": "b2b", "BLAKE": "b2b",
    "JAMIS": "b2b",  # Jamis Garay, 2026-12-14
    "KHALIL": "nds", "COLTEN": "nds", "JAIRO": "nds",
    # Atef moved to NDS (Rafael, 2026-10-12: "his numbers are not being
    # pulled"). B2B still carries a tail of his old sales (5 in WE 10/11 vs
    # 141 in NDS) and the hint program wins when both have him, so his own row
    # read the B2B tail. (Sabrina is B2B-only: since 2026-12-08 her B2B sales
    # no longer count in this NDS box — own program only.)
    "ATEF": "nds",
    "DANA": "nds",   # Dana Iverson, 2026-12-08
    # Read off each box's daily header (2026-12-08): Luke = 'B2B - All Units',
    # Pat/Jess = 'Fiber - …'. Without a hint they fell to DEFAULT_TYPE.
    "LUKE": "b2b", "PAT": "fiber", "JESS": "fiber",
}
# Each campaign brings ONLY its own campaign (Eve 2026-12-08). A captainship
# with a TYPE_HINTS entry reads its own program and nothing else — no fallback
# to the other programs. (Before: Steve McElwee's 3 non-NDS sales on Mon 12/7
# landed in Dana's NDS box, 103 vs Tableau's 100.) Only a brand-new box with no
# hint yet still searches every program, so it isn't left at 0.
# Program tried first for a captainship with no hint. Fiber is the most common;
# an unhinted captainship still falls back across every program (see above).
DEFAULT_TYPE = "fiber"


def _cap_key(title: str) -> str:
    """Normalize a captainship title for TYPE_HINTS lookup: uppercase + drop a
    trailing possessive ("CHAN'S"→"CHAN", "LUIS'"→"LUIS")."""
    return re.sub(r"['’]S?$", "", title.strip().upper()).strip()


def discover_captainships(grid: List[List[str]]) -> List[Tuple[str, str]]:
    """The captainship list, READ FROM THE BOARD — not hardcoded. Returns
    (title, type-hint) for every "<NAME> CAPTAINSHIP TEAM" block (the fillable
    blocks find_captainship targets), top to bottom, de-duped. Add or remove a
    block on the tab and the report follows automatically — no code edit. The
    title is the text before "CAPTAINSHIP" and feeds find_captainship verbatim;
    the type is a search-order hint only. [[feedback_captainship_roster_truth]]
    [No hardcoded rows — find blocks by their col-B label.]"""
    out: List[Tuple[str, str]] = []
    seen = set()
    for i in range(len(grid)):
        # The board labels these blocks inconsistently — "<NAME> CAPTAINSHIP
        # TEAM" (Raf's, Jairo's) AND "<NAME> CAPTAIN TEAM" (Carlos', Wayne's,
        # …), in col B or (Khalil's) col A. block_title matches all of it. A
        # bare "CAPTAIN TEAM" sub-header has no name before it → "" → skipped.
        # (Real tab, Megan 2026-06-17; col-A case Eve 2026-08-10.)
        b = block_title(grid, i)
        if not b:
            continue
        m = _TEAM_TITLE.search(b)
        title = b[:m.start()].strip()
        if not title:
            continue
        key = _cap_key(title)
        if key in seen:
            continue
        seen.add(key)
        out.append((title, TYPE_HINTS.get(key, DEFAULT_TYPE)))
    return out

# All-teams, all-products per-PROGRAM views (Megan 2026-06-03). Pull every ICD
# once per program, then assign each to its captainship via the SHEET roster —
# faster (3 pulls vs 10 team pulls) AND catches an ICD no matter which Tableau
# team it's filed under, closing the silent-miss gap the per-team pulls had.
# An ICD absent here genuinely has 0 sales this week (the crosstab omits zero
# rows) → filled NS, which matches the VAs' 0.
# [[feedback_captainship_roster_truth]] [[feedback_flag_nonmatched_icds]]
PROGRAMS = {
    "fiber": _V + ("ATTTRACKER2_1-D2D/PRODUCTSALESSUMMARY4WK/"
                   "c287b023-03c1-489b-9d44-978200018569/AllproductsALLTEAMS"),
    # The PLAIN view, not a custom view (Eve 2026-08-10). It used to point at
    # the 'ALL TEAMS' custom view, which now greets every load with "An error
    # occurred while loading the custom view … Re-create it if this error
    # persists" — and re-creating it is pointless: all-teams/all-reps IS this
    # view's default state, so the custom view was only ever saving the default.
    # Verified identical on 2026-08-10 — both URLs export the same 72 owners,
    # the same seven day columns and the same 6,180 total.
    # [[project_broken-custom-view-failure-mode]]
    "b2b":   _V + "ATTTRACKER-B2B/D2D1-PAGERV3",
    "nds":   _V + ("NDS-SNRES-ATT-OOFWorkbook/ProductSalesSummaryRep/"
                   "c6d0a461-f8ac-49ed-bb38-27a807328a70/ALLPRODUCTS-EXPANDEDREPS"),
}


def _spec(label, view_url, parse, metric,
          out_prefix: str = "org_sales_board_cap_"):
    from automations.org_sales_board import section_pull as sp
    return sp.ScrapeSpec(
        section_label=label, metric=metric, view_url=view_url,
        owner_col=parse["owner_col"], value_col="", day_col="",
        method=sp.CROSSTAB, crosstab_sheet=parse["crosstab_sheet"],
        total_label=parse.get("total_label", ""),
        exclude_products=parse.get("exclude_products", ()),
        strip_office=parse.get("strip_office", False),
        skip_owners=("Grand Total", "Sales Total"),
        week_pin=True,   # team/org views default to LAST week — pin to current
        out_name=f"{out_prefix}{label}.csv")


# A transient Tableau load/render flake ("0 thumbs") or a slow crosstab losing
# the 4am race (every tableau report pulls at once) should NOT silently blank a
# program's captainships for the day — retry the program pull before giving up
# (Megan 2026-07-02: Wed/Thu scheduled runs blanked all captainship d1/d2 this
# way; a standalone re-run pulled clean). Tunable.
_PROG_PULL_TRIES = 3
_PROG_PULL_BACKOFF_S = 8
_PROG_PULL_MIN_LEFT_S = 10 * 60


def pull_programs(page, today, *, programs=None, resolve_csv=None,
                  out_dir=None, out_prefix="org_sales_board_cap_",
                  logfn=print, deadline=None):
    """Pull each PROGRAM's all-teams crosstab ONCE -> ({tkey: parsed}, failed).

    Lifted out of run_captainships (2026-09-07) because the daily fill is no
    longer the only caller: `delta_lastweek_backfill` pulls the SAME three
    views pinned to LAST week to settle somebody the pre-rollover snapshot
    never carried. Keeping ONE definition is the point — which view, which
    worksheet, which product filter, how many retries and what a failure means
    must not drift between the two.

    `today` picks the week (the specs are week_pin=True, so the URL is pinned
    to `week.reporting_sunday(today)`); `out_dir` / `out_prefix` keep a
    last-week pull from overwriting the current week's downloads.

    RESILIENT, unchanged: a program view that will not render (Tableau flake ->
    "0 thumbs", or a stale custom view) is retried, then skipped with its key
    named in the returned list — an unretried "0 thumbs" killed a whole board
    run on 2026-06-08, and Wed/Thu runs blanked every captainship's d1/d2 on
    2026-07-02 when a slow crosstab lost the 4am race — it must never take down the caller. An empty
    dict for a program therefore means BOTH "nobody sold" and "the pull died",
    which is exactly why the failed list is returned alongside it: a caller
    that turns absence into a zero has to check it first.

    `deadline` (a time.monotonic() value, optional): no new attempt starts with
    under _PROG_PULL_MIN_LEFT_S to go; what is left over comes back in the
    failed list. 2026-11-01: the last-week pull for one new rep spent the end of
    both morning runs retrying b2b and nds until the 45m kill took out the steps
    after it. No deadline = no limit, as before.
    """
    import time
    from pathlib import Path as _Path
    from automations.org_sales_board import section_pull as sp
    out_dir = _Path(out_dir) if out_dir is not None else _Path("output")
    _filter = set(programs) if programs else None

    def _pull(label, view_url, parse, metric):
        spec = _spec(label, view_url, parse, metric, out_prefix=out_prefix)
        if resolve_csv:
            csv = resolve_csv(label, spec)
        else:
            csv = sp.pull_section_byday(spec, out_dir, page,
                                        logfn=lambda m: None, today=today)
        return sp.parse_byday(spec, csv, today)

    def _pull_fiber_dual(view_url):
        """ONE fiber download -> TWO metrics. The All Units box keeps the
        all-units total (every product except Voice); the New Internet box sums
        ONLY the NEW INTERNET product rows of the SAME crosstab. No extra
        Tableau pull — the include/exclude filter is applied at parse time.
        Returns {owner: {'Total': {...}, 'NewInternet': {...}}}."""
        fp = TYPES["fiber"]["parse"]
        all_units = _spec("PROG_fiber", view_url, fp, "Total",
                          out_prefix=out_prefix)
        new_int = sp.ScrapeSpec(
            section_label="PROG_fiber", metric="NewInternet", view_url=view_url,
            owner_col=fp["owner_col"], value_col="", day_col="",
            method=sp.CROSSTAB, crosstab_sheet=fp["crosstab_sheet"],
            include_products=("NEW INTERNET",),
            skip_owners=("Grand Total", "Sales Total"), week_pin=True,
            out_name=all_units.out_name)            # SAME file -> one download
        if resolve_csv:
            csv = resolve_csv("PROG_fiber", all_units)
        else:
            csv = sp.pull_section_byday(all_units, out_dir, page,
                                        logfn=lambda m: None, today=today)
        merged: dict = {}
        for spec in (all_units, new_int):
            for owner, metrics in sp.parse_byday(spec, csv, today).items():
                merged.setdefault(owner, {}).update(metrics)
        return merged

    prog: dict = {}
    failed_programs: list = []
    for tkey, view_url in PROGRAMS.items():
        if _filter is not None and tkey not in _filter:
            continue                  # granular retry: skip non-targeted programs
        t = TYPES[tkey]
        logfn(f"  program pull: {tkey}")
        _last_exc = None
        _out_of_time = False
        for _attempt in range(1, _PROG_PULL_TRIES + 1):
            if (deadline is not None and
                    deadline - time.monotonic() < _PROG_PULL_MIN_LEFT_S):
                _out_of_time = True
                break
            try:
                prog[tkey] = (_pull_fiber_dual(view_url) if tkey == "fiber"
                              else _pull(f"PROG_{tkey}", view_url,
                                         t["parse"], t["metric"]))
                _last_exc = None
                break
            except Exception as e:    # noqa: BLE001 — flake, not a board failure
                _last_exc = e
                if (tkey == "nds" and resolve_csv is None
                        and sp.is_empty_crosstab_dialog(e)):
                    logfn(f"  ⚠ program pull nds: the workbook shows nothing "
                          f"({str(e)[:80]})")
                    break
                _more = _attempt < _PROG_PULL_TRIES
                logfn(f"  ⚠ program pull {tkey} attempt {_attempt}/"
                      f"{_PROG_PULL_TRIES} failed ({type(e).__name__}: "
                      f"{str(e)[:80]})" + (" — retrying…" if _more else ""))
                if _more:
                    time.sleep(_PROG_PULL_BACKOFF_S * _attempt)
        if (tkey == "nds" and _last_exc is not None and not _out_of_time
                and resolve_csv is None):
            # The workbook stays the source; Sara only fills in when it fails.
            from automations.org_sales_board import nds_fallback
            try:
                prog[tkey] = nds_fallback.program_shape(
                    nds_fallback.pull(page, today, out_dir, logfn))
                nds_fallback.mark_used(today)
                _last_exc = None
            except Exception as e:  # noqa: BLE001 -- falls through to failed
                logfn(f"  ⚠ Sara fallback for nds failed too "
                      f"({type(e).__name__}: {str(e)[:80]})")
        if _out_of_time:
            logfn(f"  ⚠ program pull {tkey} stopped: under "
                  f"{_PROG_PULL_MIN_LEFT_S // 60} min left in this run")
            prog[tkey] = {}
            failed_programs.append(tkey)
        elif _last_exc is not None:
            logfn(f"  ⚠ program pull {tkey} FAILED after {_PROG_PULL_TRIES} "
                  f"tries ({type(_last_exc).__name__}) — skipping; {tkey} stays "
                  f"blank for all captainships this run. Re-run to retry.")
            prog[tkey] = {}
            failed_programs.append(tkey)
    return prog, failed_programs


def run_captainships(ws, page, *, today=None, dry_run=False,
                     resolve_csv=None, programs=None, logfn=print) -> dict:
    """Pull + fill all 10 captainships under ONE patchright session.

    For each captain: pull the TEAM view crosstab, then look each SHEET-roster
    ICD up there first and in the org-wide all-products view as fallback. Fills
    worksheet-scoped. `resolve_csv(key, spec)` overrides the live download with
    a saved CSV path (offline tests); default pulls live via `page`.

    `programs` = optional subset of PROGRAMS keys (e.g. ["fiber"]) — pull ONLY
    those program views. Used by the granular "retry failed only" path so a
    mixed failure re-runs just the failed programs, not all of them.
    """
    _prog_filter = set(programs) if programs else None
    import datetime as dt
    today = today or dt.date.today()
    aliases = load_aliases()
    grid = ws.get_all_values()

    # NEW REPS — approved ones get their rows here, before the fill, so THIS run
    # fills them (the fill only touches EXISTING rows).
    #
    # This used to be the VA ROSTER SELF-HEAL: it read the VA's own board and
    # cloned any rep who had a row there but none on the copy. That board stopped
    # being maintained weeks ago (Eve, 2026-08-10), so it is no longer evidence of
    # anything — a rep who joined a captainship this month never appears on it,
    # and the reps it does carry are last month's. The source is now TABLEAU: the
    # per-captain reports detect a new rep and post a gate in #revision-emails,
    # and `captain_gate.resolve` adds the ones Evelyn ticked
    # ([[project_new_owners]]). Approval is the only way a rep gets a row.
    #
    # Skipped on dry-run, on a granular --programs retry (surgical re-pull of an
    # already-structured board) and on offline tests. Advisory: a failure here
    # must never crash the fill.
    auto_added: list = []
    if not dry_run and _prog_filter is None and resolve_csv is None:
        try:
            from automations.new_owners import captain_gate as _gate
            _res = _gate.resolve(ws, today=today, logfn=logfn)
            auto_added = [{"name": a["name"], "captain": a["captain"],
                           "approved_by": a["approved_by"]}
                          for a in _res.get("added", [])]
            if auto_added:
                logfn(f"  ✚ approved new rep(s) added: "
                      + ", ".join(f"{a['name']} ({a['captain']}, ✅ "
                                  f"{a['approved_by']})" for a in auto_added))
                grid = ws.get_all_values()      # re-read: rows shifted by inserts
        except Exception as e:  # noqa: BLE001 — must never crash the board fill
            logfn(f"  ⚠ captainship new-rep gate skipped "
                  f"({type(e).__name__}: {str(e)[:60]})")

    # Pull each PROGRAM's all-teams view ONCE (fiber, b2b, nds) — every ICD in
    # that program, no team filter. The pull itself lives in `pull_programs`
    # (module level) so the last-week resolver in delta_lastweek_backfill uses
    # the very same views, filters and retry policy.
    prog, failed_programs = pull_programs(
        page, today, programs=programs, resolve_csv=resolve_csv, logfn=logfn)
    # Programs with no data this run: failed, or left out by --programs. Their
    # captains are skipped and unfound reps keep their numbers. Writing 0 for
    # them would wipe real sales.
    not_pulled = set(failed_programs)
    if _prog_filter is not None:
        not_pulled |= set(PROGRAMS) - _prog_filter

    summary = {"filled": [], "missing": {}, "failed_programs": failed_programs,
               "auto_added": auto_added, "skipped_captainships": []}
    failed_captainships: list = []   # per-captain fill errors — never crash the board
    captains = discover_captainships(grid)
    logfn(f"  discovered {len(captains)} captainship block(s) on the board: "
          f"{[c[0] for c in captains]}")
    for title, tkey in captains:
        if tkey in not_pulled:
            logfn(f"  captainship {title} ({tkey}): no {tkey} data this run, "
                  f"left as it is")
            summary["skipped_captainships"].append(title)
            continue
        t = TYPES[tkey]
        metric = t["metric"]
        pull = prog.get(tkey, {})
        logfn(f"  captainship {title} ({tkey})…")
        # A captainship in CAPTAINS with no matching block on the board must NOT
        # crash the whole run — skip it with a flag (mirrors rollover.py's
        # find_captainship guard). Happens when a captainship is dissolved (its
        # block removed) but still listed, or added to CAPTAINS before its sheet
        # block exists. Re-add the block (or remove it from CAPTAINS) to clear.
        try:
            boxes = find_captainship_boxes(grid, title)
        except Exception as e:
            logfn(f"    ⚠ no '{title} CAPTAINSHIP' block on the board "
                  f"({type(e).__name__}: {str(e)[:80]}) — skipping {title}.")
            continue

        # Roster-driven: each ICD on this captainship's sheet rows is matched
        # by name (+ aliases) in the captainship's OWN program only — each
        # campaign brings only its campaign (Eve 2026-12-08; this replaced the
        # 2026-06-08 cross-program fallback). Only an unhinted, brand-new box
        # still falls back to the other programs. Absent = 0 sales this week
        # → NS. `metric` overrides the
        # program default so a fiber captain's 📶 box reads NewInternet.
        def per_for(name, metric=None, prog=prog, tkey=tkey,
                    own_only=_cap_key(title) in TYPE_HINTS):
            cands = _candidates_for_name(name, aliases)
            others = [] if own_only else [k for k in prog if k != tkey]
            for tk in [tkey] + others:
                pdata = prog.get(tk, {})
                k = next((x for x in pdata if x in cands), None)
                if k:
                    return pdata[k].get(metric or TYPES[tk]["metric"], {})
            return {}

        # Fiber captains have TWO boxes; route each to its metric. The 📶 New
        # Internet box pulls the New-Internet-only number; the 🛜 All Units box
        # (and every non-fiber single box) keeps the program's default metric.
        # find_captainship_boxes pre-classified them — they never cross.
        # RESILIENT: a fill error on ONE captainship (bad anchor, Sheets write,
        # unexpected pull shape) must NOT crash the whole board — skip + flag it
        # (mirrors the program-pull + find_captainship_boxes guards). The run
        # then completes INCOMPLETE, names the culprit, and a re-run
        # (--step captainships) retries. (glitch 2026-07-01: an unwrapped fill
        # crash exited the run at the captainships phase.)
        try:
            total_icds, all_missing = 0, []
            for variant, anchor in boxes:
                box_metric = ("NewInternet"
                              if tkey == "fiber" and variant == "new_internet"
                              else None)
                missing = fill_captainship(ws, anchor, today, per_for,
                                           dry_run=dry_run, metric=box_metric,
                                           keep_unfound=bool(not_pulled))
                total_icds += len(anchor.daily)
                all_missing += missing
            summary["filled"].append(title)
            all_missing = list(dict.fromkeys(all_missing))   # dedupe (a rep absent
            #   from BOTH fiber boxes was listed twice)
            if all_missing:
                summary["missing"][title] = all_missing
            box_desc = "+".join(v or "single" for v, _ in boxes)
            logfn(f"    {title}: {len(boxes)} box ({box_desc}), {total_icds} ICD-row(s)"
                  + (f", 0-sales (filled 0): {all_missing}" if all_missing else ""))
        except Exception as e:  # noqa: BLE001 — one captain must not crash the board
            logfn(f"    ⚠ FILL FAILED for {title} ({type(e).__name__}: "
                  f"{str(e)[:100]}) — skipping this captainship; the rest still "
                  f"fill. Re-run (--step captainships) to retry.")
            failed_captainships.append(title)
    logfn(f"=== captainships filled: {summary['filled']} "
          f"| 0-sales: {summary['missing']} ===")

    # NAME-BREAK GUARD: a row filled 0 is a REAL zero OR a name whose Tableau
    # spelling differs (its sales sit orphaned in the pull, e.g. board "Steve
    # McElwee" vs Tableau "Steven McElwee"). Flag the second so a "0 by broken
    # name" never passes as a real 0 — the fix is the ICD Aliases sheet, so we
    # WARN, we don't auto-match. Scoped to a fuzzy near-match of a 0 row against
    # owners that landed on NO board row: the all-teams pull carries ~120 legit
    # non-roster owners, so a blanket "orphan → warn" would flood.
    summary["failed_captainships"] = failed_captainships
    try:
        summary["name_warnings"] = _name_break_warnings(
            grid, captains, prog, aliases, summary["missing"], logfn)
    except Exception as e:  # noqa: BLE001 — the name-break check must never crash the run
        logfn(f"  ⚠ name-break check skipped ({type(e).__name__}: {str(e)[:80]})")
        summary["name_warnings"] = []

    if failed_programs:
        logfn(f"  ⚠ PROGRAM PULL(S) FAILED this run: {failed_programs} — those "
              f"programs are blank for all captainships; re-run to retry.")
    if failed_captainships:
        logfn(f"  ⚠ CAPTAINSHIP FILL(S) FAILED this run: {failed_captainships} — "
              f"re-run (--step captainships) to retry.")
    return summary


def _name_break_warnings(grid, captains, prog, aliases, missing_by_cap,
                         logfn=print, cutoff: float = 0.82) -> list:
    """Return [(captain, board_name, pull_owner, units), …] for every 0/NS row
    that has a close-but-not-exact name in the pull WITH sales — a suspected
    alias/typo. Read-only; logs a warning block when any are found."""
    import difflib
    from automations.alphalete_org_report.tableau_http import _norm_owner
    prim = {"fiber": "Total", "b2b": "count", "nds": "Total"}
    owner_tot, all_keys = {}, set()
    for tk, pdata in prog.items():
        for o, m in pdata.items():
            all_keys.add(o)
            tot = sum(int(v) for v in m.get(prim.get(tk, "Total"), {}).values())
            owner_tot[o] = max(owner_tot.get(o, 0), tot)
    # owners that DID land on a board row are legitimately placed, not orphans
    matched = set()
    for title, _ in captains:
        try:
            for _, anc in find_captainship_boxes(grid, title):
                for _, nm in anc.daily:
                    k = next((x for x in _candidates_for_name(nm, aliases)
                              if x in all_keys), None)
                    if k:
                        matched.add(k)
        except Exception:
            continue
    pool = [o for o in all_keys if owner_tot[o] > 0 and o not in matched]
    warnings = []
    for title, names in missing_by_cap.items():
        for nm in dict.fromkeys(names):
            # only rows that matched NOTHING anywhere are name-break candidates;
            # a rep present in the pull (e.g. sold all-units, 0 New Internet) is
            # a real zero for that box, not a broken name.
            if any(x in all_keys for x in _candidates_for_name(nm, aliases)):
                continue
            near = difflib.get_close_matches(_norm_owner(nm), pool, n=1,
                                             cutoff=cutoff)
            if near:
                warnings.append((title, nm, near[0], owner_tot[near[0]]))
    if warnings:
        logfn("  ⚠ SUSPECTED NAME BREAKS (a 0 row but a near-name owner sold — "
              "add an alias in the ICD Aliases sheet; nothing auto-matched):")
        for title, nm, o, val in warnings:
            logfn(f"      [{title}] '{nm}' → 0, but pull has '{o}' = {val} units")
    else:
        logfn("  ✅ no suspected name breaks — every 0 row is a real zero.")
    return warnings


def _candidates_for_name(name, aliases):
    """ICD name → candidate normalized forms (board label + aliases). Thin
    wrapper over the fill engine's matcher so captainship matching stays in
    lockstep with the daily sections."""
    from automations.org_sales_board import fill_section as fs
    return fs._candidates_for(name, aliases)
