# -*- coding: utf-8 -*-
"""El Paso new starts -> the 'New Starts - El Paso' box of Raf's Sales Board.

Eve 2026-12-04: "mientras algemar siga teniendo new starts en el funnel de El
Paso, esos new starts estén en la sección New Starts El Paso de la sales board
de Rafael". Until now they were typed in by hand (12/1 by Claude, on Eve's ask).

WHERE THEY COME FROM. Algemar's people (AppStream 23965, 'Algemar Kennel El
Paso', a funnel under Raf's name) never pass through Raf's OBCL. AppStream's
Retention Details 'New Starts Showed Up' for each day of the week is the list
-- the same read appstream_new_starts does, and the one checked by hand on
11/26 against the calendar's FIRST DAY OF TRAINING / Show Up = Yes.

WHAT A NEW ROW GETS:
    Classroom  the name, capitalized
    Email      from AppStream
    Location   'El Paso'
    Team       the team most of the box already carries (Se7en Sins on WE 12.6);
               blank if the box has nobody yet -- never guessed
    Campaign   ATT (Algemar is an ATT Fiber owner; "Att & fiber are the same
               thing", Raf 12/4)
    Trainers   left blank: AppStream's 'Done By' is who loaded the row, not
               the trainer (Eve 11/26)

Someone already in the El Paso box, OR in the New Starts/Raf box, OR on the
roster is not added again (said in the output). The new row takes the look,
dropdowns included, of the box's first row, so it never comes in unformatted.

TUESDAY + WEDNESDAY 4am on Lucy 1 (AppStream login): covers Monday..yesterday,
so Tuesday adds Monday's starts and Wednesday adds Tuesday's. Re-running is
safe: nobody is added twice.

    python -m automations.el_paso_new_starts_box.run                     # dry: prints only
    python -m automations.el_paso_new_starts_box.run --write
    python -m automations.el_paso_new_starts_box.run --rows-csv output/el_paso_new_starts_2026-11-23.csv
    python -m automations.el_paso_new_starts_box.run --tab "Sales Board WE 12.6 SANDBOX" --write
Python 3.9-safe.
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import sys
from typing import Dict, List, Optional, Tuple

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:                                          # noqa: BLE001
    pass

from automations.new_starts_box import box as X
from automations.new_starts_box import config as C
from automations.new_starts_box.names import match, norm

OFFICE = "23965"
SHOWED_UP = "New Starts Showed Up"
LOCATION = "El Paso"


def week_days(day: dt.date) -> List[dt.date]:
    """Monday .. the day before `day`, inside `day`'s week ([] on a Monday)."""
    mon = day - dt.timedelta(days=day.weekday())
    return [mon + dt.timedelta(days=i) for i in range((day - mon).days)]


def find_el_paso(grid) -> Optional[Tuple[int, Dict[str, int], int, int]]:
    """(header row, {label: col}, first data row, last row of the grid)."""
    title = next((r for r in range(1, len(grid) + 1)
                  if norm(X.cell(grid, r, X.NAME_COL)) == norm(C.EL_PASO_TITLE)), None)
    if not title:
        return None
    hrow = title + 1
    cols = {" ".join(X.cell(grid, hrow, c).split()): c
            for c in range(1, X.width(grid) + 1) if X.cell(grid, hrow, c).strip()}
    first = hrow + 1
    while first <= len(grid) and "roll call" in {
            X.cell(grid, first, c).strip().lower() for c in range(1, X.width(grid) + 1)}:
        first += 1
    return hrow, cols, first, len(grid)


def _names(grid, r0: int, r1: int) -> List[str]:
    return [X.cell(grid, r, X.NAME_COL).strip() for r in range(r0, r1 + 1)
            if X.cell(grid, r, X.NAME_COL).strip()]


def plan(grid, people: List[Tuple[str, str]]) -> Tuple[List[dict], List[str], int]:
    """([{row, cells: {col: value}}], notes, model row) for people = [(name, email)]."""
    box = find_el_paso(grid)
    if not box:
        raise RuntimeError("no %r box in col C -- renamed or gone. Nothing written."
                           % C.EL_PASO_TITLE)
    hrow, cols, first, end = box
    if C.BOX_NAME_LABEL not in cols:
        raise RuntimeError("the %r header row (%d) has no %r column. Nothing written."
                           % (C.EL_PASO_TITLE, hrow, C.BOX_NAME_LABEL))
    here = _names(grid, first, end)
    try:
        raf_h, _ = X.find_box(grid)
        raf = [n for _r, n in X.entries(grid, raf_h)]
    except RuntimeError:                  # Raf's box renamed: El Paso still goes
        raf = []
    roster = _names(grid, 4, X.last_roster_row(grid))
    # EMAIL TOO (12/4): AppStream had 'Luis Rodriguez' at fernandomanci...@,
    # the board 'Luis Mancillas (Wk 2)' -- same person, another surname typed.
    emails = _emails(grid)

    teams = [X.cell(grid, r, cols[C.BOX_TEAM_LABEL]).strip()
             for r in range(first, end + 1)
             if C.BOX_TEAM_LABEL in cols and X.cell(grid, r, X.NAME_COL).strip()]
    teams = [t for t in teams if t]
    team = collections.Counter(teams).most_common(1)[0][0] if teams else ""

    notes: List[str] = []
    free = [r for r in range(first, end + 1) if not X.cell(grid, r, X.NAME_COL).strip()]
    # rows past the box's last name only: a blank row people left between
    # names stays where it is
    last_named = max([r for r in range(first, end + 1)
                      if X.cell(grid, r, X.NAME_COL).strip()] or [first - 1])
    free = [r for r in free if r > last_named]
    nxt = end + 1
    out: List[dict] = []
    seen: List[str] = []
    for name, email in people:
        full = _cap(name)
        if not norm(full) or norm(full) in seen:
            continue
        seen.append(norm(full))
        by_mail = emails.get((email or "").strip().lower())
        if by_mail:
            notes.append("%s: same email as %r on the board -- not added" % (full, by_mail))
            continue
        for where, names in (("the El Paso box", here), ("the New Starts/Raf box", raf),
                             ("the roster", roster)):
            hit, why = match(full, [(n, n) for n in names])
            if hit:
                notes.append("%s: already in %s as %r -- not added" % (full, where, hit))
                break
        else:
            row = free.pop(0) if free else nxt
            if row == nxt:
                nxt += 1
            cells = {cols[C.BOX_NAME_LABEL]: full}
            for label, value in (("Email", email), (C.BOX_LOCATION_LABEL, LOCATION),
                                 (C.BOX_TEAM_LABEL, team),
                                 (C.BOX_CAMPAIGN_LABEL, C.EL_PASO_CAMPAIGN)):
                if value and label in cols:
                    cells[cols[label]] = value
            if not team:
                notes.append("%s: Team left blank -- nobody in the box to take it from" % full)
            out.append({"row": row, "cells": cells, "name": full})
    return out, notes, first


def _emails(grid) -> Dict[str, str]:
    """{email: name} from every 'Email' column the board has -- the roster's
    (row 1) and each box's (its header row)."""
    out: Dict[str, str] = {}
    hdr_rows = [1] + [r for r in range(1, len(grid) + 1)
                      if norm(X.cell(grid, r, X.NAME_COL)) == norm(C.BOX_NAME_LABEL)]
    for h in hdr_rows:
        col = next((c for c in range(1, X.width(grid) + 1)
                    if X.cell(grid, h, c).strip().lower() == "email"), None)
        if not col:
            continue
        for r in range(h + 1, len(grid) + 1):
            mail = X.cell(grid, r, col).strip().lower()
            name = X.cell(grid, r, X.NAME_COL).strip()
            if "@" in mail and name:
                out.setdefault(mail, name)
    return out


def _cap(name: str) -> str:
    from automations.shared import name_case
    return name_case.titlecase_name(" ".join((name or "").split()))


def from_appstream(days: List[dt.date]) -> List[Tuple[str, str]]:
    from automations.appstream_new_starts.run import pull
    rows = pull(OFFICE, days)
    return [(r[2], r[4]) for r in rows if r[0] == SHOWED_UP and r[2].strip()]


def from_csv(path: str) -> List[Tuple[str, str]]:
    with open(path, encoding="utf-8") as f:
        return [(r.get("name", ""), r.get("email", "")) for r in csv.DictReader(f)]


def apply(ws, todo: List[dict], model: int) -> int:
    """The model row's look + dropdowns onto every new row, then the values,
    each as ONE batch."""
    if not todo:
        return 0
    width = ws.col_count
    reqs = [{"copyPaste": {
        "source": {"sheetId": ws.id, "startRowIndex": model - 1, "endRowIndex": model,
                   "startColumnIndex": 0, "endColumnIndex": width},
        "destination": {"sheetId": ws.id, "startRowIndex": t["row"] - 1,
                        "endRowIndex": t["row"], "startColumnIndex": 0,
                        "endColumnIndex": width},
        "pasteType": kind}}
        for t in todo if t["row"] != model
        for kind in ("PASTE_FORMAT", "PASTE_DATA_VALIDATION")]
    if reqs:
        ws.spreadsheet.batch_update({"requests": reqs})
    ws.batch_update([{"range": X.a1(t["row"], c), "values": [[v]]}
                     for t in todo for c, v in t["cells"].items()],
                    value_input_option="USER_ENTERED")
    return len(todo)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--day", help="YYYY-MM-DD; default today")
    ap.add_argument("--tab", help="board tab to write (default: the week's)")
    ap.add_argument("--write", action="store_true", help="write; default prints only")
    ap.add_argument("--rows-csv", help="name,email CSV instead of AppStream (testing)")
    a = ap.parse_args(argv)
    day = dt.date.fromisoformat(a.day) if a.day else dt.date.today()
    days = week_days(day)
    if not days and not a.rows_csv:
        print("Monday: nobody has started yet this week -- nothing to do")
        return 0

    from automations.recruiting_report.fill import _client
    from automations.new_starts_box import sources as S
    book = _client().open_by_key(C.SPREADSHEET_ID)
    ws = S.open_tab(book, a.tab or C.board_tab(day), "this week's sales board")
    grid = ws.get_all_values()

    try:
        people = from_csv(a.rows_csv) if a.rows_csv else from_appstream(days)
    except Exception as e:                                 # noqa: BLE001
        print("FAILED reading AppStream %s: %s: %s" % (OFFICE, type(e).__name__, e))
        return 1
    print("El Paso new starts -> %r | AppStream %s %s..%s: %d showed up"
          % (ws.title, OFFICE, days[0] if days else "-", days[-1] if days else "-",
             len(people)))
    todo, notes, model = plan(grid, people)
    for n in notes:
        print("  - " + n)
    for t in todo:
        print("  %s row %d: %s" % ("ADD" if a.write else "DRY", t["row"], " | ".join(
            "%s=%s" % (X.a1(t["row"], c)[:-len(str(t["row"]))], v)
            for c, v in sorted(t["cells"].items()))))
    if not a.write:
        print("  dry run -- nothing written (add --write)")
        return 0
    print("  added %d to %r" % (apply(ws, todo, model), ws.title))
    return 0


if __name__ == "__main__":
    sys.exit(main())
