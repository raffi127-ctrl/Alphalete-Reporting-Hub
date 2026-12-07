"""Tick the "Headshot Photo" box on the week's D2D OBCL tab, and tint it green.

Megan 2026-08-24: once a headshot actually lands on the rep's OwnerVille
profile, mark them off on the recruiting team's own sheet — "checkmark the
box and make it green", the same shape blueink_docs already uses for its
"Blue Ink" column on these tabs.

Three things about these tabs the lookup has to survive (all learned by the
Blue Ink report first):

1. **A new tab every week** — "D2D OBCL 8.24", "D2D OBCL 8.31", … We resolve
   by DATE, never by position, and never use the rolling undated "D2D OBCL"
   tab (it stacks every week ever).
2. **A tab can hold several sections** — a date row, a header row, people,
   then a blank row and ANOTHER date + header row for the late adds. Every
   section is parsed, so a late add can't be silently missed.
3. **Columns move** — everything is found by its header LABEL, per section.

Names are matched with the same typo tolerance as the OwnerVille lookup, and
with the same refusal to guess: two near-equal candidates mean nobody gets
marked (marking the wrong person would tell the admins a rep is done when
they aren't).

    # who would be marked, writes nothing:
    python -m automations.headshots.sheet_log --name "Hayden Wilson" --dry-run

    # tick + tint:
    python -m automations.headshots.sheet_log --name "Hayden Wilson"
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys

from automations.shared import obcl_charts
from automations.shared import obcl_tabs
from automations.shared.workbooks import ALL_IN_ONE_RAF

# Same workbook the Blue Ink report and bg_check_sync write to.
SHEET_ID = ALL_IN_ONE_RAF
DATED_TAB_PREFIX = "D2D OBCL"

COL_FIRST = "Name"
COL_LAST = "Last Name"
COL_HEADSHOT = "Headshot Photo"

# Google Sheets' "light green 3" (#D9EAD3) — the tint already used by hand on
# these tabs, so an automated mark looks like a manual one.
LIGHT_GREEN = {"red": 0xD9 / 255, "green": 0xEA / 255, "blue": 0xD3 / 255}

_TAB_DATE = re.compile(r"(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\s*$")


class SheetLogError(RuntimeError):
    pass


def _client():
    from automations.recruiting_report.fill import _client as c
    return c()


# Shared with Blue Ink, the follow-up report and apex
# (automations/shared/obcl_tabs). This module's own copy inferred the year in
# ONE direction: it could pull a date back a year but never push it forward, so
# the January tab built in late December resolved to the January just gone —
# which sorts OLDEST, and find_week_tab takes the newest, so it would have
# ticked rows on the wrong week. Fixed by sharing the parser (2026-09-26).
tab_date = obcl_tabs.tab_date


def find_week_tab(sh, today: dt.date | None = None):
    """The active dated OBCL tab — the NEWEST one, not the newest in the past.

    The team keeps ONE dated tab and rolls it forward: on 2026-08-30 the only
    dated tab was "D2D OBCL 8.31" (next week's). An "on or before today" rule
    would have skipped it, so the newest dated tab wins outright."""
    by_title = {ws.title: ws for ws in sh.worksheets()}
    found = obcl_tabs.newest(by_title, today)
    if not found:
        raise SheetLogError(
            f"no dated {DATED_TAB_PREFIX!r} tab in the workbook")
    d, title = found
    return by_title[title], d


def candidate_tabs(sh, today: dt.date | None = None) -> list:
    """Every tab worth searching, best first.

    The dated weekly tabs (newest first), THEN the rolling undated
    "D2D OBCL" stack. The rolling tab matters: a headshot often arrives days
    after that person's week has rolled over, and their row only survives in
    the stack — Ivan Soto (submitted 8/26) was reported "Not found on OBCL
    Sheet" purely because his week's dated tab no longer existed."""
    by_title = {ws.title.strip(): ws for ws in sh.worksheets()}
    out = [by_title[t] for _, t in obcl_tabs.dated(by_title, today)]
    rolling = next((ws for t, ws in by_title.items()
                    if obcl_tabs.is_rolling(t)), None)
    if rolling is not None:
        out.append(rolling)
    if not out:
        raise SheetLogError(
            f"no {DATED_TAB_PREFIX!r} tab in the workbook")
    return out


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def sections(values: list[list[str]]) -> list[dict]:
    """Every CHART on the tab: its header row, its people, its label->column map.

    Delegates to automations.shared.obcl_charts, which both this and the Blue
    Ink report use. It had its own copy of this until 2026-08-24 and was
    missing two rules the Blue Ink reader had already learned the hard way:
    a chart ENDS at a blank row (else 25 stray name rows below the chart read
    as people), and a chart opened by a DATE row with no header of its own
    still counts (else Monday's pasted-in second chart vanishes).

    Keys are kept as they were -- header_row / end_row, both 1-indexed, with
    end_row EXCLUSIVE as find_person's range() expects.
    """
    charts = obcl_charts.find_charts(values, first_label=COL_FIRST,
                                     last_label=COL_LAST)
    out = []
    for c in charts:
        out.append({
            # A chart with no header of its own has header_row None; report the
            # row before its first person so range(header_row, end_row) still
            # walks exactly its people.
            "header_row": (c["header_row"] if c["header_row"]
                           else c["start_row"] - 1),
            "end_row": c["end_row"],       # exclusive for range(), see below
            "cols": c["cols"],
        })
    return out


def _name_key_of(s: str) -> str:
    from automations.headshots.ov_upload import _name_key
    return _name_key(s or "")


def find_person(values: list[list[str]], name: str, *, verbose: bool = True,
                col_label: str = COL_HEADSHOT):
    """(row, headshot_col, matched_name) for `name`, or (None, None, reason).

    Typo-tolerant, and refuses to choose between near-equal candidates."""
    from automations.headshots.ov_upload import (_MIN_MARGIN, _MIN_SCORE,
                                                 _name_score)
    cands = []
    for sec in sections(values):
        cols = sec["cols"]
        c_first, c_last = cols.get(COL_FIRST), cols.get(COL_LAST)
        c_head = cols.get(col_label)
        if not (c_first and c_last):
            continue
        for r in range(sec["header_row"], sec["end_row"]):
            row = values[r] if r < len(values) else []
            first = _norm(row[c_first - 1]) if len(row) >= c_first else ""
            last = _norm(row[c_last - 1]) if len(row) >= c_last else ""
            full = f"{first} {last}".strip()
            if not full or first == COL_FIRST:
                continue
            cands.append((_name_score(name, full), r + 1, c_head, full))
    if not cands:
        return None, None, "no people found on the tab"
    # Best score first; among equal scores the TOPMOST row, which on the
    # rolling stack is the most recent week (a bare reverse sort quietly
    # preferred the bottom row — the oldest copy of that person).
    cands.sort(key=lambda c: (-c[0], c[1]))
    best, row, c_head, got = cands[0]
    runner = cands[1][0] if len(cands) > 1 else 0.0
    runner_name = cands[1][3] if len(cands) > 1 else ""
    if best < _MIN_SCORE:
        return None, None, f"no row matches (closest {got!r} at {best:.2f})"
    # Two rows carrying the SAME name is a duplicate (a person listed in two
    # sections of the tab), not an ambiguity — mark the topmost and move on.
    # Only DIFFERENT near-twin names are a real "don't guess" (Ana Gonzalez
    # vs Ana Griffin).
    same = _name_key_of(got) == _name_key_of(runner_name)
    if not same and best - runner < _MIN_MARGIN:
        return None, None, (f"ambiguous — {got!r} ({best:.2f}) vs "
                            f"{runner_name!r} ({runner:.2f})")
    if not c_head:
        return None, None, f"no {col_label!r} column in {got!r}'s section"
    if verbose and best < 1.0:
        print(f"    sheet: matched {name!r} -> {got!r} ({best:.2f})")
    return row, c_head, got


def mark(ws, row: int, col: int, *, dry_run: bool = False) -> None:
    """Tick the checkbox and tint the cell green — ONE batched request.

    Only this cell is touched; a per-cell loop would burn the write quota and
    429 the next report as well as this one.

    updateCells, NOT repeatCell (2026-11-30, Jone Williams): Google silently
    SKIPS repeatCell on a row the tab's filter hides -- the request succeeds,
    nothing changes, and this reported "marked" while her box stayed unticked
    (the team had the tab filtered to Spectrum). updateCells writes the cell
    whether the row is showing or not; blueink_docs.mark learned it first."""
    if dry_run:
        return
    ws.spreadsheet.batch_update({"requests": [{
        "updateCells": {
            "start": {"sheetId": ws.id, "rowIndex": row - 1,
                      "columnIndex": col - 1},
            "rows": [{"values": [{
                "userEnteredValue": {"boolValue": True},
                "userEnteredFormat": {"backgroundColor": LIGHT_GREEN}}]}],
            "fields": ("userEnteredValue,"
                       "userEnteredFormat.backgroundColor"),
        }
    }]})


def mark_many(ws, cells: list[tuple[int, int]], *, dry_run: bool = False) -> None:
    """mark() for several cells, still ONE request (same updateCells reason)."""
    if dry_run or not cells:
        return
    ws.spreadsheet.batch_update({"requests": [{
        "updateCells": {
            "start": {"sheetId": ws.id, "rowIndex": row - 1,
                      "columnIndex": col - 1},
            "rows": [{"values": [{
                "userEnteredValue": {"boolValue": True},
                "userEnteredFormat": {"backgroundColor": LIGHT_GREEN}}]}],
            "fields": ("userEnteredValue,"
                       "userEnteredFormat.backgroundColor"),
        }
    } for row, col in cells]})


def same_person_cells(values: list[list[str]], got: str, *,
                      col_label: str = COL_HEADSHOT) -> list[tuple[int, int]]:
    """(row, col) of `col_label` on EVERY row carrying exactly `got`'s name --
    a person can sit in two charts of one tab (Kassidy Sebestyen-Eaves 12/7:
    the 12:30 chart and the 1:00 showed chart)."""
    key = _name_key_of(got)
    out = []
    for sec in sections(values):
        cols = sec["cols"]
        c_first, c_last = cols.get(COL_FIRST), cols.get(COL_LAST)
        c_box = cols.get(col_label)
        if not (c_first and c_last and c_box):
            continue
        for r in range(sec["header_row"], sec["end_row"]):
            row = values[r] if r < len(values) else []
            first = _norm(row[c_first - 1]) if len(row) >= c_first else ""
            last = _norm(row[c_last - 1]) if len(row) >= c_last else ""
            if first and first != COL_FIRST and _name_key_of(f"{first} {last}") == key:
                out.append((r + 1, c_box))
    return out


def log_upload(name: str, *, dry_run: bool = False,
               verbose: bool = True, col_label: str = COL_HEADSHOT,
               every_copy: bool = False) -> dict:
    """Mark `name`'s Headshot Photo cell on whichever OBCL tab holds them.

    `col_label` picks another box the same way (charter_uploads ticks
    "ID Uploaded" and "BG Report Uploaded" with it).

    `every_copy` ticks AND greens the box on every row of that tab carrying
    the same name, not just the topmost (charter_uploads, Megan 12/7: "why is
    Kassidy not green" -- the 1:00 copy she reads was left white). Copies
    already ticked are greened again; a white tick looks undone.

    Searches the newest dated tab first, then older dated tabs, then the
    rolling stack — the first tab carrying the person wins."""
    sh = _client().open_by_key(SHEET_ID)
    tried = []
    for ws in candidate_tabs(sh):
        tried.append(ws.title)
        values = ws.get_values("A1:CM3000")
        row, col, got = find_person(values, name, verbose=verbose,
                                    col_label=col_label)
        if row is None:
            continue
        if every_copy:
            cells = same_person_cells(values, got, col_label=col_label) or [(row, col)]
            was = [_norm(values[r - 1][c - 1]).upper()
                   if r - 1 < len(values) and c - 1 < len(values[r - 1]) else ""
                   for r, c in cells]
            mark_many(ws, cells, dry_run=dry_run)
            status = ("already_marked" if all(w == "TRUE" for w in was)
                      else "would_mark" if dry_run else "marked")
            return {"status": status, "name": name, "tab": ws.title,
                    "row": row, "rows": [r for r, _ in cells], "matched_as": got}
        cur = ""
        if row - 1 < len(values) and col - 1 < len(values[row - 1]):
            cur = _norm(values[row - 1][col - 1]).upper()
        if cur == "TRUE":
            return {"status": "already_marked", "name": name, "tab": ws.title,
                    "row": row, "matched_as": got}
        mark(ws, row, col, dry_run=dry_run)
        return {"status": "would_mark" if dry_run else "marked", "name": name,
                "tab": ws.title, "row": row, "matched_as": got}
    return {"status": "not_marked", "name": name, "tab": tried[0] if tried else "",
            "reason": f"not on any OBCL tab (tried {', '.join(tried)})"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Tick the Headshot Photo box on the week's OBCL tab.")
    ap.add_argument("--name", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    res = log_upload(args.name, dry_run=args.dry_run)
    print(res)
    return 0 if res["status"] in ("marked", "would_mark",
                                  "already_marked") else 1


if __name__ == "__main__":
    sys.exit(main())
