"""Owners' New Starts box -> the board, part of the Monday roll (week_tab.py).

Eve 2026-12-14 ("eso debe ser parte del roleo"): Cy's 2nd weeks were missing
because nobody moved them out of the New Starts box under the board. Cy and
Joe Logan got it in alphalete_sales_board/week_roll.py; this is the same rule
for the owners week_tab.py rolls (Rashad, Cody, Omar, Algemar, Vincent, ...):

  * came in (any roll call in the box) and not terminated / quit -> first spare row of
    the new tab as '2nd Wk', with trainer, team, location; the box row empties;
  * already on the board, or terminated / quit -> the box row empties;
  * never came in (no roll call / Rescheduled / NoShow), a start that was
    delayed, or a name that may be somebody already on the board ('Orlando' /
    'Orlando Diaz') -> stays in the box with its roll call blank.

The name goes up as typed: these boards do not move a '(Wk 2)' tag along.
Nobody can tell from here whether a person with one 'Here' on Monday and
nothing after it quit, so those go up too and Eve gets their names by DM.
"""
from __future__ import annotations

import difflib
import re
from typing import Dict, List

from automations.alphalete_sales_board import week_roll as WR
from automations.sales_board_fixer import checks as K

CAME_NOT = WR.NEVER_CAME | {"NO-SHOW", "NS"}
LATER_DAYS = ("THURSDAY", "FRIDAY", "SATURDAY")
DELAYED = re.compile(r"\bdelay|\bresched", re.I)
WEEK_STATUS = re.compile(r"^\s*[1-5](?:st|nd|rd|th)\s+w", re.I)
SECOND = re.compile(r"^\s*2nd\s+w(?:ee)?k\s*$", re.I)


def same_person_maybe(a: str, b: str) -> bool:
    """Two plain names that can be one person: a typo apart, or one of them is
    only the first name of the other."""
    if not (a and b):
        return False
    x, y = a.split(), b.split()
    if (len(x) == 1) != (len(y) == 1) and x[0] == y[0]:
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


def _key(name) -> str:
    """'Justin Redus Wk2 (NC)' -> 'JUSTIN REDUS' (Cody types the week bare)."""
    return WR._plain(re.sub(r"\bwk\s*\d\b", " ", re.sub(r"\(.*?\)", " ", str(name or "")), flags=re.I))


def plan(values, formulas, raw, spare_cols=()) -> Dict[str, object]:
    """{"cells": {A1: value}, "up": [name], "check": [name], "stay": [name]}
    off LAST week's tab; row numbers are the same on the copy. spare_cols = the
    week-total columns: a nameless row that still carries a gone rep's totals
    is not a spare one."""
    out: Dict[str, object] = {"cells": {}, "up": [], "check": [], "stay": []}
    lay = K.layout(values)
    nc, banner = lay.name_col, values[lay.day_row - 1]
    first, last = K.block_rows(values)
    title, top, end = WR.new_starts_box(values, last + 1, nc)
    head = next((values[r - 1] for r in range(title, top)
                 if WR._norm(WR._cell(values, r, nc)) == "CLASSROOM"), None) if title else None
    if head is None:
        return out
    call_row = next((values[r - 1] for r in range(title, top)
                     if "ROLL CALL" in {WR._norm(x) for x in values[r - 1]}), [])
    calls_at = [c for c, x in enumerate(call_row, 1) if WR._norm(x) == "ROLL CALL"]
    later = [c for c in (WR._col_of(head, d) for d in LATER_DAYS) if c]
    width = max(i for i, x in enumerate(head, 1) if str(x).strip())
    box_c = {k: WR._col_of(head, h) for k, h in
             (("TRAINER", "TRAINERS"), ("TEAM", "TEAM"), ("LOCATION", "LOCATION"))}
    col = {k: WR._col_of(banner, k) for k in
           ("TRAINER", "TEAM", "LOCATION", "DIRECT DEPOSIT", WR.FIELD_STATUS, WR.LEADERSHIP)}
    reps, spare = [], []
    for r in range(first, last + 1):
        if str(WR._cell(values, r, nc)).strip():
            reps.append(r)
        elif any(str(x).startswith("=") for x in formulas[r - 1][nc:]) \
                and not any(WR._cell(raw, r, c) not in ("", None, 0, "0") for c in spare_cols):
            spare.append(r)
    board = [_key(WR._cell(values, r, nc)) for r in reps]

    def used(k):
        return [str(WR._cell(values, r, col[k])).strip() for r in reps] if col[k] else []
    # Salik's 'Field Status' says LVL-1 and Dover's is empty: only a board that
    # counts weeks gets one
    statuses = used(WR.FIELD_STATUS)
    status = next((s for s in statuses if SECOND.match(s)), "2nd Wk") \
        if any(WEEK_STATUS.match(s) for s in statuses) else ""
    level = "Entry Level" if "Entry Level" in used(WR.LEADERSHIP) else ""

    cells: Dict[str, object] = out["cells"]
    for r in range(top, end + 1):
        name = " ".join(str(WR._cell(values, r, nc)).split())
        if not name or WR._box_header(values[r - 1], nc):
            continue                       # Rashad keeps a trainer list in the box: not a person
        calls = {WR._norm(WR._cell(values, r, c)) for c in calls_at}
        key = _key(name)
        gone = calls & WR.BOX_GONE
        if not gone and key not in board:
            if calls <= CAME_NOT or DELAYED.search(name) or not spare \
                    or any(same_person_maybe(key, b) for b in board):
                if not calls <= CAME_NOT:
                    out["stay"].append(name)
                for c in calls_at:
                    if str(WR._cell(values, r, c)).strip() and WR._typed(formulas, r, c):
                        cells[K.col_letter(c) + str(r)] = ""
                continue
            to = spare.pop(0)
            vals = {k: str(WR._cell(values, r, c)).strip() if c else "" for k, c in box_c.items()}
            vals["TEAM"] = vals["TEAM"] or WR._trainer_team(
                values, reps, nc, col["TRAINER"], col["TEAM"], vals["TRAINER"])
            vals.update({WR.FIELD_STATUS: status, WR.LEADERSHIP: level})
            cells[K.col_letter(nc) + str(to)] = name
            for k, v in vals.items():
                if v and col[k]:
                    cells[K.col_letter(col[k]) + str(to)] = v
            board.append(key)
            out["up"].append(name)
            if later and not any(str(WR._cell(values, r, c)).strip() for c in later):
                out["check"].append(name)
        for c in range(1, width + 1):
            v = WR._cell(raw, r, c)        # a checkbox keeps its FALSE
            if v not in ("", None, False) and WR._typed(formulas, r, c):
                cells[K.col_letter(c) + str(r)] = False if v is True else ""
    return out


def refilter_request(sh, title: str) -> List[dict]:
    """These boards hide the 'Extra' rows with a filter, and a row written by
    the API stays hidden until that same filter is applied again."""
    meta = sh.fetch_sheet_metadata({"fields": "sheets(properties(title),basicFilter)"})
    f = next((s.get("basicFilter") for s in meta["sheets"] if s["properties"]["title"] == title), None)
    if not f:
        return []
    # filterSpecs = criteria said twice, refused; sortSpecs would sort the board
    # again (the test copy of Rashad's came out Z to A, 12/14)
    f = {k: v for k, v in f.items() if k not in ("filterSpecs", "sortSpecs")}
    return [{"setBasicFilter": {"filter": f}}]


def message(owner: str, p: Dict[str, object]) -> str:
    """The DM line for Eve, '' when there is nothing to look at."""
    parts = []
    if p["check"]:
        parts.append("moved up as 2nd week, but no roll call after Wednesday: " + ", ".join(p["check"]))
    if p["stay"]:
        parts.append("left in the New Starts box (delayed start, or may already be on the board): "
                     + ", ".join(p["stay"]))
    return "%s: %s" % (owner, "; ".join(parts)) if parts else ""
