"""Fill the 'Week 1 Data' block of Raf's NEW Focus Report (new start
retention, weeks 1-4) from the Alphalete SALES BOARD 2025.

  read : Alphalete SALES BOARD 2025 -> tab 'Sales Board WE m.dd'
         (week 1 = 'New Starts/Raf' box; weeks 2-4 = Field Status rows)
  write: All in One Local Office - Raf -> tab 'NEW Focus Report' ->
         block 'Week 1 Data', the WE column found by its row-1 date

Only the COUNT rows are written (values, no formulas: Megan 11/30). The %
rows already hold Raf's / Maud's IFERROR formulas and colors: never touched.
Rows are found by their column-B label, weeks by the row-1 date. Cells
someone already typed are left alone unless --overwrite.

Flow (Raf's Loom 11/29): Wednesday Alisson cleans the board (Terminated
marked back to the day after the last day they came), Thursday this runs on
the week that ended last Sunday.

Odd cases (due Monday but gone from the board without a T; on the board as
2nd/3rd/4th Wk without being ours last week) are not counted: they go into
the note of that week's 'Scheduled' cell so somebody can look.

    python -m automations.new_start_retention.run --dry-run
    python -m automations.new_start_retention.run --we 2026-11-29 --sandbox
    python -m automations.new_start_retention.run --backfill --sandbox
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from typing import Dict, List, Optional, Tuple

from automations.new_start_retention import count as N

from automations.alphalete_sales_board.config import SPREADSHEET_ID as BOARD_BOOK  # noqa: E402
TARGET_GID = 1428570491
TARGET_TITLE = "NEW Focus Report"
SANDBOX_TITLE = "NEW Focus Report - Retention SANDBOX (Claude)"
BOARD_PREFIX = "Sales Board WE"
FIRST_WEEK = dt.date(2026, 6, 14)      # first WE with a board tab before it


def _key(label: str) -> str:
    """'WK2 Scheduled New Starts for Monday' == 'Wk 2 new starts scheduled
    for Monday' -> one key: WK2 + sorted words."""
    s = re.sub(r"WK\s*(\d)", r"WK\1", N.norm(label))
    return " ".join(sorted(s.split()))


def target_rows(w1, wk: Dict[int, "N.WeekN"]) -> Dict[str, int]:
    """{row label: value} for one week."""
    out: Dict[str, int] = {}
    if w1:
        for d in N.DAYS:
            if d in w1.showed:
                out["%s Showed" % d.title()] = w1.showed[d]
                out["Terminated %s" % d.title()] = w1.terminated[d]
    for n, w in wk.items():
        out["Wk%d Scheduled New Starts for Monday" % n] = w.scheduled
        out["Wk %d New Starts Showed Up Monday" % n] = w.showed_monday
        out["Wk %d New Starts Terminated by EOW" % n] = w.terminated_eow
        out["Wk %d New Starts Around EOW" % n] = w.around_eow
    return out


def note_for(wk: Dict[int, "N.WeekN"]) -> Dict[int, str]:
    """{week: note text} for the Scheduled cell, only when something is odd."""
    out = {}
    for n, w in wk.items():
        lines = []
        if w.missing:
            lines.append("Due Monday but not on the board (counted as terminated): "
                         + ", ".join(N.WK_TAG.sub("", x).strip() for x in w.missing))
        if w.transfers:
            lines.append("On the board as week %d but not ours last week (NOT counted): " % n
                         + ", ".join(N.WK_TAG.sub("", x).strip() for x in w.transfers))
        if lines:
            out[n] = "Lucy: " + "\n".join(lines)
    return out


def week_of(today: dt.date) -> dt.date:
    """The WE Sunday that already ended: on Thursday 12/3 -> 11/29."""
    return today - dt.timedelta(days=(today.weekday() + 1) % 7 or 7)


def find_board(titles, sunday: dt.date) -> Optional[str]:
    for t in titles:
        m = re.match(r"^\s*Sales Board WE\s+(\d{1,2})\.(\d{1,2})\s*$", t, re.I)
        if m and (int(m.group(1)), int(m.group(2))) == (sunday.month, sunday.day):
            return t
    return None


def header_cols(values) -> Dict[dt.date, int]:
    out = {}
    for i, x in enumerate(values[0] if values else []):
        try:
            out[dt.datetime.strptime(str(x).strip(), "%m/%d/%y").date()] = i + 1
        except ValueError:
            pass
    return out


def label_rows(values) -> Dict[str, int]:
    """Labels of the Week 1 Data block only (col B), by key."""
    start = next((i + 1 for i, r in enumerate(values)
                  if len(r) > 1 and N.norm(r[1]) == "WEEK 1 DATA"), 0)
    out = {}
    for r in range(start + 1, min(start + 45, len(values)) + 1):
        lab = values[r - 1][1] if len(values[r - 1]) > 1 else ""
        if N.norm(lab) in ("OFFICE GOALS",) or N.norm(lab).startswith("ATT INT"):
            break
        if lab.strip():
            out.setdefault(_key(lab), r)
    return out


def a1(r: int, c: int) -> str:
    s = ""
    while c:
        c, m = divmod(c - 1, 26)
        s = chr(65 + m) + s
    return "%s%d" % (s, r)


def plan_week(focus, rows, cols, sunday, result, overwrite) -> Tuple[List[Tuple[str, int]], List[str], Dict[int, str]]:
    """([(a1, value)], [skipped reasons], {row: note})."""
    col = cols.get(sunday)
    if not col:
        return [], ["no %s column in the tab" % sunday.strftime("%m/%d/%y")], {}
    w1 = result["week1"]
    wk = {n: result["wk%d" % n] for n in (2, 3, 4)}
    cells, skipped = [], []
    for label, v in target_rows(w1, wk).items():
        r = rows.get(_key(label))
        if not r:
            skipped.append("row not found: %r" % label)
            continue
        cur = focus[r - 1][col - 1] if col - 1 < len(focus[r - 1]) else ""
        if str(cur).strip() and not overwrite:
            if str(cur).strip() != str(v):
                skipped.append("%s %s: typed %s, Lucy %s (kept)" % (a1(r, col), label, cur, v))
            continue
        cells.append((a1(r, col), v))
    notes = {}
    for n, text in note_for(wk).items():
        r = rows.get(_key("Wk%d Scheduled New Starts for Monday" % n))
        if r:
            notes[r] = text
    return cells, skipped, {(r, col): t for r, t in notes.items()}


def open_target(book, sandbox: bool, dry_run: bool):
    src = next(w for w in book.worksheets() if w.id == TARGET_GID)
    if not sandbox:
        return src
    ws = next((w for w in book.worksheets() if w.title == SANDBOX_TITLE), None)
    if ws:
        return ws
    if dry_run:
        print("  (dry run) would copy %r -> %r" % (TARGET_TITLE, SANDBOX_TITLE))
        return src
    print("  copying %r -> %r" % (TARGET_TITLE, SANDBOX_TITLE))
    return book.duplicate_sheet(src.id, insert_sheet_index=src.index + 1,
                                new_sheet_name=SANDBOX_TITLE)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--we", help="week ending Sunday YYYY-MM-DD (default: the last one that ended)")
    ap.add_argument("--backfill", action="store_true", help="every week with a board tab")
    ap.add_argument("--sandbox", action="store_true", help="write on the copy tab %r" % SANDBOX_TITLE)
    ap.add_argument("--dry-run", action="store_true", help="print, write nothing")
    ap.add_argument("--overwrite", action="store_true", help="replace numbers already in the cells")
    a = ap.parse_args(argv)

    from automations.recruiting_report import fill
    from automations.shared.workbooks import ALL_IN_ONE_RAF

    board = fill.open_by_key(BOARD_BOOK)
    meta = board.fetch_sheet_metadata({"fields": "sheets(properties(title))"})
    titles = [s["properties"]["title"] for s in meta["sheets"]]
    if a.backfill:
        weeks, s = [], FIRST_WEEK
        while s <= week_of(dt.date.today()):
            weeks.append(s)
            s += dt.timedelta(days=7)
    else:
        weeks = [dt.date.fromisoformat(a.we) if a.we else week_of(dt.date.today())]
    # Weeks 3-4 follow people from the box 2-3 weeks back: read every board
    # tab from 3 weeks before the first week asked, chained oldest first.
    start = weeks[0] - dt.timedelta(days=21)
    chain, s0 = {}, start
    while s0 <= weeks[-1]:
        t = find_board(titles, s0)
        if t:
            chain[s0] = t
        s0 += dt.timedelta(days=7)
    need = sorted(set(chain.values()))
    res = board.values_batch_get(["'%s'" % t for t in need])     # one read for all tabs
    tabs = {t: vr.get("values", []) for t, vr in zip(need, res["valueRanges"])}
    results = N.count_weeks({d: tabs[t] for d, t in chain.items()})

    book = fill.open_by_key(ALL_IN_ONE_RAF)
    ws = open_target(book, a.sandbox, a.dry_run)
    focus = book.values_get("'%s'" % ws.title).get("values", [])
    rows, cols = label_rows(focus), header_cols(focus)
    print("  target: %r (%d labels in Week 1 Data)" % (ws.title, len(rows)))

    all_cells, all_notes = [], {}
    for s in weeks:
        cur, prev = find_board(titles, s), find_board(titles, s - dt.timedelta(days=7))
        if not cur:
            print("  WE %s: no board tab, skipped" % s)
            continue
        result = results[s]
        cells, skipped, notes = plan_week(focus, rows, cols, s, result, a.overwrite)
        w1 = result["week1"]
        print("\n  WE %s (%s%s)" % (s, cur, "" if prev else ", no tab a week before: transfers not checked"))
        if w1:
            print("    week 1: " + "  ".join("%s %d/-%d" % (d[:3].title(), w1.showed[d], w1.terminated[d])
                                            for d in N.DAYS if d in w1.showed))
        for n in (2, 3, 4):
            w = result["wk%d" % n]
            print("    wk %d: scheduled %d, showed Mon %d, terminated %d, around %d"
                  % (n, w.scheduled, w.showed_monday, w.terminated_eow, w.around_eow))
        for x in skipped:
            print("    - " + x)
        for (r, c), t in notes.items():
            print("    note %s: %s" % (a1(r, c), t.replace("\n", " | ")))
        print("    %d cell(s) to write" % len(cells))
        all_cells += cells
        if cells:                       # weeks Raf typed by hand: no Lucy notes on them
            all_notes.update(notes)

    if a.dry_run:
        print("\n  (dry run) %d cell(s), %d note(s) NOT written" % (len(all_cells), len(all_notes)))
        return 0
    if all_cells:
        ws.batch_update([{"range": c, "values": [[v]]} for c, v in all_cells],
                        value_input_option="USER_ENTERED")
    if all_notes:
        book.batch_update({"requests": [{"updateCells": {
            "range": {"sheetId": ws.id, "startRowIndex": r - 1, "endRowIndex": r,
                      "startColumnIndex": c - 1, "endColumnIndex": c},
            "rows": [{"values": [{"note": t}]}], "fields": "note"}}
            for (r, c), t in all_notes.items()]})
    print("\n  wrote %d cell(s), %d note(s) on %r" % (len(all_cells), len(all_notes), ws.title))
    return 0


if __name__ == "__main__":
    sys.exit(main())
