"""Today's Spectrum sales, off the reps' Slack posts, onto Raf's Sales Board.

WHY. Spectrum has no live feed: Raf typed each Spectrum sale into the sheet by
hand, after the fact, so all day SPECTRUM TOTALS read 0 -- and so did every
report that reads the sheet (the headcount, the org boards). The live Slack
board already counts the reps' own posts (spectrum_slack). Megan 2026-12-14:
"Yes, we can write them in to test on the live one."

SOURCE  #alphalete-sales -> the reps' running Spectrum tally posts, every line
        seen today at its highest count (spectrum_slack.read_today).
TARGET  'Alphalete SALES BOARD 2025' (1MC9pf…N2CmHc) -> 'Sales Board WE <m>.<d>'
        -> TODAY's block -> on the rep's row (col C):
            Spectrum Internet  :wireless:  -> Int
            Spectrum TV        :tv:        -> DTV   (sale_transfers' rule)
            Spectrum line      :iphone:    -> NL
        Apps is a formula and Int Up is AT&T's; neither is ever written.
        Rows and columns are found by label and banner on every run.

WHAT IT WILL NOT DO -- the safety story for a writer on a sheet people edit:
  * Write a row whose Campaign isn't Spectrum. That sale would land in ATT
    TOTALS; it is logged for a person instead.
  * Write a rep the AT&T sweep wrote today: two writers on one cell.
  * OVERWRITE A PERSON. A cell is written only while it is blank or still
    holds exactly what Lucy last wrote there (STATE_PATH). Raf still corrects
    by hand; once he does, that cell is his, and a disagreement is logged.
  * Blank a number, or write over a roll-call letter. Plain X gives way to a
    sale, as on the AT&T side (Raf, 2026-10-05: a sale beats an X).
  * Guess on a shared line ('Nik/Mike'): the sale goes to the first name the
    board places -- the rep the Slack board credits -- and the line is logged
    so a person can move it.

Runs inside the 5-minute sweep (run.sweep), on the grid that sweep already
read: no extra Sheets read, one batch write only when a count moved.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from automations.alphalete_sales_board import fill as F
from automations.alphalete_sales_board import spectrum_slack as S
from automations.rep_sales_fill import board as B

STATE_PATH = (Path.home() / ".config" / "recruiting-report"
              / "spectrum_fill_written.json")

# OFF (Megan 2026-12-14, for Raf: "Raf DOES NOT want the sales board updated
# with spectrum numbers"). Raf types Spectrum into the sheet himself. While
# off, run() writes nothing, and the first sweep after takes back whatever
# Lucy wrote (undo): every cell that still holds exactly her number goes back
# to blank; a cell a person changed since is theirs and stays. The live Slack
# board still counts Spectrum off the posts (spectrum_slack) -- only the sheet
# write is off. Turning it back on is Raf's call, not ours.
FILL = False

# Slack product -> the board's column.
TO_BOARD = {"Int": "Int", "TV": "DTV", "NL": "NL"}
WRITES = ("Int", "DTV", "NL")


def _plain(name: str) -> str:
    from automations.weekly_knock_dispositions.teams import _plain as P
    return P(name)


# --- what Slack says each rep sold -------------------------------------------
def wanted(rows: Sequence[Dict], teams) -> Tuple[Dict[str, Dict[str, int]], List[str]]:
    """({board key: {'Int','DTV','NL'}}, notes). One rep per line: the first
    name the board places. A line nobody on the board matches is a note."""
    out: Dict[str, Dict[str, int]] = {}
    notes: List[str] = []
    for r in rows or ():
        if not any(int(r.get(k, 0) or 0) for k in TO_BOARD):
            continue
        names = list(r.get("names") or [])
        key = next((k for k in (S.board_name(n, teams, names) for n in names) if k), "")
        line = "/".join(names)
        if not key:
            notes.append("%r: no rep on the board by that name -- not written" % line)
            continue
        if len(names) > 1:
            notes.append("%r: shared line, credited to %s" % (line, key.title()))
        acc = out.setdefault(key, {m: 0 for m in WRITES})
        for k, m in TO_BOARD.items():
            acc[m] += int(r.get(k, 0) or 0)
    return out, notes


# --- what Lucy wrote last (so a person's number is never overwritten) ---------
def load_written(day: dt.date, path: Path = STATE_PATH) -> Dict[str, str]:
    try:
        d = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return dict(d.get("cells") or {}) if d.get("day") == day.isoformat() else {}


def save_written(day: dt.date, cells: Dict[str, str], path: Path = STATE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"day": day.isoformat(), "cells": cells},
                               indent=1, sort_keys=True))


def _ck(label: str, metric: str) -> str:
    return "%s|%s" % (" ".join(str(label).split()), metric)


# --- the plan ------------------------------------------------------------------
def plan(grid, day: dt.date, want: Dict[str, Dict[str, int]], *,
         skip: Sequence[str] = (), written: Optional[Dict[str, str]] = None
         ) -> Tuple[List[Dict], List[str], Dict[str, str]]:
    """([{range, values}], notes, {cell key: value Lucy now owns}) for TODAY."""
    written = written or {}
    cols = B.day_blocks(grid).get(day.strftime("%A"))
    if not cols:
        return [], ["no %s block on the tab -- the day banners may have changed"
                    % day.strftime("%A")], {}
    camp_col = F.meta_columns(grid).get("Campaign")
    last = B.last_rep_row(grid)
    rows: Dict[str, Optional[int]] = {}
    for r in range(B.SUB_ROW + 1, last + 1):
        k = _plain(B.cell(grid, r, B.NAME_COL))
        if k:
            rows[k] = None if k in rows else r            # two rows: a person's call
    skip_keys = {_plain(n) for n in skip}

    updates: List[Dict] = []
    notes: List[str] = []
    owned: Dict[str, str] = {}
    for key, w in sorted(want.items()):
        who = key.title()
        if key not in rows:
            notes.append("%s: no row on the board -- not written" % who)
            continue
        r = rows[key]
        if r is None:
            notes.append("%s: two rows on the board -- not written" % who)
            continue
        label = B.cell(grid, r, B.NAME_COL)
        if key in skip_keys:
            notes.append("%s: the AT&T sweep writes this row today -- left to it" % who)
            continue
        camp = B.cell(grid, r, camp_col).strip() if camp_col else ""
        if camp_col and "spectrum" not in camp.lower():
            notes.append("%s: Campaign is %r, not Spectrum -- not written (it would "
                         "count in ATT TOTALS)" % (who, camp or "blank"))
            continue

        cur = {m: B.cell(grid, r, c).strip() for m, c in cols.items() if m in B.METRICS}
        status = {m: v for m, v in cur.items() if B.is_status(v)}
        cleared = set()
        if status:
            if not all(v.upper() == "X" for v in status.values()):
                notes.append("%s: day carries %s -- left alone" % (
                    who, ", ".join("%s=%r" % kv for kv in sorted(status.items()))))
                continue
            cleared = set(status)                       # a sale beats an X
            notes.append("%s: was marked X but sold Spectrum -- X cleared" % who)

        for m in sorted(cleared - set(WRITES)):        # e.g. an x under Int Up
            updates.append({"range": F._a1(r, cols[m]), "values": [[""]]})
        for m in WRITES:
            c = cols.get(m)
            if not c:
                continue
            new = w.get(m, 0)
            new_s = str(new) if new else ""
            now = "" if m in cleared else cur.get(m, "")
            mine = written.get(_ck(label, m))
            if m in cleared:
                updates.append({"range": F._a1(r, c), "values": [[new_s]]})
                if new_s:
                    owned[_ck(label, m)] = new_s
                continue
            if now == new_s:
                if new_s:
                    owned[_ck(label, m)] = new_s
                continue
            if not new_s:
                continue                                # never blank a number
            if now == "" or now == mine:
                updates.append({"range": F._a1(r, c), "values": [[new_s]]})
                owned[_ck(label, m)] = new_s
            else:
                notes.append("%s: %s holds %r, Slack says %s -- a person's number, "
                             "left alone" % (who, m, now, new_s))
    return updates, notes, owned


def spectrum_rows(grid) -> List[str]:
    """Col-C labels of the reps whose Campaign is Spectrum."""
    camp_col = F.meta_columns(grid).get("Campaign")
    if not camp_col:
        return []
    return [B.cell(grid, r, B.NAME_COL)
            for r in range(B.SUB_ROW + 1, B.last_rep_row(grid) + 1)
            if B.cell(grid, r, B.NAME_COL).strip()
            and "spectrum" in B.cell(grid, r, camp_col).lower()]


def _patch(grid, updates: List[Dict]) -> None:
    """Put the written values into the grid in hand, so what this sweep reads
    next (the headcount) sees them without another Sheets read."""
    import re
    for u in updates:
        m = re.match(r"([A-Z]+)(\d+)$", u["range"])
        if not m:
            continue
        col = 0
        for ch in m.group(1):
            col = col * 26 + ord(ch) - 64
        r = int(m.group(2))
        while len(grid) < r:
            grid.append([])
        row = grid[r - 1]
        while len(row) < col:
            row.append("")
        row[col - 1] = u["values"][0][0]


def run(ws, grid, day: dt.date, *, skip: Sequence[str] = (), apply_writes: bool,
        log=print, rows=None, path: Path = STATE_PATH) -> int:
    """Read Slack, write the day's Spectrum onto the tab. Returns cells written
    (0 on a preview). Never raises on its own account -- the caller wraps it
    anyway, because the AT&T write is what the sweep exists for."""
    if not FILL:
        return undo(ws, grid, day, apply_writes=apply_writes, log=log, path=path)
    if rows is None:
        rows = S.read_today(day, log=log)
    if rows is None:
        log("spectrum fill: Slack not read -- sheet left as is")
        return 0
    try:
        from automations.weekly_knock_dispositions import teams as T
        teams = T.from_grid(grid, ws.title)
    except Exception as e:  # noqa: BLE001
        log("spectrum fill: no team book (%s) -- only first names unique on "
            "the board can be placed" % type(e).__name__)
        teams = None
    want, notes = wanted(rows, teams)
    written = load_written(day, path)
    updates, plan_notes, owned = plan(grid, day, want, skip=skip, written=written)
    for n in notes + plan_notes:
        log("  spectrum: %s" % n)
    if not apply_writes:
        log("spectrum fill: %d cell(s) would change (preview)" % len(updates))
        for u in updates[:20]:
            log("    %s -> %r" % (u["range"], u["values"][0][0]))
        return 0
    if updates:
        F.apply(ws, updates)
        _patch(grid, updates)
        log("spectrum fill: wrote %d cell(s) to %s" % (len(updates), ws.title))
    else:
        log("spectrum fill: %s already matches Slack" % ws.title)
    written.update(owned)
    save_written(day, written, path)
    return len(updates)


def undo(ws, grid, day: dt.date, *, apply_writes: bool, log=print,
         path: Path = STATE_PATH) -> int:
    """Take back what Lucy wrote, while FILL is off. Returns cells blanked.

    Only cells that STILL hold exactly the number Lucy wrote (STATE_PATH) are
    blanked; one a person changed since is theirs and is only logged. Works off
    the state file's own day, as long as that day is on this week's tab (the
    sweep's tab runs Monday-Sunday); an older one is just forgotten. Once
    applied the state is emptied, so later sweeps do nothing at all."""
    try:
        d = json.loads(path.read_text())
    except (OSError, ValueError):
        return 0
    cells = dict(d.get("cells") or {})
    try:
        was = dt.date.fromisoformat(d.get("day") or "")
    except ValueError:
        was = None
    if not cells or was is None:
        return 0
    if not (0 <= (day - was).days < 7 and was.weekday() <= day.weekday()):
        log("spectrum fill off: Lucy's %s cells are on an older tab -- left; "
            "forgetting them" % was.isoformat())
        if apply_writes:
            save_written(was, {}, path)
        return 0
    cols = B.day_blocks(grid).get(was.strftime("%A")) or {}
    rows = {" ".join(B.cell(grid, r, B.NAME_COL).split()): r
            for r in range(B.SUB_ROW + 1, B.last_rep_row(grid) + 1)
            if B.cell(grid, r, B.NAME_COL).strip()}
    updates: List[Dict] = []
    for key, mine in sorted(cells.items()):
        label, _, m = key.rpartition("|")
        r, c = rows.get(label), cols.get(m)
        if not r or not c:
            log("  spectrum undo: %s %s -- row or column not found, left" % (label, m))
            continue
        now = B.cell(grid, r, c).strip()
        if now == mine:
            updates.append({"range": F._a1(r, c), "values": [[""]]})
        elif now:
            log("  spectrum undo: %s %s holds %r (Lucy wrote %r) -- a person's "
                "number, left" % (label, m, now, mine))
    if not apply_writes:
        log("spectrum fill off: %d cell(s) Lucy wrote would go back to blank "
            "(preview)" % len(updates))
        for u in updates[:20]:
            log("    %s -> ''" % u["range"])
        return 0
    if updates:
        F.apply(ws, updates)
        _patch(grid, updates)
        log("spectrum fill off: took back %d cell(s) Lucy wrote on %s" % (
            len(updates), ws.title))
    save_written(was, {}, path)
    return len(updates)
