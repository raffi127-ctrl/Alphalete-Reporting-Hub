"""Roll Call -> the Line Up's OFF / Terminated lists.

EVERY MINUTE, ON ITS OWN (Raf + Eve 2026-12-07): this used to ride inside the
5-minute SaraPlus sweep, which takes most of its 5 minutes, so it could never
go faster. Now deploy/alphalete_lineup_pool_1min.sh runs `--tick` every 60s
(com.alphalete.alphalete-lineup-pool, Lucy 1, same hours as the sweep) and
the sweep no longer calls it. ONE writer only: the state file below is what
keeps Lucy from writing a name twice, so never run it from both places.

Raf 2026-11-30 (Loom): "when we mark off ... it automatically gets filled into
the lineup or terminated". O-NA and STF are empty columns on the Line Up and
fill by FORMULA there (today's Roll Call). OFF and Terminated are different:
Raf types his own names in them (OFF on Sunday for the week, the El Paso / road
trip pool further down; Terminated all week), and a formula cannot share a
column with typed names. Eve 2026-11-30, option A: Lucy writes the names in.

THE RULES, because this writes into a column a person also writes:
  * a name already in the column (typed by anyone) is left alone and not
    written twice;
  * new names go in the first EMPTY cells of the column, top down;
  * Lucy only ever clears a cell SHE wrote (state file) and only while it
    still holds exactly that name. OFF follows today's Roll Call: Monday's Off
    is gone on Tuesday if Tuesday's Roll Call isn't Off. Terminated stays: a
    T doesn't undo itself, so the only removal is a same-day correction (T
    marked then changed);
  * nothing is ever written above the pool's header or outside the two
    columns, and a column the code can't find by its header is skipped.

Columns and rows are found by their labels: 'Rep names from Sales Board' in the
pool's header row, 'OFF' / 'Terminated' next to it; the board's Roll Call by
the day banner + 'Roll Call' sub-header (checks.day_blocks).
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.sales_board_fixer import checks as K

# outside the repo, like the sweep's own state: a runner writes it every tick
STATE_FILE = Path.home() / ".config" / "recruiting-report" / "alphalete_lineup_pool_state.json"
# Eve 2026-11-30: re-check always, it's free -- the sweep already holds the
# board. The Line Up itself is only read when today's Off/T changed, plus once
# an hour in case a person moved a name by hand.
FULL_EVERY = dt.timedelta(hours=1)
POOL_LABEL = "rep names from"
# Roll Call word -> Line Up column header; keep = stays after the day is over
# STF too (11/30): people type STF names by hand on the Line Up, so its column
# can't hold a formula either -- same option A as OFF.
TARGETS = {"OFF": ("OFF", False), "T": ("Terminated", True), "STF": ("STF", False)}
# Eve 2026-11-30: Off / O-NA put an 'x' in the day's Int cell (the product
# column) too, and the Apps cell shows a white X from it. Int is TYPED (the
# sweep writes sales there), so Lucy writes the X, only into an EMPTY Int cell.
INT_X_WORDS = ("OFF", "O-NA")
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _norm(name: str) -> str:
    return " ".join(str(name or "").split()).lower()


def pool_layout(values) -> Tuple[Optional[int], Dict[str, int]]:
    """(header row, {column header: col}) of the pool under the car rides."""
    for r, row in enumerate(values, 1):
        if any(_norm(x).startswith(POOL_LABEL) for x in row):
            return r, {" ".join(str(x).split()): c for c, x in enumerate(row, 1) if str(x).strip()}
    return None, {}


def todays_marks(board_values, day: dt.date) -> Dict[str, List[str]]:
    """{'OFF': [names], 'T': [names]} from the day's Roll Call, board order."""
    cols = K.day_blocks(board_values).get(WEEKDAYS[day.weekday()], {})
    rc = cols.get("roll call")
    out: Dict[str, List[str]] = {k: [] for k in list(TARGETS) + ["O-NA"]}
    if not rc:
        return out
    first, last = K.block_rows(board_values)
    for r in range(first, last + 1):
        name = K.name_at(board_values, r)
        word = K._g(board_values, r, rc).strip().upper()
        if name and word in out:
            out[word].append(name)
    return out


def plan(lineup_values, marks: Dict[str, List[str]], state: dict, day: dt.date
         ) -> Tuple[List[Tuple[str, str]], dict, List[str]]:
    """([(a1, value)], new state, log lines). value '' = clear a cell Lucy wrote."""
    hdr, heads = pool_layout(lineup_values)
    if not hdr:
        return [], state, ["Line Up: no 'Rep names from Sales Board' row -- nothing done"]
    today = day.isoformat()
    writes: List[Tuple[str, str]] = []
    new_state = {"written": []}
    log: List[str] = []
    height = len(lineup_values)
    for word, (head, keep) in TARGETS.items():
        c = heads.get(head)
        if not c:
            log.append("Line Up: no '%s' column -- skipped" % head)
            continue
        cells = {r: str(K._g(lineup_values, r, c)) for r in range(hdr + 1, height + 1)}
        want = {_norm(n): n for n in marks.get(word, [])}
        mine = [w for w in state.get("written", []) if w.get("col") == head]
        for w in mine:
            a1, r = K.a1(w["row"], c), w["row"]
            holds = _norm(cells.get(r, "")) == _norm(w["name"])
            if not holds:
                continue                     # a person changed it: theirs now
            stays = _norm(w["name"]) in want or (keep and w.get("day") != today)
            if stays:
                new_state["written"].append(w)
            else:
                writes.append((a1, ""))
                cells[r] = ""
                log.append("%s: %s off the %s list (Roll Call no longer %s)"
                           % (a1, w["name"], head, word))
        present = {_norm(v) for v in cells.values() if v.strip()}
        free = [r for r in sorted(cells) if not cells[r].strip()]
        r_next = height + 1
        for key, name in want.items():
            if key in present:
                continue
            if free:
                r = free.pop(0)
            else:
                r, r_next = r_next, r_next + 1
            writes.append((K.a1(r, c), name))
            new_state["written"].append({"col": head, "row": r, "name": name, "day": today})
            log.append("%s: %s -> %s (Roll Call %s)" % (K.a1(r, c), name, head, word))
    return writes, new_state, log


def plan_int_x(board_values, day: dt.date, state: dict
               ) -> Tuple[List[Tuple[str, str]], List[str], List[str]]:
    """([(board a1, 'X' or '')], names Lucy has an X on now, log lines).
    Rows are found by NAME every time: the board re-sorts through the day.
    Lucy clears only an X she wrote today, and only while it's still an X."""
    cols = K.day_blocks(board_values).get(WEEKDAYS[day.weekday()], {})
    ic, rc = cols.get("int"), cols.get("roll call")
    if not ic or not rc:
        return [], [], ["board: no Int / Roll Call for %s -- no X written" % day.strftime("%A")]
    today = day.isoformat()
    mine = {_norm(n) for n in state.get("int_x", []) if state.get("int_x_day") == today}
    writes, kept, log = [], [], []
    first, last = K.block_rows(board_values)
    for r in range(first, last + 1):
        name = K.name_at(board_values, r)
        if not name:
            continue
        word = K._g(board_values, r, rc).strip().upper()
        cell = K._g(board_values, r, ic).strip()
        a1 = K.a1(r, ic)
        if word in INT_X_WORDS:
            if not cell:
                writes.append((a1, "X"))
                kept.append(name)
                log.append("%s: X in Int for %s (Roll Call %s)" % (a1, name, word))
            elif cell.upper() == "X" and _norm(name) in mine:
                kept.append(name)
        elif _norm(name) in mine and cell.upper() == "X":
            writes.append((a1, ""))
            log.append("%s: X off Int for %s (Roll Call now %r)" % (a1, name, word or "blank"))
    return writes, kept, log


def load_state(path: Path = STATE_FILE, tab: str = "") -> dict:
    try:
        s = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"written": []}
    # a new week's Line Up starts clean: Lucy wrote nothing in it yet
    return s if s.get("tab") == tab else {"written": []}


def fingerprint(marks: Dict[str, List[str]], day: dt.date) -> str:
    return json.dumps([day.isoformat(), {k: sorted(_norm(n) for n in v)
                                         for k, v in sorted(marks.items())}])


def needs_look(state: dict, marks, day: dt.date, now: dt.datetime) -> bool:
    """False = same Off/T as last time and looked within the hour: skip."""
    if state.get("marks") != fingerprint(marks, day):
        return True
    try:
        last = dt.datetime.fromisoformat(state.get("checked_at", ""))
    except ValueError:
        return True
    return now - last >= FULL_EVERY


def can_skip(board_values, day: dt.date, now: Optional[dt.datetime] = None,
             state_path: Path = STATE_FILE) -> bool:
    """True = nothing to do this tick, decided from the board in hand alone (no
    Sheets call). The fingerprint carries the date, so a new day or week never
    skips."""
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return not needs_look(state, todays_marks(board_values, day), day,
                          now or dt.datetime.now())


def sync(sh, board_title: str, lineup_title: str, day: dt.date, apply: bool,
         board_values=None, state_path: Path = STATE_FILE, log=print,
         now: Optional[dt.datetime] = None, force: bool = False) -> int:
    """Writes made (or that would be made). Never raises for a missing tab."""
    now = now or dt.datetime.now()
    if board_values is None:
        board_values = sh.worksheet(board_title).get_all_values()
    marks = todays_marks(board_values, day)
    state = load_state(state_path, lineup_title)
    if not force and not needs_look(state, marks, day, now):
        return 0
    ws = sh.worksheet(lineup_title)
    values = ws.get_all_values()
    writes, new_state, lines = plan(values, marks, state, day)
    for line in lines:
        log("  line up pool: " + line)
    if writes and apply:
        ws.batch_update([{"range": a, "values": [[v]]} for a, v in writes],
                        value_input_option="RAW")
    xw, kept, xlog = plan_int_x(board_values, day, state)
    if xw and apply:
        # the grid in hand predates this sweep's sales: re-read those cells so
        # an X never lands on a number that just came in
        bws = sh.worksheet(board_title)
        now_vals = bws.batch_get([a for a, _ in xw])
        safe = []
        for (a, v), got in zip(xw, now_vals):
            cur = str(got[0][0]).strip() if got and got[0] else ""
            if (v == "X" and not cur) or (v == "" and cur.upper() == "X"):
                safe.append((a, v))
        if safe:
            bws.batch_update([{"range": a, "values": [[v]]} for a, v in safe],
                             value_input_option="RAW")
        xw = safe
    for line in xlog:
        log("  roll call x: " + line)
    new_state["int_x"], new_state["int_x_day"] = kept, day.isoformat()
    writes = writes + xw
    if apply:
        new_state.update(tab=lineup_title, marks=fingerprint(marks, day),
                         checked_at=now.isoformat(timespec="seconds"))
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(new_state, indent=1), encoding="utf-8")
    return len(writes)


def main(argv=None) -> int:
    import argparse
    from automations.recruiting_report.fill import open_by_key
    from automations.alphalete_sales_board import config as C, week_roll as W
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--sheet", default=C.SPREADSHEET_ID, help="workbook id (sandbox while building)")
    p.add_argument("--date", help="YYYY-MM-DD, default today")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--tick", action="store_true",
                   help="the 1-minute timer's run: selling hours only, and the "
                        "Line Up is read only when today's Roll Call changed")
    a = p.parse_args(argv)
    if a.tick and not C.in_selling_window():
        return 0
    day = dt.date.fromisoformat(a.date) if a.date else dt.date.today()
    sh = open_by_key(a.sheet)
    titles = [w.title for w in sh.worksheets()]
    sunday = C.week_ending(day)
    if a.tick and a.sheet == C.SPREADSHEET_ID and not a.dry_run:
        # Monday's new starts off the OBCL (Raf 2026-12-28), every 10 minutes
        # Monday afternoon + Tuesday; costs nothing the rest of the week.
        from automations.new_starts_box import names_fill
        from automations.recruiting_report.fill import _client
        names_fill.tick(sh, _client())
    board = W.find_tab(titles, W.BOARD_PREFIX, sunday)
    lineup = W.find_tab(titles, W.LINEUP_PREFIX, sunday)
    if not board or not lineup:
        print("no board / line up tab for WE %s -- nothing done" % sunday)
        return 0
    state = STATE_FILE if a.sheet == C.SPREADSHEET_ID else STATE_FILE.with_name(
        "lineup_pool_state.sandbox.json")
    # --tick: no force, so a minute with the same Off/T as last time costs one
    # board read and nothing else (needs_look; the hourly full look still runs)
    n = sync(sh, board, lineup, day, apply=not a.dry_run, state_path=state,
             force=not a.tick)
    if n or not a.tick:
        print("%s %d cell(s) (line up + board Int X)" % ("would write" if a.dry_run else "wrote", n))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
