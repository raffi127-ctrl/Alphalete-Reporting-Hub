"""Spectrum on the Leader's Call deck — a rep slide + its number on the cover.

Megan 2026-11-30 (#lucy-projects): "we need to add Spectrum to the Monday night
leaders call numbers". Spectrum (Charter, via Credico) is sold out of Raf's
office only, and it is on NEITHER source the deck already reads: not a group
of the ALPHALETE ORG block (so the cover's ORG TOTAL APPS left it out) and not
a Tableau view the 2pm pull can reach in time (Charter's Order Log runs days
behind — on Sat 11/28 it only had sales through 11/24).

WHERE THE NUMBER COMES FROM — the same place Raf's own board and the daily
Spectrum Web Form Audit read it:
  workbook 'Alphalete SALES BOARD 2025' (1MC9pfKry…) → tab 'Sales Board WE m.d'
  for the recognized Sunday → rows whose 'Campaign' column says Spectrum →
  the 'Apps' column under each day MON..SUN, summed per rep.
The week BEFORE is the same read on the previous Sunday's tab (cover delta).
Every column is found by its header (spectrum_form_audit.audit.read_board).

Names drop the board's tags — 'Nick Whitehead (NC) (Wk 2)' → 'Nick Whitehead'.
Owner is Rafael Hidalgo for every row: the board is his office's.

THRESHOLD = 8 (same bar as BOX/Costco, the other small campaigns). WE 11/29:
96 Spectrum apps across 21 reps, top rep 11 — at 12+ only one rep would show.

FAIL-SOFT: build_pdf calls this; a board hiccup prints why and the deck builds
without Spectrum — never costs the call its other slides.

    python -m automations.leaders_call.spectrum                  # just-completed week
    python -m automations.leaders_call.spectrum --week 2026-11-29
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

SHEET_ID = "1MC9pfKryQrRtcMthUBL2hOciDCaa83U059pz0N2CmHc"   # Alphalete SALES BOARD 2025
SECTION_TITLE = "Spectrum"
THRESHOLD = 8
OWNER = "Rafael Hidalgo"


@dataclass
class SpectrumWeek:
    week_end: dt.date
    total: int                                     # every Spectrum app that week
    prev: Optional[int] = None                     # same, week before (None = no tab)
    rows: List[Tuple[str, str, int]] = field(default_factory=list)   # >= THRESHOLD


def rep_totals(grid: List[List[str]], week_end: dt.date) -> dict:
    """{clean rep name: apps that week} for the board's Spectrum rows."""
    from automations.spectrum_form_audit import audit as A
    board = A.read_board(grid, week_end)
    out: dict = {}
    for name, days in board.apps.items():
        clean = A.clean_name(name)
        out[clean] = out.get(clean, 0) + sum(days.values())
    return out


def from_grids(grid: List[List[str]], week_end: dt.date,
               prev_grid: Optional[List[List[str]]] = None,
               threshold: int = THRESHOLD) -> SpectrumWeek:
    """Pure: the week's board grid (+ optional prior week's) → SpectrumWeek."""
    tot = rep_totals(grid, week_end)
    prev = None
    if prev_grid:
        prev = sum(rep_totals(prev_grid, week_end - dt.timedelta(days=7)).values())
    rows = sorted(((r, OWNER, v) for r, v in tot.items() if v >= threshold),
                  key=lambda t: (-t[2], t[0].lower()))
    return SpectrumWeek(week_end=week_end, total=sum(tot.values()), prev=prev,
                        rows=rows)


def spectrum_week(week_end: dt.date, sheet_id: str = SHEET_ID) -> SpectrumWeek:
    """Read the live Sales Board. Raises when the recognized week's tab is
    missing — callers decide whether that is fatal (build_pdf: it isn't)."""
    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.alphalete_sales_board import tab_names
    sh = open_by_key(sheet_id)
    titles = [w.title for w in _retry(sh.worksheets)]

    def _tab(sun: dt.date) -> Optional[str]:
        return tab_names.find(titles, "Sales Board WE %d.%d" % (sun.month, sun.day))

    tab = _tab(week_end)
    if not tab:
        raise LookupError("no 'Sales Board WE %d.%d' tab on the Sales Board"
                          % (week_end.month, week_end.day))
    ranges = ["'%s'!A1:EZ200" % tab]
    ptab = _tab(week_end - dt.timedelta(days=7))
    if ptab:
        ranges.append("'%s'!A1:EZ200" % ptab)
    vr = _retry(sh.values_batch_get, ranges)["valueRanges"]
    grid = vr[0].get("values", [])
    prev_grid = vr[1].get("values", []) if ptab else None
    try:
        return from_grids(grid, week_end, prev_grid)
    except RuntimeError:
        if prev_grid is None:
            raise
        # A broken PRIOR tab only costs the cover's delta, not the slide.
        return from_grids(grid, week_end, None)


def add_to_org(oa, sw: SpectrumWeek):
    """Fold Spectrum into the cover's OrgApps: one more breakdown entry, and
    into the total (and the week-before total, so the delta stays
    apples-to-apples). Returns oa (mutated). No prior Spectrum tab → the
    week-before total is left as the board has it."""
    if oa is None or sw is None:
        return oa
    # The ORG board has its own Spectrum group since 2026-12-13, from Charter's
    # Tableau, which on Monday is still missing the weekend. The cover keeps the
    # Sales Board number, like the slide: swap it in, never count both.
    for i, (lab, tot, prev) in enumerate(oa.breakdown):
        if lab.lower() == "spectrum":
            oa.breakdown[i] = (lab, sw.total, sw.prev if sw.prev is not None else prev)
            oa.total += sw.total - tot
            if oa.prev is not None and sw.prev is not None:
                oa.prev += sw.prev - (prev or 0)
            return oa
    oa.breakdown.append((SECTION_TITLE, sw.total, sw.prev))
    oa.total += sw.total
    if oa.prev is not None and sw.prev is not None:
        oa.prev += sw.prev
    return oa


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--week", help="week-ending SUNDAY (YYYY-MM-DD); default = "
                    "the just-completed week")
    args = ap.parse_args()
    if args.week:
        sun = dt.date.fromisoformat(args.week)
    else:
        from automations.leaders_call.recognition_tab import week_ending_sunday
        sun = week_ending_sunday()
    try:
        sw = spectrum_week(sun)
    except Exception as e:                          # noqa: BLE001
        print(f"⚠ Spectrum for WE {sun}: {e}")
        return 1
    print(f"WE {sun}: Spectrum {sw.total} apps (week before: {sw.prev})")
    print(f"  {len(sw.rows)} reps at {THRESHOLD}+:")
    for r, o, v in sw.rows:
        print(f"   {v:>3}  {r}  ({o})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
