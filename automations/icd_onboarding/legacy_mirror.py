"""The SECOND copy of an office's board, kept in step until it retires.

Megan, 2026-12-16: "both until we do away with the google one".

Raf has two boards carrying the same people. The automation's own is
`LucyECO Onboarding - Rafael Hidalgo`, a tab per week, and it is what the
OBCL extension reads. The office's own is the `D2D OBCL <M.D>` tab inside
the workbook they already had, and it is what people actually open --
which is how a background-check correction could be right on one board
and stale on the other for a morning.

So every tick that lands on the real board is copied here too. Deliberately
one-way and deliberately small:

  * it NEVER creates a row, a column or a tab. A name this tab has not got
    is left alone and counted, because adding people to somebody's own
    sheet from a mirror is how a board grows rows nobody recognises.
  * it never clears. A clear is the half that takes something away, and a
    mirror is the wrong place to do that.
  * a failure here is logged and swallowed. The office's copy going stale
    is a nuisance; a background-check tick failing on the real board
    because the copy would not open is not.

WHEN THE GOOGLE ONE GOES, delete this module and its call in `fillers.apply`.
"""
import re
from typing import Dict, Mapping, Optional

from automations.icd_onboarding import board as B


# The office's own tab, named for the week: "D2D OBCL 12.14", "D2D OBCL 12.7".
TAB_PREFIX = "D2D OBCL"

# A TICK ON THE BOARD IS A DATE; ON THE OFFICE'S TAB IT IS A CHECKBOX.
# `fillers.plan` writes a done step as the day it was done ("12/21/2026"),
# which is the board's own shape. The D2D OBCL's step columns are checkboxes,
# so the date went in as a date sitting in a checkbox: a red-cornered
# "12/21/2026" where a green check belonged (Onboarding Quizzes and Blue Ink
# on D2D OBCL 12.21 -- Megan, 2026-12-21: "why are there dates here?").
# Statuses ("Passed", "RQ", "Taken - Pending") are words and pass through.
_STAMP = re.compile(r"^\s*\d{1,2}/\d{1,2}/\d{4}\s*$")


def office_value(value):
    """What the board's value should read on the office's own tab."""
    if value is None:
        return ""
    if value is True or _STAMP.match(str(value)):
        return True
    return str(value)


def tab_names_for(week_start) -> list:
    """Every spelling of that week's tab, best first.

    The day is written WITHOUT a leading zero on the live sheets (12.7, not
    12.07), but both are accepted so a hand-made tab still matches.
    """
    m, d = week_start.month, week_start.day
    out = ["%s %d.%d" % (TAB_PREFIX, m, d), "%s %d.%02d" % (TAB_PREFIX, m, d)]
    seen, keep = set(), []
    for n in out:
        if n not in seen:
            seen.add(n)
            keep.append(n)
    return keep


def open_week(workbook, week_start):
    """That week's tab on the office's own copy, or None.

    None is an ordinary answer: most weeks of most offices have no such tab,
    and the mirror simply does nothing.
    """
    if workbook is None or week_start is None:
        return None
    have = {}
    try:
        for ws in workbook.worksheets():
            have[str(ws.title).strip()] = ws
    except Exception:          # noqa: BLE001 -- see the module docstring
        return None
    for name in tab_names_for(week_start):
        if name in have:
            return have[name]
    return None


def _layout(grid) -> Optional[dict]:
    """Where the header is and which column each label sits in.

    BY LABEL, NEVER BY INDEX. This is somebody else's sheet: it carries a
    date banner above the header on some weeks and not others, and columns
    get inserted into it by hand.
    """
    for i, row in enumerate(grid[:8]):
        head = [str(c).strip() for c in row]
        if "Name" in head and "Last Name" in head:
            return {"row": i, "cols": {h: j for j, h in enumerate(head) if h}}
    return None


def mirror(workbook, week_start, got: Mapping[str, Mapping[str, object]],
           *, log=print) -> Dict[str, int]:
    """Copy what was just ticked onto the office's own board.

    `got` is `fillers.plan`'s shape: {column: {name: value}}. Returns a
    count of what was written, skipped for having no row, and skipped for
    the tab having no such column.
    """
    out = {"written": 0, "no_row": 0, "no_column": 0}
    ws = open_week(workbook, week_start)
    if ws is None:
        return out
    try:
        grid = ws.get_all_values()
    except Exception as e:     # noqa: BLE001
        log("  (office copy unreadable: %s)" % type(e).__name__)
        return out
    lay = _layout(grid)
    if not lay:
        log("  (office copy has no Name/Last Name header -- not mirrored)")
        return out

    cols = lay["cols"]
    iN, iL = cols.get("Name"), cols.get("Last Name")
    where = {}
    for r in range(lay["row"] + 1, len(grid)):
        row = grid[r]
        first = row[iN] if iN is not None and iN < len(row) else ""
        last = row[iL] if iL is not None and iL < len(row) else ""
        for key in B.name_keys(first, last):
            where.setdefault(key, r)

    writes = []
    for column, people in (got or {}).items():
        j = cols.get(column)
        if j is None:
            out["no_column"] += len(people or {})
            continue
        for name, value in (people or {}).items():
            r = None
            for key in B.name_keys_of(name):
                if key in where:
                    r = where[key]
                    break
            if r is None:
                out["no_row"] += 1
                continue
            writes.append((r + 1, j + 1, office_value(value)))

    if not writes:
        return out
    try:
        import gspread.utils as GU
        ws.batch_update(
            [{"range": GU.rowcol_to_a1(r, c), "values": [[v]]}
             for r, c, v in writes],
            value_input_option="USER_ENTERED")
        out["written"] = len(writes)
        log("  mirrored %d cell(s) onto %s" % (len(writes), ws.title))
    except Exception as e:     # noqa: BLE001
        log("  (could not mirror onto %s: %s)" % (ws.title, type(e).__name__))
    return out
