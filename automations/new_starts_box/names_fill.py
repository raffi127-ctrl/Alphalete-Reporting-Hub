# -*- coding: utf-8 -*-
"""Monday's new starts -> the Line Up's 'New Starts' list + the Sales Board box.

Raf 2026-12-28 (10:14 PM, a Monday): "these new starts aren't coming up green".
Stations paints a name green when it is in its New Starts list, and that list
is a mirror of the Line Up's -- typed by hand, so the people Raf had already
placed on Stations were white until somebody typed them (Eve 2026-12-29: do it
from the OBCL on Mondays).

WHO COUNTS. A row of 'D2D OBCL <monday>' with a Classroom AND a Final Status.
Classroom alone is not enough: on 12/7 it was typed ahead of time, and 16
people had one and never made the board; 14 of them had a blank Final Status.
A status that says they are not staying (STAYS_OUT) doesn't count either.

THE RULES, because people type in both lists too:
  * a name already there, in any spelling names.match knows, is not added
    again ('Oscar Sample' / 'Oscar Sample Jr'); an ambiguous one is left to a
    person and said in the log;
  * new names go in the first EMPTY cells; nothing is changed or cleared;
  * once a name was seen or added it is never added again that week (state
    file), so a name somebody deletes stays deleted.

Runs inside the Line Up's every-minute timer (alphalete_sales_board/
lineup_pool --tick, Lucy 1): Monday from 2 PM and Tuesday, every 10 minutes.

    python -m automations.new_starts_box.names_fill --dry-run
    python -m automations.new_starts_box.names_fill --sheet <sandbox id> --day 2026-12-28
Python 3.9-safe.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.new_starts_box import box as X
from automations.new_starts_box import config as C
from automations.new_starts_box import sources as S
from automations.new_starts_box.names import match, norm

STATE_FILE = Path.home() / ".config" / "recruiting-report" / "new_starts_names_state.json"
EVERY = dt.timedelta(minutes=10)
MONDAY_FROM = 14                      # the last classroom starts at 1:00 PM
OBCL_CLASSROOM, OBCL_STATUS = "Classroom", "Final Status"
STAYS_OUT = re.compile(r"terminat|no.?show|resched|quit|declin", re.I)
LINEUP_HEAD = "New Starts"
STATIONS_LAST_ROW = 158               # Stations mirrors the Line Up down to here


def showed_up(grid) -> List[str]:
    """Full names off the OBCL, in its order: Classroom + Final Status filled."""
    hrow, cols = S._header(grid, (C.OBCL_FIRST_LABEL, C.OBCL_LAST_LABEL,
                                  OBCL_CLASSROOM, OBCL_STATUS), scan_rows=len(grid))
    out, seen = [], set()
    for r in range(2, len(grid) + 1):
        if r == hrow:
            continue
        # EXACT text, spaces included: Stations compares letter by letter, and
        # its names are pasted from the OBCL's own =Name&" "&Last Name -- so
        # 'Samantha (SJ)  Fakename' has two spaces there and must here too.
        name = "%s %s" % (X.cell(grid, r, cols[C.OBCL_FIRST_LABEL]),
                          X.cell(grid, r, cols[C.OBCL_LAST_LABEL]))
        status = X.cell(grid, r, cols[OBCL_STATUS]).strip()
        if (not norm(name) or not X.cell(grid, r, cols[OBCL_CLASSROOM]).strip()
                or not status or STAYS_OUT.search(status) or norm(name) in seen):
            continue
        seen.add(norm(name))
        out.append(name)
    return out


def _missing(want: List[str], there: List[str], where: str) -> Tuple[List[str], List[str]]:
    out, notes = [], []
    for name in want:
        hit, why = match(name, [(n, n) for n in there])
        if hit:
            continue
        if not why.endswith("matches nothing"):
            notes.append("%s: %s -- not added, a person decides" % (where, why))
            continue
        out.append(name)
    return out, notes


def plan_lineup(values, want: List[str]) -> Tuple[List[Tuple[str, str]], List[str]]:
    from automations.alphalete_sales_board import lineup_pool as P
    hdr, heads = P.pool_layout(values)
    col = heads.get(LINEUP_HEAD) if hdr else None
    if not col:
        return [], ["Line Up: no %r list -- nothing added" % LINEUP_HEAD]
    there = [X.cell(values, r, col).strip() for r in range(hdr + 1, len(values) + 1)]
    gone = [X.cell(values, r, heads["Terminated"]).strip()
            for r in range(hdr + 1, len(values) + 1)] if "Terminated" in heads else []
    add, notes = _missing(want, [n for n in there + gone if n], "Line Up")
    free = [r for r in range(hdr + 1, STATIONS_LAST_ROW + 1)
            if not X.cell(values, r, col).strip()]
    if len(add) > len(free):
        notes.append("Line Up: no room for %s" % ", ".join(add[len(free):]))
    return [(X.a1(r, col), n) for r, n in zip(free, add)], notes


def plan_box(grid, want: List[str]) -> Tuple[List[Tuple[str, str]], List[str]]:
    hrow, cols = X.find_box(grid)
    end = next((r for r in range(hrow + 1, len(grid) + 1)
                if norm(X.cell(grid, r, X.NAME_COL)).startswith("new starts")),
               len(grid) + 1)
    el_paso = [X.cell(grid, r, X.NAME_COL).strip() for r in range(end + 1, len(grid) + 1)]
    there = [n for _r, n in X.entries(grid, hrow)] + [n for n in el_paso if n]
    add, notes = _missing(want, there, "New Starts box")
    data = [cols[k] for k in (C.BOX_NAME_LABEL, C.BOX_TRAINER_LABEL,
                              C.BOX_LOCATION_LABEL, C.BOX_TEAM_LABEL)]
    # the last row before the next box stays blank; a 'Roll Call' row is a header
    free = [r for r in range(hrow + 1, end - 1)
            if not any(X.cell(grid, r, c).strip() for c in data)
            and "roll call" not in {str(v).strip().lower() for v in grid[r - 1]}]
    if len(add) > len(free):
        notes.append("New Starts box: no room for %s" % ", ".join(add[len(free):]))
    return [(X.a1(r, cols[C.BOX_NAME_LABEL]), n) for r, n in zip(free, add)], notes


def due(now: dt.datetime, state: dict) -> bool:
    if not (now.weekday() == 1 or (now.weekday() == 0 and now.hour >= MONDAY_FROM)):
        return False
    try:
        return now - dt.datetime.fromisoformat(state.get("checked_at", "")) >= EVERY
    except ValueError:
        return True


def load_state(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=1), encoding="utf-8")


def sync(sh, client, day: dt.date, apply: bool, state_path: Path = STATE_FILE,
         now: Optional[dt.datetime] = None, log=print) -> int:
    """Names written (or that would be). Reads only the OBCL when it has
    nobody new since last time."""
    from automations.alphalete_sales_board import config as SC, week_roll as W
    now = now or dt.datetime.now()
    state = load_state(state_path)
    if state.get("week") != C.obcl_tab(day):
        state = {"week": C.obcl_tab(day), "done": {}}
    state["checked_at"] = now.isoformat(timespec="seconds")
    if apply:
        _save(state_path, state)      # first: a crash retries in 10 minutes, not 1
    book = client.open_by_key(C.OBCL_BOOK_ID)
    try:
        ws = S.open_tab(book, C.obcl_tab(day), "the week's classroom intake")
    except RuntimeError:
        return 0                      # a week with no classroom
    people = showed_up(ws.get_all_values())
    done: Dict[str, List[str]] = state["done"]
    todo = {k: [n for n in people if norm(n) not in done.get(k, [])]
            for k in ("lineup", "box")}
    if not any(todo.values()):
        return 0
    titles = [w.title for w in sh.worksheets()]
    sunday, wrote = SC.week_ending(day), 0
    for key, prefix, plan in (("lineup", W.LINEUP_PREFIX, plan_lineup),
                              ("box", W.BOARD_PREFIX, plan_box)):
        title = W.find_tab(titles, prefix, sunday)
        if not todo[key]:
            continue
        if not title:
            log("  new starts: no %r tab for WE %s yet" % (prefix, sunday))
            continue
        try:
            tab = sh.worksheet(title)
            writes, notes = plan(tab.get_all_values(), todo[key])
            if writes and apply:
                tab.batch_update([{"range": a, "values": [[n]]} for a, n in writes],
                                 value_input_option="RAW")
        except Exception as e:  # noqa: BLE001 -- one list failing never stops the other
            log("  new starts: %s FAILED: %s: %s" % (title, type(e).__name__, str(e)[:200]))
            continue
        for a, n in writes:
            log("  new starts: %s %s <- %s" % (title, a, n))
        for n in notes:
            log("  new starts: " + n)
        wrote += len(writes)
        if apply:
            stuck = " | ".join(notes)
            done[key] = done.get(key, []) + [norm(n) for n in todo[key] if n not in stuck]
            _save(state_path, state)
    return wrote


def tick(sh, client, now: Optional[dt.datetime] = None) -> int:
    """The every-minute timer's call. Never raises."""
    now = now or dt.datetime.now()
    try:
        if not due(now, load_state(STATE_FILE)):
            return 0
        return sync(sh, client, now.date(), True, now=now)
    except Exception as e:  # noqa: BLE001
        print("  new starts FAILED: %s: %s" % (type(e).__name__, str(e)[:200]))
        return 0


def main(argv=None) -> int:
    import argparse
    from automations.recruiting_report.fill import _client
    p = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    p.add_argument("--sheet", default=C.SPREADSHEET_ID)
    p.add_argument("--day", help="YYYY-MM-DD, default today")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    day = dt.date.fromisoformat(a.day) if a.day else dt.date.today()
    client = _client()
    state = STATE_FILE if a.sheet == C.SPREADSHEET_ID else STATE_FILE.with_name(
        "new_starts_names_state.sandbox.json")
    n = sync(client.open_by_key(a.sheet), client, day, not a.dry_run, state)
    print("%s %d name(s)" % ("would write" if a.dry_run else "wrote", n))
    return 0


if __name__ == "__main__":
    sys.exit(main())
