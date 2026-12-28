"""Next week's tabs on our own Sales Board, made by Lucy every Monday (Eve
2026-10-26, Loom of her hand roll: "refresh de alphalete sales board todos los
lunes después de que lucy llena y postea la sales board del domingo").

Runs in the 4am batch right after `alphalete_production` posted Sunday's board.
It copies 'Sales Board WE <last Sunday>' to 'Sales Board WE <this Sunday>' and
does on the COPY what Eve did by hand:

  * WEEKLY HISTORY (rows under the board stats, grouped, newest visible): the
    week that just closed goes on top -- its TOTALS row as values, labelled with
    its dates 'WE 10/19 - 10/25'; the older rows stay in the collapsed group.
  * LAST WEEK'S TOTALS = the old RUNNING WEEK TOTALS, PRIOR = the old LAST
    (values; the running ones are formulas and start again by themselves).
  * Terminated reps are deleted: 'T' in the Sunday Apps cell, or 'Terminated'
    on their row of the New Starts box.
  * 'F' in the Sunday Apps cell: the row comes off next week's board too, but the
    rep is NOT terminated (Raf 2026-11-08, Eve's OK). terminated_reps only reads
    'T', so Slack and OwnerVille stay as they are. Eve gets the names by DM.
    'FFP' in Sunday's Roll Call does the same (Raf 2026-12-11: two reps marked
    FFP there, with no F in Apps, came back on WE 12.13). Only Sunday counts.
  * Field Status one week further, and the name with it (Eve: "queremos
    mantener trackeado solo a los que son week 2 y 3"):
        1st Wk -> 2nd Wk, name + ' (Wk 2)', Leadership 'In Training' -> 'Entry Level'
        2nd Wk -> 3rd Wk, '(Wk 2)' -> '(Wk 3)'
        3rd Wk -> 4th Wk, '(Wk 3)' comes off
        4th Wk -> 5th wk+
  * every typed day cell (Int .. Cx, Roll Call) goes blank -- formulas stay,
    "se completa con fórmula" -- and the reps are sorted A-Z, Extra rows last.
  * the New Starts box is emptied ("ya están transferidos"). First every name
    in it is checked against the board: one missing is DM'd to Eve, not added.
  * 'Week 1 again?' checkbox ticked in the box (Eve 2026-12-02, Raf: came in
    but never went to the field, next week is their real Week 1): the row
    STAYS in the box -- its Mon-Sat Roll Call goes blank and the checkbox is
    UNticked (so the week after they move up like any 1st week); everything
    else is left as it is. Not DM'd as missing; if somebody already put them
    on the board, they stay '1st Wk' there.
  * row 2 day numbers and the C3 'WE m/d - m/d' label move to the new week.

The Line Up is NOT made here: a person refreshes it by hand on Fridays (Eve,
2026-11-02). Once this week's Line Up tab exists, Stations' formulas are pointed
at it if they still read last week's. Lanes rolls by itself on Tuesday (lanes.py).

LINE UP NAMES FOLLOW THE BOARD (Eve 2026-11-09). The roll renames reps '(Wk 2)' /
'(Wk 3)', and the Line Up made on Friday still has the old names. Each car-ride
cell with a dropdown takes that same person's option, exactly as the dropdown
spells it, never free text. Names not on the board (road trips) stay as they are.

TERMINATED ON SUNDAY (Eve 2026-12-14). The Line Up is made on Friday; a 'T' on
Sunday takes the rep off the board but they stayed in their car ride and in OFF
(lineup_pool.py only reads TODAY's Roll Call). Monday moves them to the Line
Up's Terminated list. Only people with the T and not on this week's board: an F
/ FFP, a road trip or any other name stays where it is.

CLOSED WEEK RE-READ (Eve 2026-11-09). The roll copies last week's numbers early
Monday, but the form's late transfers land on last week's tab at 5, 6 and 8am: WE
11.08 went to 380 apps while the new tab's history and Last Week stayed on 375.
So on Mondays deploy/sale_transfers.sh runs `--sync-closed-week` after the 8am
transfers: this week's history line, TOTALS and rep Last Week cells take last
week's tab again. Last week's tab is the source and is never written.

Nothing on last week's tabs is touched. This week's tab already there =
nothing to do (Eve made 11.1 by hand on 10/26); last week's missing = refuse
and DM Eve. Writes only with --apply.

    python -m automations.alphalete_sales_board.week_roll                   # preview
    python -m automations.alphalete_sales_board.week_roll --apply
    python -m automations.alphalete_sales_board.week_roll --sheet <sandbox id> --today 2026-10-26 --apply
"""
from __future__ import annotations

import argparse
import datetime as dt
import difflib
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001 -- Windows console, best effort
    pass

from automations.alphalete_sales_board import config as C
from automations.sales_board_fixer import checks as K

BOARD_PREFIX = "Sales Board WE"
LINEUP_PREFIX = "Line Up WE"
STATIONS = "Stations"
DATED = re.compile(r"^\s*(Sales Board|Line Up) WE\s+(\d{1,2})\.(\d{1,2})\s*$", re.I)

RUNNING, LAST, PRIOR = "RUNNING WEEK TOTALS", "LAST WEEK'S TOTALS", "PRIOR WEEK'S TOTALS"
FIELD_STATUS = "FIELD STATUS"
LEADERSHIP = "LEADERSHIP STATUS"
WEEK_N = re.compile(r"^\s*([1-5])(?:st|nd|rd|th)\s+wk\+?\s*$", re.I)
WK_TAG = re.compile(r"\s*\(\s*Wk\s*\d\s*\)\s*$", re.I)
WE_LABEL = re.compile(r"^\s*WE\s*\d", re.I)
NEW_STARTS = "NEW STARTS"            # 'New Starts/Raf'
TERMINATED = "TERMINATED"
OFF_BOARD_MARK = "F"                 # Sunday Apps: off the board, not terminated
FFP = "FFP"                          # Sunday Roll Call: same as the F
ORDINAL = {1: "1st", 2: "2nd", 3: "3rd", 4: "4th", 5: "5th"}
HOLD_FILE = Path(__file__).with_name("new_starts_hold.json")


def held_names(monday: dt.date, path: Path = HOLD_FILE) -> Dict[str, str]:
    """{normalized name: name} of the reps that stay New Starts on THIS roll
    (Raf 2026-11-28, Zyon Wells: "technically starting monday, keep him on new
    start sales board next week"). A hold counts only on its own roll_monday."""
    try:
        holds = json.loads(path.read_text(encoding="utf-8")).get("holds", [])
    except FileNotFoundError:
        return {}
    return {_norm(base_name(h["name"])): h["name"].strip() for h in holds
            if str(h.get("roll_monday", "")) == monday.isoformat()}


def added_names(monday: dt.date, path: Path = HOLD_FILE) -> List[str]:
    """Names the roll of THIS monday writes into the New Starts/Raf box: people
    not on last week's tab at all (Raf 2026-12-06, LinkedIn funnel: orientation
    Wednesday, first day Monday -- "add them to the new start sales board when
    we remake the sales board this Monday"). Only on its own roll_monday."""
    try:
        adds = json.loads(path.read_text(encoding="utf-8")).get("adds", [])
    except FileNotFoundError:
        return []
    return [a["name"].strip() for a in adds
            if str(a.get("roll_monday", "")) == monday.isoformat()]


WEEK1_AGAIN = "WEEK 1 AGAIN"         # box header 'Week 1 again?' (checkbox column)


def _box_header(row, name_col: int = 3) -> bool:
    """A title / header row of a New Starts box ('New Starts/Raf', 'New Starts
    - El Paso', 'Classroom', the 'Roll Call' sub-row) -- never a person."""
    c = _norm(row[name_col - 1] if len(row) >= name_col else "")
    return c.startswith(NEW_STARTS) or c == "CLASSROOM" \
        or "ROLL CALL" in {_norm(x) for x in row}


def week1_again_cells(values, start: int, name_col: int) -> List[Tuple[int, int, str]]:
    """[(row, checkbox col, name)] of the box rows whose 'Week 1 again?'
    checkbox is ticked (Eve 2026-12-02, Raf: a new start who came in but didn't
    go to the field -- next week is their real Week 1). Every box below `start`
    counts (New Starts/Raf and New Starts - El Paso); the column is found by
    its header, per box."""
    out: List[Tuple[int, int, str]] = []
    col = 0
    for r in range(start, len(values) + 1):
        row = values[r - 1]
        hit = next((i + 1 for i, x in enumerate(row) if WEEK1_AGAIN in _norm(x)), 0)
        if hit:
            col = hit
            continue
        name = str(_cell(values, r, name_col)).strip()
        if col and name and _norm(_cell(values, r, col)) == "TRUE":
            out.append((r, col, name))
    return out


def week1_again(values, start: int, name_col: int) -> Dict[str, str]:
    """{normalized name: name} of the ticked 'Week 1 again?' rows."""
    return {_norm(base_name(n)): n for _, _, n in week1_again_cells(values, start, name_col)}


def tab_title(prefix: str, sunday: dt.date) -> str:
    return "%s %d.%d" % (prefix, sunday.month, sunday.day)


def find_tab(titles, prefix: str, sunday: dt.date) -> Optional[str]:
    """The tab of that week: 'Line Up WE 11.01' counts as 11.1 too."""
    for t in titles:
        m = DATED.match(t)
        if m and m.group(1).lower() == prefix.split(" WE")[0].lower() \
                and (int(m.group(2)), int(m.group(3))) == (sunday.month, sunday.day):
            return t
    return None


def _norm(s) -> str:
    return " ".join(str(s or "").split()).upper()


def _cell(grid, r: int, c: int):
    return grid[r - 1][c - 1] if 0 < r <= len(grid) and 0 < c <= len(grid[r - 1]) else ""


def _typed(formulas, r: int, c: int) -> bool:
    return not str(_cell(formulas, r, c)).startswith("=")


def _col_of(row, label: str) -> int:
    return next((i + 1 for i, x in enumerate(row) if _norm(x) == label), 0)


def _label_cols(row, label: str) -> List[int]:
    """1-based columns under a banner like LAST WEEK'S TOTALS: from it up to
    the next filled cell of the banner row."""
    start = _col_of(row, label)
    if not start:
        return []
    end = next((i for i in range(start, len(row)) if str(row[i]).strip()), len(row))
    return list(range(start, end + 1))


SPLIT_LABELS = ("ATT TOTALS", "SPECTRUM TOTALS")


def split_rows(values, tot: int) -> Dict[str, int]:
    """{'ATT TOTALS': row, 'SPECTRUM TOTALS': row}: the campaign rows right
    under TOTALS (Raf 2026-11-30), found by their col-C label. Missing on tabs
    made before 11/30 -- then {}."""
    nc = K.layout(values).name_col
    out: Dict[str, int] = {}
    for r in range(tot + 1, min(tot + 4, len(values)) + 1):
        label = " ".join(str(_cell(values, r, nc)).split()).upper()
        if label in SPLIT_LABELS:
            out[label] = r
    return out


def base_name(name: str) -> str:
    return WK_TAG.sub("", str(name)).strip()


def next_status(status: str, spelled: Dict[int, str]) -> Optional[Tuple[int, str]]:
    """'1st Wk' -> (1, '2nd Wk'). The board's own spelling wins ('5th wk+')."""
    m = WEEK_N.match(str(status))
    if not m or int(m.group(1)) >= 5:
        return None
    n = int(m.group(1))
    return n, spelled.get(n + 1) or ("%s Wk%s" % (ORDINAL[n + 1], "+" if n + 1 == 5 else ""))


def next_name(name: str, old_week: int) -> str:
    """Only weeks 2 and 3 carry the tag: 'Ana' (1st) -> 'Ana (Wk 2)' ->
    'Ana (Wk 3)' -> 'Ana'."""
    bare = base_name(name)
    if old_week == 1:
        return bare + " (Wk 2)"
    if old_week == 2:
        return bare + " (Wk 3)"
    if old_week == 3:
        return bare
    return name


def week_label(monday: dt.date) -> str:
    sun = monday + dt.timedelta(days=6)
    return "WE %d/%d - %d/%d" % (monday.month, monday.day, sun.month, sun.day)


def day_columns(values) -> List[Tuple[int, int, int]]:
    """[(apps col, first col, last col)] of each day block, Monday..Sunday.
    A block runs to the column before the next day's Apps (Thursday's Roll
    Call has no header); Sunday's ends at its Roll Call."""
    blocks = K.day_blocks(values)
    starts = sorted(cols["apps"] for cols in blocks.values() if "apps" in cols)
    out = []
    for i, a in enumerate(starts):
        if i + 1 < len(starts):
            end = starts[i + 1] - 1
        else:
            sun = next(cols for cols in blocks.values() if cols.get("apps") == a)
            end = sun.get("roll call") or max(c for h, c in sun.items()
                                              if h in ("cx", "avg app per tt", "tk"))
        out.append((a, a + 1, end))
    return out


def new_starts_box(values, start: int, name_col: int = 3) -> Tuple[int, int, int]:
    """(title row, first data row, last data row) of the 'New Starts/Raf'
    box under the board, 0s when there is none. The box sits in the board's own
    name column: C on ours, B on the owners' template (Cy, Joe Logan) -- read
    as C everywhere, Cy's box was never seen and his 2nd weeks stayed in it
    (12/14)."""
    title = next((r for r in range(start, len(values) + 1)
                  if _norm(_cell(values, r, name_col)).startswith(NEW_STARTS)), 0)
    if not title:
        return 0, 0, 0
    first = title + 1
    while first <= len(values) and (_norm(_cell(values, first, name_col)) == "CLASSROOM"
                                    or "ROLL CALL" in {_norm(x) for x in values[first - 1]}):
        first += 1
    return title, first, len(values)


RESCHEDULED = {"RESCHEDULED", "RESCHEDULE"}      # the team types both
NEVER_CAME = {"", "NOSHOW", "NO SHOW"} | RESCHEDULED
# a New Starts roll call that says they left: Rashad types 'Quit' (Eve 2026-12-28)
BOX_GONE = {TERMINATED, "T", "QUIT"}


def _plain(name) -> str:
    """'Ana Other (NC)' -> 'ANA OTHER'."""
    return _norm(re.sub(r"\(.*?\)", " ", str(name or "")))


def _trainer_team(values, rows, nc: int, tr_c: int, team_c: int, trainer: str) -> str:
    """The team of the trainer the box names, '' unless there is ONE answer:
    the trainer's own row ('Gary' -> Gary Full), else the team of the
    reps that trainer already has (a trainer who is not on the board)."""
    t = _plain(trainer)
    if not (t and team_c):
        return ""
    own = [r for r in rows if _plain(_cell(values, r, nc)) == t] or \
          [r for r in rows if _plain(_cell(values, r, nc)).split(" ")[0].startswith(t)]
    theirs = [r for r in rows if tr_c and _plain(_cell(values, r, tr_c)) == t]
    for group in (own, theirs):
        teams = {str(_cell(values, r, team_c)).strip() for r in group} - {""}
        if len(teams) == 1:
            return teams.pop()
    return ""


def promote_plan(values, formulas, ns_title: int, ns_first: int, ns_last: int,
                 rc_cols, spelled, on_board, gone, held) -> Dict[str, object]:
    """New Starts still in the box -> spare rows of the board, as 2nd weeks.

    {"cells": {a1: value}, "promoted": [name], "stay": {normalized: name}}
    Eve 2026-12-14: moving them up is part of the Monday roll. Goes up: whoever
    came in (any roll call) and is not terminated, in the box or on the board.
    Stays in the box, roll call blank: whoever never came (only Rescheduled /
    NoShow), a name too close to one already on the board, or no spare row."""
    lay = K.layout(values)
    nc, banner = lay.name_col, values[lay.day_row - 1]
    first, last = K.block_rows(values)
    col = {k: _col_of(banner, k) for k in
           ("TRAINER", "TEAM", "LOCATION", "DIRECT DEPOSIT", FIELD_STATUS, LEADERSHIP)}
    head = next((values[r - 1] for r in range(ns_title, ns_first)
                 if _norm(_cell(values, r, nc)) == "CLASSROOM"), [])
    reps = [r for r in range(first, last + 1) if str(_cell(values, r, nc)).strip()]
    spare = [r for r in range(first, last + 1) if r not in reps
             and any(str(x).startswith("=") for x in formulas[r - 1][nc:])]
    out: Dict[str, object] = {"cells": {}, "promoted": [], "stay": {}}
    here = {_plain(n) for n in on_board}
    out_names = {_plain(n) for n in gone}
    for r in range(ns_first, ns_last + 1):
        name = str(_cell(values, r, nc)).strip()
        key = _norm(base_name(name))
        if not name or _box_header(values[r - 1], nc) or key in held \
                or _plain(name) in here or _plain(name) in out_names:
            continue
        calls = {_norm(_cell(values, r, c)) for c in rc_cols}
        if calls & BOX_GONE:
            continue
        near = any(difflib.SequenceMatcher(None, _plain(name), n).ratio() >= 0.85
                   for n in here)
        if calls <= NEVER_CAME or near or not spare:
            out["stay"][key] = name
            continue
        to = spare.pop(0)
        box = {k: str(_cell(values, r, _col_of(head, h))).strip()
               for k, h in (("TRAINER", "TRAINERS"), ("TEAM", "TEAM"), ("LOCATION", "LOCATION"))}
        vals = dict(box, **{FIELD_STATUS: spelled.get(2) or "2nd Wk", LEADERSHIP: "Entry Level"})
        vals["TEAM"] = box["TEAM"] or _trainer_team(
            values, reps, nc, col["TRAINER"], col["TEAM"], box["TRAINER"])
        out["cells"][K.col_letter(nc) + str(to)] = next_name(name, 1)
        for k, v in vals.items():
            if v and col[k]:
                out["cells"][K.col_letter(col[k]) + str(to)] = v
        dd = col["DIRECT DEPOSIT"]          # a spare row's FALSE is a placeholder
        if dd and _norm(_cell(values, to, dd)) == "FALSE":
            out["cells"][K.col_letter(dd) + str(to)] = ""
        here.add(_plain(name))
        out["promoted"].append(name)
    return out


def plan(values, formulas, raw, monday: dt.date,
         held: Optional[Dict[str, str]] = None,
         adds: Optional[List[str]] = None, promote: bool = False) -> Dict[str, object]:
    """Everything the copy needs, read off LAST week's tab (values/formulas/raw
    = formatted / FORMULA / UNFORMATTED_VALUE). Row numbers are the old tab's.
    held = held_names(): those stay New Starts one more week (box row kept,
    Field Status not moved).
    promote = an owner's board: the New Starts nobody moved up during the week
    go onto the new tab as 2nd weeks (promote_plan). Ours has first_weeks for
    that, every Saturday."""
    held = dict(held_names(monday) if held is None else held)
    kept: List[str] = []
    lay = K.layout(values)
    nc = lay.name_col
    first, last = K.block_rows(values)
    tot = last + 1
    banner = values[lay.day_row - 1]
    cells: Dict[str, object] = {}

    # New Starts box: who was terminated there, who never reached the board
    ns_title, ns_first, ns_last = new_starts_box(values, tot, nc)
    # 'Week 1 again?' ticked = stays in the box one more week, roll call wiped
    ticked = week1_again_cells(values, ns_title, nc) if ns_title else []
    again = {_norm(base_name(n)): n for _, _, n in ticked}
    held.update(again)
    # ...and the tick comes off on the new tab, so the week after they move up
    # like any 1st week (Eve 2026-12-02: "lo destildes solo")
    for r, c, _ in ticked:
        cells[K.col_letter(c) + str(r)] = False
    rc_cols = sorted({c for r in range(ns_title, ns_last + 1) if ns_title
                      for c, x in enumerate(values[r - 1], 1)
                      if _norm(x) == "ROLL CALL"})
    ns_term, ns_names = set(), []
    for r in range(ns_first, ns_last + 1) if ns_title else ():
        name = str(_cell(values, r, nc)).strip()
        if not name or _box_header(values[r - 1], nc):
            continue
        ns_names.append(name)
        if any(_norm(x) == TERMINATED for x in values[r - 1]):
            ns_term.add(_norm(base_name(name)))

    days = day_columns(values)
    sun_apps = days[-1][0] if days else 0
    sun_roll = next((cols.get("roll call", 0) for cols in K.day_blocks(values).values()
                     if sun_apps and cols.get("apps") == sun_apps), 0)
    fs_c, ld_c = _col_of(banner, FIELD_STATUS), _col_of(banner, LEADERSHIP)
    spelled = {}
    for r in range(first, last + 1):
        m = WEEK_N.match(str(_cell(values, r, fs_c))) if fs_c else None
        if m:
            spelled.setdefault(int(m.group(1)), str(_cell(values, r, fs_c)).strip())

    delete, terminated, off_board, renames, on_board = [], [], [], {}, set()
    run_c, last_c, prior_c = (_label_cols(banner, x) for x in (RUNNING, LAST, PRIOR))
    for r in range(first, last + 1):
        name = str(_cell(values, r, nc))
        key = _norm(base_name(name))
        sun_mark = _norm(_cell(values, r, sun_apps))
        if key and (sun_mark == "T" or key in ns_term):
            delete.append(r)
            terminated.append(name.strip())
            continue
        ffp = bool(sun_roll) and _norm(_cell(values, r, sun_roll)) == FFP
        if key and (sun_mark == OFF_BOARD_MARK or ffp):
            delete.append(r)
            off_board.append(name.strip())
            continue
        if key:
            on_board.add(key)
        # last week's totals <- running, prior <- last
        for src, dst in ((run_c, last_c), (last_c, prior_c)):
            for s, d in zip(src, dst):
                v = _cell(raw, r, s)
                if _typed(formulas, r, d) and v != _cell(raw, r, d):
                    cells[K.col_letter(d) + str(r)] = v
        # the typed day cells start blank
        for _, c1, c2 in days:
            for c in range(c1, c2 + 1):
                if _typed(formulas, r, c) and str(_cell(formulas, r, c)).strip():
                    cells[K.col_letter(c) + str(r)] = ""
        # one week further in -- not a held New Start: still his 1st week
        if key in held:
            kept.append(name.strip())
        nxt = next_status(_cell(values, r, fs_c), spelled) \
            if fs_c and key and key not in held else None
        if nxt:
            week, status = nxt
            cells[K.col_letter(fs_c) + str(r)] = status
            new = next_name(name, week)
            if new != name:
                cells[K.col_letter(nc) + str(r)] = new
                renames[name.strip()] = new.strip()
            if week == 1 and ld_c and _norm(_cell(values, r, ld_c)) == "IN TRAINING":
                cells[K.col_letter(ld_c) + str(r)] = "Entry Level"

    # the TOTALS row's own week columns follow the same shift, and so do the
    # ATT / SPECTRUM TOTALS rows under it (Eve 2026-11-30)
    for tr in [tot] + list(split_rows(values, tot).values()):
        for src, dst in ((run_c, last_c), (last_c, prior_c)):
            for s, d in zip(src, dst):
                if _typed(formulas, tr, d) and _cell(raw, tr, s) != _cell(raw, tr, d):
                    cells[K.col_letter(d) + str(tr)] = _cell(raw, tr, s)


    # the dates: row 2 day numbers under each day banner, and the C3 label
    for i, (a, _, _) in enumerate(days):
        if lay.day_row + 1 < lay.sub_row and _typed(formulas, lay.day_row + 1, a) \
                and re.fullmatch(r"\d{1,2}", str(_cell(values, lay.day_row + 1, a)).strip()):
            cells[K.col_letter(a) + str(lay.day_row + 1)] = (monday + dt.timedelta(days=i)).day
    old_label = str(_cell(values, lay.sub_row, nc)).strip()
    if WE_LABEL.match(old_label) and _typed(formulas, lay.sub_row, nc):
        cells[K.col_letter(nc) + str(lay.sub_row)] = week_label(monday)

    up = promote_plan(values, formulas, ns_title, ns_first, ns_last, rc_cols, spelled,
                      on_board, terminated + off_board, held) \
        if promote and ns_title else {"cells": {}, "promoted": [], "stay": {}}
    cells.update(up["cells"])
    held.update(up["stay"])

    # New Starts box: typed cells of its data rows go blank. A held rep keeps
    # the row; only Mon-Sat roll call starts again (Eve 2026-12-02). The box
    # headers (a second box's title, Classroom, Roll Call) are never touched.
    for r in range(ns_first, ns_last + 1) if ns_title else ():
        if _box_header(values[r - 1], nc):
            continue
        if _norm(base_name(_cell(values, r, nc))) in held:
            if str(_cell(values, r, nc)).strip() not in kept:
                kept.append(str(_cell(values, r, nc)).strip())
            for c in range(1, len(values[r - 1]) + 1):
                # 'Rescheduled' gets dragged across the whole row, not only
                # the Roll Call columns
                if (c in rc_cols or _norm(_cell(values, r, c)) in RESCHEDULED) \
                        and str(_cell(values, r, c)).strip() and _typed(formulas, r, c):
                    cells[K.col_letter(c) + str(r)] = ""
            continue
        for c, v in enumerate(values[r - 1], 1):
            if str(v).strip() and _typed(formulas, r, c):
                cells[K.col_letter(c) + str(r)] = ""

    # adds (new_starts_hold.json): into the Raf box's free rows, top down -- a
    # row that just got emptied or was blank, never a held one, never past the
    # next box's title (El Paso). Nobody already in the box twice.
    adds = list(added_names(monday) if adds is None else adds)
    added, not_added = [], []
    if adds and ns_title:
        in_box = {_norm(base_name(n)) for n in ns_names}
        todo = [a for a in adds if _norm(base_name(a)) not in in_box]
        not_added += [a for a in adds if a not in todo]
        for r in range(ns_first, ns_last + 1):
            if not todo:
                break
            if _box_header(values[r - 1], nc):
                break
            name = str(_cell(values, r, nc)).strip()
            if name and _norm(base_name(name)) in held:
                continue
            if name and not _typed(formulas, r, nc):
                continue
            cells[K.col_letter(nc) + str(r)] = todo[0]
            added.append(todo.pop(0))
        not_added += todo
    elif adds:
        not_added += adds
    # T'd / F'd on the board this Sunday: they left, they aren't "missing"
    # (WE 12.27 listed Melvin + Ismael, both T on Sunday)
    off_keys = {_norm(base_name(n)) for n in off_board + terminated}
    missing = [n for n in ns_names if _norm(base_name(n)) not in on_board
               and _norm(base_name(n)) not in ns_term
               and _norm(base_name(n)) not in off_keys
               and _norm(base_name(n)) not in again
               and n not in up["promoted"]]

    # the week that closed, for the top of the history
    hist = next((r for r in range(tot + 1, len(values) + 1)
                 if WE_LABEL.match(str(_cell(values, r, nc)))), 0)
    # as wide as the history rows already are (TOTALS goes further, into Sunday)
    width = max((c for c in range(nc + 1, len(values[hist - 1]) + 1)
                 if str(_cell(values, hist, c)).strip()), default=nc) if hist else nc
    # labelled by the date, not C3: a hand-made tab can keep last week's C3
    # (11.1 still read 'WE 10/19 - 10/25' on 10/26)
    line = [week_label(monday - dt.timedelta(days=7))] + \
        [_cell(raw, tot, c) for c in range(nc + 1, width + 1)]

    return {"cells": cells, "delete": delete, "terminated": terminated,
            "off_board": off_board, "renames": renames, "missing": missing, "history_row": hist,
            "kept_new_starts": sorted(set(kept)),
            "promoted": up["promoted"], "added_new_starts": added, "not_added": not_added,
            "history_line": line, "first": first, "last": last, "name_col": nc}


def plan_closed_week_sync(old_values, old_raw, new_values, new_formulas, new_raw,
                          closed_monday: dt.date):
    """({a1: value}, (apps shown, apps now) or None) for THIS week's tab, so it
    agrees with the tab of the week that closed. Only typed cells; a rep found
    once on each tab by base name, anyone else left alone."""
    lay, old_lay = K.layout(new_values), K.layout(old_values)
    nc, old_nc = lay.name_col, old_lay.name_col
    last_c = _label_cols(new_values[lay.day_row - 1], LAST)
    run_c = _label_cols(old_values[old_lay.day_row - 1], RUNNING)
    first, last = K.block_rows(new_values)
    old_first, old_last = K.block_rows(old_values)
    cells: Dict[str, object] = {}

    def rows_by_name(values, nm, a, b):
        out: Dict[str, List[int]] = {}
        for r in range(a, b + 1):
            k = _norm(base_name(_cell(values, r, nm)))
            if k:
                out.setdefault(k, []).append(r)
        return out

    def put(r, c, v):
        if _typed(new_formulas, r, c) and _cell(new_raw, r, c) != v:
            cells[K.col_letter(c) + str(r)] = v

    old_rows = rows_by_name(old_values, old_nc, old_first, old_last)
    for k, rows in rows_by_name(new_values, nc, first, last).items():
        if len(rows) == 1 and len(old_rows.get(k, [])) == 1:
            for s, d in zip(run_c, last_c):
                put(rows[0], d, _cell(old_raw, old_rows[k][0], s))
    tot, old_tot = last + 1, old_last + 1
    for s, d in zip(run_c, last_c):
        put(tot, d, _cell(old_raw, old_tot, s))
    old_split = split_rows(old_values, old_tot)
    for label, r in split_rows(new_values, tot).items():
        if label in old_split:
            for s, d in zip(run_c, last_c):
                put(r, d, _cell(old_raw, old_split[label], s))


    # the closed week's history line, found by its own date label
    label = week_label(closed_monday)
    h = next((r for r in range(tot + 1, len(new_values) + 1)
              if str(_cell(new_values, r, nc)).strip() == label), 0)
    apps = None
    if h:
        # as wide as the line already is, the way the roll wrote it
        width = max((c for c in range(nc + 1, len(new_values[h - 1]) + 1)
                     if str(_cell(new_values, h, c)).strip()), default=nc)
        for c in range(nc + 1, width + 1):
            put(h, c, _cell(old_raw, old_tot, c - nc + old_nc))
        if run_c:
            shown, now = _cell(new_raw, h, nc + 1), _cell(old_raw, old_tot, run_c[0])
            if shown != now:
                apps = (shown, now)
    return cells, apps


def sync_closed_week(sh, today: dt.date, apply: bool) -> Tuple[int, List[str]]:
    """Exit code and lines worth a DM. No tab for either week = nothing to do."""
    tabs = [w.title for w in sh.worksheets()]
    sunday = C.week_ending(today)
    prev = sunday - dt.timedelta(days=7)
    new_t, old_t = find_tab(tabs, BOARD_PREFIX, sunday), find_tab(tabs, BOARD_PREFIX, prev)
    if not new_t or not old_t:
        print("  no '%s' or '%s' yet: nothing to re-read" % (
            tab_title(BOARD_PREFIX, sunday), tab_title(BOARD_PREFIX, prev)))
        return 0, []
    old, new = sh.worksheet(old_t), sh.worksheet(new_t)
    cells, apps = plan_closed_week_sync(
        old.get_all_values(), old.get_all_values(value_render_option="UNFORMATTED_VALUE"),
        new.get_all_values(), new.get_all_values(value_render_option="FORMULA"),
        new.get_all_values(value_render_option="UNFORMATTED_VALUE"),
        prev - dt.timedelta(days=6))
    print("  '%s' <- '%s': %d cells differ%s" % (
        new_t, old_t, len(cells), ", apps %s -> %s" % apps if apps else ""))
    for a1, v in sorted(cells.items()):
        print("    %s = %r" % (a1, v))
    # a Line Up that came in after the roll gets its names here
    lineup = find_tab(tabs, LINEUP_PREFIX, sunday)
    notes = (lineup_step(sh, lineup, old_t, new_t, apply)
             + terminated_step(sh, lineup, old_t, new_t, apply) + city_step(sh, lineup, apply))
    if not lineup:
        notes.append("no '%s' tab yet: Line Up names were not checked"
                     % tab_title(LINEUP_PREFIX, sunday))
    if not cells or not apply:
        return 0, notes
    new.batch_update([{"range": a1, "values": [[v]]} for a1, v in cells.items()],
                     value_input_option="RAW")
    if apps:
        notes.append("'%s' last week's apps updated from '%s': %s -> %s (late transfers)"
                     % (new_t, old_t, apps[0], apps[1]))
    return 0, notes


def _grid(sid: int, r1: int, r2: int, c1: int, c2: int) -> dict:
    return {"sheetId": sid, "startRowIndex": r1 - 1, "endRowIndex": r2,
            "startColumnIndex": c1 - 1, "endColumnIndex": c2}


def _sheet_meta(sh, title: str) -> dict:
    meta = sh.fetch_sheet_metadata({"fields": "sheets(properties(sheetId,title,index,"
                                              "gridProperties),rowGroups,basicFilter)"})
    return next(s for s in meta["sheets"] if s["properties"]["title"] == title)


def _whose(sh) -> dict:
    """new_starts_hold.json is OUR office's list: never into an owner's box."""
    return {} if sh.id == C.SPREADSHEET_ID else {"held": {}, "adds": [], "promote": True}


def roll_board(sh, src: str, name: str, monday: dt.date, at: int) -> dict:
    ws = sh.worksheet(src)
    values = ws.get_all_values()
    formulas = ws.get_all_values(value_render_option="FORMULA")
    raw = ws.get_all_values(value_render_option="UNFORMATTED_VALUE")
    if not K.is_board(values):
        raise RuntimeError("'%s' does not read as a sales board -- not copying it" % src)
    p = plan(values, formulas, raw, monday, **_whose(sh))
    old = _sheet_meta(sh, src)
    p["ncols"] = old["properties"]["gridProperties"]["columnCount"]
    sh.batch_update({"requests": [{"duplicateSheet": {
        "sourceSheetId": old["properties"]["sheetId"], "insertSheetIndex": at,
        "newSheetName": name}}]})
    new = sh.worksheet(name)
    try:
        return _fill_board(sh, new, name, p)
    except Exception:
        # half a tab must not pass for this week's: the next run sees no tab
        # and makes it whole (it is Lucy's own copy, nobody typed in it yet)
        sh.del_worksheet(new)
        raise


def _fill_board(sh, new, name: str, p: dict) -> dict:
    sid = new.id
    old_cols = p["ncols"]
    if p["cells"]:
        new.batch_update([{"range": a1, "values": [[v]]} for a1, v in p["cells"].items()],
                         value_input_option="RAW")

    # the closed week on top of the history (a row inserted INSIDE the table)
    h = p["history_row"]
    if h:
        sh.batch_update({"requests": [{"insertDimension": {
            "range": {"sheetId": sid, "dimension": "ROWS", "startIndex": h - 1, "endIndex": h},
            "inheritFromBefore": False}}]})
        nc = p["name_col"]
        new.update(range_name="%s%d:%s%d" % (K.col_letter(nc), h,
                                             K.col_letter(nc + len(p["history_line"]) - 1), h),
                   values=[p["history_line"]], value_input_option="RAW")

    # terminated rows out, then A-Z: the filter is lifted for that (a sort
    # skips nothing it can see) and put back as it was, minus the deleted rows
    flt = (_sheet_meta(sh, name).get("basicFilter") or {})
    reqs = []
    if flt:
        reqs.append({"setBasicFilter": {"filter": {"range": flt["range"]}}})
    for r in sorted(p["delete"], reverse=True):
        reqs.append({"deleteDimension": {"range": {"sheetId": sid, "dimension": "ROWS",
                                                   "startIndex": r - 1, "endIndex": r}}})
    gone = len(p["delete"])
    reqs.append({"sortRange": {
        "range": _grid(sid, p["first"], p["last"] - gone, p["name_col"], old_cols),
        "sortSpecs": [{"dimensionIndex": p["name_col"] - 1, "sortOrder": "ASCENDING"}]}})
    if flt:
        # the filter's own saved sort is left out: put back, it re-sorts the
        # rows by it (10.25 had one on # Days Worked) and undoes the A-Z
        f = {k: v for k, v in flt.items() if k != "sortSpecs"}
        f["range"] = dict(flt["range"], endRowIndex=flt["range"]["endRowIndex"] - gone)
        reqs.append({"setBasicFilter": {"filter": f}})
    sh.batch_update({"requests": reqs})
    _renumber(new, p["first"], p["last"] - gone, p["name_col"] - 1)

    # the history group: everything under the newest row, collapsed
    if h:
        top = h - gone                       # 1-based row of the new line
        meta = _sheet_meta(sh, name)
        grp = next((g for g in meta.get("rowGroups", [])
                    if top - 1 <= g["range"]["startIndex"] <= top + 1), None)
        if grp:
            end = grp["range"]["endIndex"]
            sh.batch_update({"requests": [
                {"deleteDimensionGroup": {"range": grp["range"]}},
                {"addDimensionGroup": {"range": {"sheetId": sid, "dimension": "ROWS",
                                                 "startIndex": top, "endIndex": end}}},
                {"updateDimensionGroup": {"dimensionGroup": {
                    "range": {"sheetId": sid, "dimension": "ROWS",
                              "startIndex": top, "endIndex": end},
                    "depth": grp.get("depth", 1), "collapsed": True},
                    "fields": "collapsed"}}]})
    p["new_last"] = p["last"] - gone
    return p


def _renumber(ws, first: int, last: int, col: int = 2) -> None:
    """The '#' column, just left of the names, counts down the rows (=B4+1); a
    deleted row leaves its neighbour with =#REF!+1. Put the chain back on those.
    Raf's board has '#' in B, the Fiber template (Cy's) in A -- 12/7 Cy's WE
    12.13 kept four =#REF!+1 because only B was looked at. The first row is a
    typed 1: when IT is the one deleted, the new first row's =#REF!+1 goes
    back to 1 (WE 12.27: Zyon's row 4 went, the whole column read #REF!)."""
    L = K.col_letter(col)
    got = ws.get(range_name="%s%d:%s%d" % (L, first, L, last), value_render_option="FORMULA")
    fix = [{"range": "%s%d" % (L, r), "values": [[1 if r == first else "=%s%d+1" % (L, r - 1)]]}
           for r, row in zip(range(first, last + 1), got + [[]] * (last - first + 1))
           if "#REF!" in str(row[0] if row else "")]
    if fix:
        ws.batch_update(fix, value_input_option="USER_ENTERED")


def lineup_layout(values) -> Tuple[int, int, List[int]]:
    """(header row, row of the dropdown's name list, car-ride columns), by label."""
    header = next((r for r in range(1, len(values) + 1)
                   if any(_norm(x).startswith("CAR RIDE LEADER") for x in values[r - 1])), 0)
    pool = next((r for r in range(header + 1, len(values) + 1)
                 if any(_norm(x).startswith("REP NAMES FROM") for x in values[r - 1])), 0) if header else 0
    if not pool:
        return 0, 0, []
    return header, pool, [c for c, x in enumerate(values[header - 1], 1)
                          if _norm(x).startswith("CAR RIDE")]


def plan_lineup_names(values, dropdowns, board_names) -> Dict[str, str]:
    """{a1: the dropdown's own spelling} for car-ride cells whose person is on
    the board under another name. `dropdowns` = (row, col) cells with a dropdown."""
    header, pool, cols = lineup_layout(values)
    options: Dict[str, List[str]] = {}
    for name in board_names:
        k = _norm(base_name(name))
        if k and name not in options.setdefault(k, []):
            options[k].append(name)
    cells: Dict[str, str] = {}
    for r in range(header + 1, pool):
        for c in cols:
            x = str(_cell(values, r, c))
            found = options.get(_norm(base_name(x))) if x.strip() else None
            if found and len(found) == 1 and (r, c) in dropdowns and x != found[0]:
                cells[K.col_letter(c) + str(r)] = found[0]
    return cells


def lineup_doubts(values, dropdowns, board_names) -> List[str]:
    """Car-ride cells whose person IS on the board but Lucy will not touch: two
    people on one name, or no dropdown to pick from. Eve gets these by DM."""
    header, pool, cols = lineup_layout(values)
    options: Dict[str, List[str]] = {}
    for name in board_names:
        k = _norm(base_name(name))
        if k and name not in options.setdefault(k, []):
            options[k].append(name)
    out: List[str] = []
    for r in range(header + 1, pool):
        for c in cols:
            x = str(_cell(values, r, c))
            found = options.get(_norm(base_name(x))) if x.strip() else None
            if not found:
                continue
            a1 = K.col_letter(c) + str(r)
            if len(found) > 1:
                out.append("%s '%s' is two people on the board" % (a1, x.strip()))
            elif (r, c) not in dropdowns and x != found[0]:
                out.append("%s '%s' has no dropdown (board: '%s')" % (a1, x.strip(), found[0].strip()))
    return out


# the lists under the car rides whose names follow the board, by label. NOT
# Terminated (Raf's call) nor the dropdown's formula list, nor the side
# tables to the right (their row has names, not labels).
POOL_LISTS = ("FFP", "NEW STARTS", "ROADTRIPS", "ROADTRIP", "OFF", "O-NA")


def plan_pool_names(values, formulas, board_names) -> Dict[str, str]:
    """{a1: the board's spelling} for the lists under the car rides (FFP, New
    Starts, Roadtrips, OFF, O-NA -- found by their label on the 'Rep names
    from' row). Eve 2026-12-07: after the roll they still read last week's
    names ('Maddock Truelsen' for 'Maddock Truelsen (Wk 2)'). Only the text
    changes: nobody moves column, nobody is added or taken out. 'Terminated'
    and the formula list are never touched; a formula cell neither."""
    header, pool, _cols = lineup_layout(values)
    if not pool:
        return {}
    options: Dict[str, List[str]] = {}
    for name in board_names:
        k = _norm(base_name(name))
        if k and name not in options.setdefault(k, []):
            options[k].append(name)
    cols = [c for c, x in enumerate(values[pool - 1], 1)
            if _norm(x) in POOL_LISTS]
    cells: Dict[str, str] = {}
    for r in range(pool + 1, len(values) + 1):
        for c in cols:
            x = str(_cell(values, r, c))
            if not x.strip() or str(_cell(formulas, r, c)).startswith("="):
                continue
            found = options.get(_norm(base_name(x)))
            if found and len(found) == 1 and x != found[0]:
                cells[K.col_letter(c) + str(r)] = found[0]
    return cells


def plan_pool_repoint(formulas, pool: int, old_board: Optional[str], new_board: str,
                      last: Optional[int] = None) -> Dict[str, str]:
    """The dropdown's list still reading last week's board reads this week's,
    and it ends on this week's last rep row: a range sized for last week's
    board pulls TOTALS and the stats labels in when the board shrinks
    (WE 12.27: $C4:$C131 on a board whose reps end at row 115)."""
    out: Dict[str, str] = {}
    names = [b for b in (old_board, new_board) if b]
    for c, f in enumerate(formulas[pool] if pool < len(formulas) else [], 1):
        f = str(f)
        if not f.startswith("=") or not any("'%s'" % b in f for b in names):
            continue
        g = f.replace("'%s'" % old_board, "'%s'" % new_board) if old_board else f
        if last:
            g = re.sub(r"('%s'!\$?[A-Z]+\$?\d+:\$?[A-Z]+\$?)\d+" % re.escape(new_board),
                       lambda m: m.group(1) + str(last), g)
        if g != f:
            out[K.col_letter(c) + str(pool + 1)] = g
    return out


def terminated_names(values) -> List[str]:
    """Who the roll takes off as terminated, read off the closed week's tab:
    'T' in Sunday Apps, or 'Terminated' in the New Starts box (same as plan)."""
    nc = K.layout(values).name_col
    first, last = K.block_rows(values)
    start, ns_first, ns_last = new_starts_box(values, last + 1, nc)
    box = {_norm(base_name(str(_cell(values, r, nc))))
           for r in (range(ns_first, ns_last + 1) if start else ())
           if not _box_header(values[r - 1], nc)
           and any(_norm(x) == TERMINATED for x in values[r - 1])}
    days = day_columns(values)
    sun = days[-1][0] if days else 0
    out = []
    for r in range(first, last + 1):
        name = str(_cell(values, r, nc)).strip()
        if name and (_norm(_cell(values, r, sun)) == "T" or _norm(base_name(name)) in box):
            out.append(name)
    return out


def plan_terminated(values, formulas, gone, board_names) -> Tuple[Dict[str, str], List[str]]:
    """({a1: value}, names moved): the `gone` out of the car rides and OFF, into
    the first empty cells of Terminated. Nobody still on the board is moved, a
    name already in Terminated is not written twice, formulas stay. No
    Terminated column = nothing is cleared either."""
    _header, pool, rides = lineup_layout(values)
    heads = {_norm(x): c for c, x in reversed(list(enumerate(values[pool - 1], 1)))} if pool else {}
    term = heads.get(TERMINATED)
    if not term:
        return {}, []
    here = {_norm(base_name(n)) for n in board_names}
    keys = {_norm(base_name(n)) for n in gone} - here - {""}
    spots = [(r, c) for r in range(_header + 1, pool) for c in rides]
    if heads.get("OFF"):
        spots += [(r, heads["OFF"]) for r in range(pool + 1, len(values) + 1)]
    listed = {_norm(base_name(str(_cell(values, r, term)))) for r in range(pool + 1, len(values) + 1)}
    free = (r for r in range(pool + 1, len(values) + 1)
            if not str(_cell(values, r, term)).strip() and not str(_cell(formulas, r, term)).strip())
    cells: Dict[str, str] = {}
    moved: List[str] = []
    for r, c in spots:
        x = str(_cell(values, r, c)).strip()
        k = _norm(base_name(x))
        if k not in keys or str(_cell(formulas, r, c)).startswith("="):
            continue
        if k not in listed:
            to = next(free, 0)
            if not to:
                continue                     # no room: better left than lost
            cells[K.col_letter(term) + str(to)] = x
            listed.add(k)
        cells[K.col_letter(c) + str(r)] = ""
        if x not in moved:
            moved.append(x)
    return cells, moved


def terminated_step(sh, lineup: Optional[str], old_board: Optional[str], board: Optional[str],
                    apply: bool) -> List[str]:
    """Sunday's terminated to the Line Up's Terminated list. Lines for the DM.
    Like lineup_step, it never fails a finished roll."""
    if not lineup or not old_board or not board:
        return []
    try:
        gone = terminated_names(sh.worksheet(old_board).get_all_values())
        bv = sh.worksheet(board).get_all_values()
        first, last = K.block_rows(bv)
        nc = K.layout(bv).name_col
        names = [str(_cell(bv, r, nc)) for r in range(first, last + 1)]
        ws = sh.worksheet(lineup)
        values = ws.get_all_values()
        cells, moved = plan_terminated(values, ws.get_all_values(value_render_option="FORMULA"),
                                       gone, names)
        print("  '%s': %d to Terminated: %s" % (lineup, len(moved), ", ".join(moved) or "-"))
        for a1, v in cells.items():
            print("    %s: %r -> %r" % (a1, _cell(values, *_a1_rc(a1)), v))
        if not cells or not apply:
            return []
        ws.batch_update([{"range": a, "values": [[v]]} for a, v in cells.items()],
                        value_input_option="RAW")
        return ["'%s': moved to Terminated (T on Sunday): %s" % (lineup, ", ".join(moved))]
    except Exception as e:  # noqa: BLE001 -- the tabs are made; this is one step
        print("  ! Line Up terminated not moved: %s: %s" % (type(e).__name__, e))
        return ["'%s': Sunday's terminated were not moved: %s" % (lineup, str(e)[:150])]


def _dropdown_cells(sh, title: str, first: int, last: int) -> set:
    meta = sh.fetch_sheet_metadata({
        "includeGridData": True, "ranges": ["'%s'!A%d:AZ%d" % (title, first, last)],
        "fields": "sheets(data(rowData(values(dataValidation(condition(type))))))"})
    out = set()
    data = meta["sheets"][0]["data"][0].get("rowData", [])
    for i, row in enumerate(data):
        for j, v in enumerate(row.get("values", [])):
            if v.get("dataValidation", {}).get("condition", {}).get("type") == "ONE_OF_RANGE":
                out.add((first + i, j + 1))
    return out


def lineup_step(sh, lineup: Optional[str], old_board: Optional[str], board: Optional[str],
                apply: bool) -> List[str]:
    """Line Up names as the board has them now. Lines for the DM. It never fails
    a finished roll: the board is made, this is one step after it."""
    if not lineup or not board:
        return []
    try:
        ws = sh.worksheet(lineup)
        values = ws.get_all_values()
        header, pool, cols = lineup_layout(values)
        if not cols:
            return ["'%s': no car-ride table found, names not checked" % lineup]
        formulas = ws.get_all_values(value_render_option="FORMULA")
        bv = sh.worksheet(board).get_all_values()
        first, last = K.block_rows(bv)
        repoint = plan_pool_repoint(formulas, pool, old_board, board, last)
        for a1, f in sorted(repoint.items()):
            print("    %s: list -> %s" % (a1, f))
        if repoint and apply:
            ws.batch_update([{"range": a, "values": [[f]]} for a, f in repoint.items()],
                            value_input_option="USER_ENTERED")
        nc = K.layout(bv).name_col
        names = [str(_cell(bv, r, nc)) for r in range(first, last + 1)]
        dropdowns = _dropdown_cells(sh, lineup, header + 1, pool - 1)
        cells = plan_lineup_names(values, dropdowns, names)
        cells.update(plan_pool_names(values, formulas, names))
        notes = ["'%s' needs a person: %s" % (lineup, d) for d in lineup_doubts(values, dropdowns, names)]
        print("  '%s': %d names follow '%s', %d list formulas re-pointed" % (
            lineup, len(cells), board, len(repoint)))
        for a1, v in sorted(cells.items()):
            print("    %s: %r -> %r" % (a1, _cell(values, *_a1_rc(a1)), v))
        if cells and apply:
            ws.batch_update([{"range": a, "values": [[v]]} for a, v in cells.items()],
                            value_input_option="RAW")
            # read it back: a write that did not take is a failure too
            after = ws.get_all_values()
            left = {**plan_lineup_names(after, dropdowns, names),
                    **plan_pool_names(after, formulas, names)}
            if left:
                notes.append("'%s': %d names still differ from the board after the update: %s"
                             % (lineup, len(left), ", ".join(sorted(left)[:10])))
        for n in notes:
            print("  ! " + n)
        return notes
    except Exception as e:  # noqa: BLE001 -- the tabs are made; this is one step
        print("  ! Line Up names not updated: %s: %s" % (type(e).__name__, e))
        return ["'%s' names were not updated: %s" % (lineup, str(e)[:150])]


def _a1_rc(a1: str) -> Tuple[int, int]:
    m = re.fullmatch(r"([A-Z]+)(\d+)", a1)
    col = 0
    for ch in m.group(1):
        col = col * 26 + ord(ch) - 64
    return int(m.group(2)), col


def stations_step(sh, old_lineup: Optional[str], new_lineup: Optional[str]) -> List[str]:
    """Re-point Stations, and say so if it could not be done. Lines for the DM.

    Only once this week's Line Up exists: a person makes that tab, not Lucy.
    Stations is protected. On 2026-11-02 the runners' login (raffi127) was not
    an editor, the write bounced after the tabs were made and the roll read as
    failed. It is an editor now; if that ever changes, a refused write costs one
    line to Eve instead of a finished roll's status."""
    if not old_lineup or not new_lineup or old_lineup == new_lineup:
        return []
    try:
        n = point_stations(sh, old_lineup, new_lineup)
    except Exception as e:  # noqa: BLE001 -- the tabs are made; this is one step
        if "protected" not in str(e).lower():
            raise
        print("  ! Stations is protected for this login -- still on '%s'" % old_lineup)
        return ["Stations is still on '%s': this login can't edit it (protected). "
                "Re-point it to '%s' by hand." % (old_lineup, new_lineup)]
    print("  Stations: %d formulas -> '%s'" % (n, new_lineup))
    return []


# an owner's board (Cy, Joe Logan) keeps ONE undated tab of each, read off the
# week's board: ={'Sales Board WE 12.13'!B4:B129}
SIDE_TABS = {"line up", "exit lanes"}
BOARD_REF = re.compile(r"'(Sales Board WE [^'!]+)'!(\$?[A-Z]{1,3}\$?\d+)(?::(\$?[A-Z]{1,3}\$?)\d+)?", re.I)


def side_formula(formula: str, board: str, last: int) -> str:
    """The formula reading `board` instead of any other week, its rep ranges
    ending on that tab's last rep row (below it come TOTALS and the stats)."""
    def one(m):
        if m.group(1) == board:
            return m.group(0)
        return "'%s'!%s%s" % (board, m.group(2), ":%s%d" % (m.group(3), last) if m.group(3) else "")
    return BOARD_REF.sub(one, formula)


def side_tabs_step(sh, titles, board: str, apply: bool) -> None:
    """Eve 2026-12-14: Cy's Line Up stayed on last week's names and his Exit
    Lanes two weeks behind -- nobody moved them. Owners' boards only: ours has
    dated Line Ups made by hand and its own Lanes job."""
    last = None
    for t in titles:
        if " ".join(t.split()).lower() not in SIDE_TABS:
            continue
        if last is None:
            last = K.block_rows(sh.worksheet(board).get_all_values())[1]
        ws = sh.worksheet(t)
        out = []
        for r, row in enumerate(ws.get_all_values(value_render_option="FORMULA"), 1):
            for c, f in enumerate(row, 1):
                f = str(f)
                g = side_formula(f, board, last) if f.startswith("=") else f
                if g != f:
                    out.append({"range": K.col_letter(c) + str(r), "values": [[g]]})
                    print("    %s!%s was %s" % (t, out[-1]["range"], f))
        if out and apply:
            ws.batch_update(out, value_input_option="USER_ENTERED")
        print("  '%s' %s '%s': %d formulas" % (t, "now reads" if apply else "would read", board, len(out)))


def point_stations(sh, old_lineup: str, new_lineup: str) -> int:
    try:
        ws = sh.worksheet(STATIONS)
    except Exception:  # noqa: BLE001 -- no Stations tab, nothing to point
        return 0
    out = []
    for r, row in enumerate(ws.get_all_values(value_render_option="FORMULA"), 1):
        for c, f in enumerate(row, 1):
            f = str(f)
            if f.startswith("=") and old_lineup in f:
                out.append({"range": K.col_letter(c) + str(r), "values": [[
                    f.replace("'%s'" % old_lineup, "'%s'" % new_lineup)]]})
    if out:
        ws.batch_update(out, value_input_option="USER_ENTERED")
    return len(out)


def roll(sh, today: dt.date, apply: bool) -> Tuple[int, List[str]]:
    """(exit code, lines worth a DM). 0 done or already there, 2 refused."""
    meta = sh.fetch_sheet_metadata({"fields": "sheets(properties(sheetId,title,index))"})
    tabs = {s["properties"]["title"]: s["properties"]["index"] for s in meta["sheets"]}
    sunday = C.week_ending(today)
    prev = sunday - dt.timedelta(days=7)
    monday = sunday - dt.timedelta(days=6)
    board, lineup = find_tab(tabs, BOARD_PREFIX, sunday), find_tab(tabs, LINEUP_PREFIX, sunday)
    old_board, old_lineup = find_tab(tabs, BOARD_PREFIX, prev), find_tab(tabs, LINEUP_PREFIX, prev)
    if board:
        print("  '%s' is already there" % board)
        if sh.id != C.SPREADSHEET_ID:
            side_tabs_step(sh, tabs, board, apply)
        # a rerun after the Line Up was refreshed by hand: its names too
        return 0, (stations_step(sh, old_lineup, lineup)
                   + lineup_step(sh, lineup, old_board, board, True)
                   + terminated_step(sh, lineup, old_board, board, True)) if apply else []
    if not old_board:
        print("  no '%s' to copy from: a week is missing, not guessing" % tab_title(BOARD_PREFIX, prev))
        return 2, ["no '%s' tab to copy" % tab_title(BOARD_PREFIX, prev)]
    notes: List[str] = []
    new_board = tab_title(BOARD_PREFIX, sunday)
    ws = sh.worksheet(old_board)
    values = ws.get_all_values()
    if not apply:
        p = plan(values, ws.get_all_values(value_render_option="FORMULA"),
                 ws.get_all_values(value_render_option="UNFORMATTED_VALUE"), monday, **_whose(sh))
        print("  '%s' -> '%s': %d cells, history <- %s %s"
              % (old_board, new_board, len(p["cells"]), p["history_line"][0],
                 p["history_line"][1:4]))
        print("    terminated out (%d): %s" % (len(p["terminated"]), ", ".join(p["terminated"]) or "-"))
        print("    off the board with F / FFP, not terminated (%d): %s"
              % (len(p["off_board"]), ", ".join(p["off_board"]) or "-"))
        print("    renamed (%d): %s" % (len(p["renames"]), "; ".join(
            "%s -> %s" % kv for kv in p["renames"].items()) or "-"))
        print("    New Starts moved up as 2nd weeks: %s" % (", ".join(p["promoted"]) or "-"))
        print("    New Starts not on the board: %s" % (", ".join(p["missing"]) or "-"))
        print("    kept as New Starts one more week: %s" % (", ".join(p["kept_new_starts"]) or "-"))
        print("    added to the New Starts box: %s" % (", ".join(p["added_new_starts"]) or "-"))
        if p["not_added"]:
            print("    ! NOT added (already there / no free row): " + ", ".join(p["not_added"]))
        print("  PREVIEW -- nothing written (--apply writes)")
        return 0, []
    p = roll_board(sh, old_board, new_board, monday, tabs[old_board])
    print("  made '%s': %d terminated out, %d renamed, history <- %s"
          % (new_board, len(p["terminated"]), len(p["renames"]), p["history_line"][0]))
    if p["terminated"]:
        print("    terminated: " + ", ".join(p["terminated"]))
    if p.get("promoted"):
        print("    New Starts moved up as 2nd weeks: " + ", ".join(p["promoted"]))
    if p.get("off_board"):
        notes.append("Off the board with F / FFP, not terminated: " + ", ".join(p["off_board"]))
        print("    " + notes[-1])
    if p.get("kept_new_starts"):
        notes.append("Kept as New Starts one more week (new_starts_hold.json): "
                     + ", ".join(p["kept_new_starts"]))
    if p.get("added_new_starts"):
        notes.append("Added to the New Starts box (new_starts_hold.json): "
                     + ", ".join(p["added_new_starts"]))
    if p.get("not_added"):
        notes.append("NOT added to the New Starts box (already there / no free row): "
                     + ", ".join(p["not_added"]))
    if p["missing"]:
        notes.append("New Starts not on the board (not added): " + ", ".join(p["missing"]))
        print("    ! " + notes[-1])
    if sh.id != C.SPREADSHEET_ID:
        side_tabs_step(sh, tabs, new_board, apply)
    notes += stations_step(sh, old_lineup, lineup) if lineup else []
    notes += lineup_step(sh, lineup, old_board, new_board, apply)
    notes += terminated_step(sh, lineup, old_board, new_board, apply)
    notes += city_step(sh, lineup, apply)
    notes += box_step(sh, new_board, apply)
    return 0, notes


def box_step(sh, board: str, apply: bool) -> List[str]:
    """Eve 2026-12-09: the copied tab brings last week's strikethrough on the
    New Starts box rows of people terminated there -- whoever is in that row
    now shows crossed out. Off right away, not at tomorrow's 4am fixer
    (sales_board_fixer/box_fixes.py). Never stops the roll."""
    from automations.shared import live_effects
    if live_effects.driven_by_a_test():
        return []
    try:
        from automations.sales_board_fixer import box_fixes
        return box_fixes.do_tab(sh, board, apply)
    except Exception as e:  # noqa: BLE001
        return ["New Starts box strikethrough not checked: %s" % type(e).__name__]


def city_step(sh, lineup: Optional[str], apply: bool) -> List[str]:
    """Same refresh as the names: Line Up City back to the zip formula and
    locked (Maud 2026-11-09). The fixer re-checks it every morning too."""
    if not lineup:
        return []
    from automations.sales_board_fixer import lineup_city
    return lineup_city.do_tab(sh, lineup, apply)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="make the tabs (default: preview)")
    ap.add_argument("--sheet", help="test copy: use this sheet id instead of the real board")
    ap.add_argument("--today", help="YYYY-MM-DD, for a test (default: today, Central)")
    ap.add_argument("--sync-closed-week", action="store_true",
                    help="re-read last week's tab into this week's history + Last Week")
    a = ap.parse_args(argv)
    if a.today:
        today = dt.date.fromisoformat(a.today)
    else:
        from zoneinfo import ZoneInfo
        today = dt.datetime.now(ZoneInfo("America/Chicago")).date()
    sheet = a.sheet or C.SPREADSHEET_ID
    print("Alphalete Sales Board week roll (%s), today %s:" % (
        "TEST COPY " + sheet if a.sheet else sheet, today))
    import time
    from automations.recruiting_report.fill import open_by_key
    for attempt in (1, 2, 3):
        try:
            book = open_by_key(sheet)
            rc, notes = (sync_closed_week(book, today, a.apply) if a.sync_closed_week
                         else roll(book, today, a.apply))
            break
        except Exception as e:  # noqa: BLE001 -- a failed roll has to reach Eve
            print("  FAILED: %s: %s" % (type(e).__name__, e))
            rc, notes = 1, ["it stopped: %s: %s" % (type(e).__name__, str(e)[:200])]
            # the read quota is shared by every report on the account: wait it
            # out and go again -- a second run picks up where this one stopped
            if "429" not in str(e) or attempt == 3:
                break
            time.sleep(70)
    if notes and a.apply and not a.sheet:
        tell_eve(notes)
    return rc


def tell_eve(notes) -> None:
    """The roll has no Hub card: what needs a person goes to Eve by DM."""
    try:
        from automations.shared import slack_metrics_post as smp
        from automations.sales_board_fixer.run import EVE_USER_ID
        client = smp._client()
        if "lucy" not in client.auth_test().get("user", "").lower():
            print("! this machine does not post as Lucy -- no DM")
            return
        text = "Sales Board week roll:\n" + "\n".join("- " + n for n in notes)
        ch = client.conversations_open(users=EVE_USER_ID)["channel"]["id"]
        client.chat_postMessage(channel=ch, text=text)
        print("  DM to Eve")
    except Exception as e:  # noqa: BLE001 -- the DM never hides the real exit code
        print("! DM to Eve failed: %s" % e)


if __name__ == "__main__":
    sys.exit(main())
