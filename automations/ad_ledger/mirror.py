"""Keeps Carlos's ad tabs in the Vantura workbook fed, and the hub's copy of
his tracker current -- by copying values, every few minutes.

WHY (2026-11-29). Carlos moved his live-ads tracker and his Ad Sales Board
into the Vantura Master Sales Board ("where I do everything else"). The
board's numbers are still PRODUCED in the recruiting hub by jobs that serve
every office (ad_sales_board on Lucy 2 -> 'Ad Sales Data'; since_live ->
'SL Funnel'; billing_holds on Lucy 1 -> 'Billing Holds'), and those same
jobs still READ his tracker from the hub.

HOW THE TWO WORKBOOKS TALK (settled the same evening):

* hub -> Vantura is LIVE. Vantura's 'Ad Sales Data', 'SL Funnel' and
  'Billing Holds' are IMPORTRANGE formulas -- Carlos: "we need to make the
  allow access click happen, I don't like this 10 min thing". (The "Allow
  access" answered three times without sticking while the hub was slow, then
  took.) Each formula is wrapped ARRAYFORMULA(IFERROR(live, the '(sync)'
  copy)), and THIS job keeps those '<tab> (sync)' copies filled, so an import
  that errors shows the last copy instead of an empty board. The ARRAYFORMULA
  is not decoration: until 2026-12-01 the wrap was a bare IFERROR(live, range),
  which answers an import error with "#VALUE! A matching value could not be
  found" in A1 -- so every hub hiccup (13:50-13:58 that day) blanked the board
  instead of falling back.
  'Ad Sales Data' also checks what the import brought (2026-12-03): twice
  that day it arrived with no error and columns G onward blank, so every Ad
  Pull read 0 for up to 13 minutes. Its LET ends IF(header G is "Pull" and
  column G holds a number, live, the '(sync)' copy).
  And an import can go STALE with no error at all (2026-12-07): the hub was
  slow all day, the import stopped refreshing, and the board sat on that
  morning's pull (5) until 3:55 PM while the hub and the '(sync)' copy both
  held 83. Nothing in the formula can see that, so this job does: each pass
  it compares the live tab with the rows it just copied, and after
  FEED_STRIKES passes in a row that differ it re-fetches the import by
  moving the three range boundaries (the same rows, a new range string).
* Vantura -> hub stays a plain copy, on purpose: a formula that says
  "Loading..." at 5am is how since_live or billing_holds reads an empty
  tracker. Only once the tracker's Q1 says "home: vantura", and never from a
  read that looks empty or mis-shaped.

  hub -> Vantura   'Ad Sales Data (sync)'  (Carlos's rows only; the inbox-
                                            email and applicant-name columns
                                            are left blank)
                   'SL Funnel (sync)', 'Billing Holds (sync)'
  Vantura -> hub   'carlos' live ads'

Values are read UNFORMATTED and written RAW, so a number stays a number and
a date stays a date serial; each tab keeps its own cell formats.

    python -m automations.ad_ledger.mirror            # one pass
    python -m automations.ad_ledger.mirror --dry-run  # read, compare, write nothing
"""
from __future__ import annotations  # the office machines run Python 3.9

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import List, Tuple

from automations.ad_ledger.store import BOOK_ID, HUB_ID, _col

MANAGER = "Carlos Hidalgo"
DATA_TAB, FUNNEL_TAB, HOLDS_TAB, TRACKER_TAB = "Ad Sales Data", "SL Funnel", "Billing Holds", "carlos' live ads"
DATA_COLS = 44                      # A..AR
BLANK_COLS = (3, 8, 9)              # D Inbox Email, I # Names, J Names -- not needed by any formula
TRACKER_COLS = 15                   # A..O
TRACKER_HEAD = ["Week Ending", "Date Posted", "Closed Date", "Indeed Account", "Active", "Ad Title"]
TRACKER_MIN_ROWS = 10               # fewer than this is a bad read, not a tracker
SYNC = " (sync)"                    # Vantura's fallback copy of a hub tab
STAMP_CELL = "AT1"                  # on Vantura 'Ad Sales Data (sync)': when the copies were last made
# The live feed's three imports, as the hub tab's row ranges. Every set covers
# rows 1..20000 once; moving to the next set is what makes Sheets fetch again.
FEED_RANGES = (("A1:AR6000", "A6001:AR12000", "A12001:AR20000"),
               ("A1:AR6001", "A6002:AR12001", "A12002:AR20000"),
               ("A1:AR5999", "A6000:AR11999", "A12000:AR20000"))
FEED_STRIKES = 3                    # passes in a row (about 6 minutes) the live tab may trail the hub
FEED_COLS = (4, 5, 6, 7, 10)        # E Ad Title, F City, G Pull, H To Call List, K Week Start
FEED_STATE = Path(__file__).resolve().parents[2] / "output" / "ad_ledger" / "feed_watch.json"


def _log(msg: str) -> None:
    print("%s  %s" % (dt.datetime.now().strftime("%m-%d %H:%M:%S"), msg), flush=True)


def _get(ws, rng: str) -> List[List]:
    return ws.get(rng, value_render_option="UNFORMATTED_VALUE") or []


def _pad(rows: List[List], width: int) -> List[List]:
    return [list(r[:width]) + [""] * (width - len(r)) for r in rows]


def _put(ws, rows: List[List], width: int, dry: bool) -> None:
    """Write rows at A1 and blank whatever a longer, earlier copy left below."""
    if dry:
        return
    need = len(rows) + 50
    if ws.row_count < need:
        ws.add_rows(need - ws.row_count)
    if ws.col_count < width:
        ws.add_cols(width - ws.col_count)
    ws.update(range_name="A1", values=rows, value_input_option="RAW")
    if ws.row_count > len(rows):
        ws.batch_clear(["A%d:%s%d" % (len(rows) + 1, _col(width), ws.row_count)])


def date_format_request(sheet_id: int, n_rows: int) -> dict:
    """The hub copy's Week Ending / Date Posted / Closed Date as dates, rows
    2..n_rows. Values are written RAW, so a cell with no date format SHOWS the
    serial, and whoever reads the copy as text (billing_holds.ads_on_accounts,
    octo_report) loses the row: 2026-12-03, four rows of the newest block.
    updateCells on purpose -- that day repeatCell (and gspread's ws.format)
    answered OK and left those cells unformatted."""
    day = {"userEnteredFormat": {"numberFormat": {"type": "DATE", "pattern": "m/d/yyyy"}}}
    stamp = {"userEnteredFormat": {"numberFormat": {"type": "DATE_TIME", "pattern": "m/d/yyyy h:mm am/pm"}}}
    return {"updateCells": {
        "range": {"sheetId": sheet_id, "startRowIndex": 1, "endRowIndex": max(2, n_rows),
                  "startColumnIndex": 0, "endColumnIndex": 3},
        "rows": [{"values": [day, stamp, stamp]} for _ in range(max(1, n_rows - 1))],
        "fields": "userEnteredFormat.numberFormat"}}


def _date_formats(book, ws, n_rows: int) -> None:
    try:
        book.batch_update({"requests": [date_format_request(ws.id, n_rows)]})
    except Exception as e:  # noqa: BLE001 -- the values went; the readers also take serials
        _log("tracker: date formats not set on the hub copy (%s)" % type(e).__name__)


def carlos_rows(col_a: List[List], block: List[List], first_row: int) -> List[List]:
    """Carlos's rows out of a block of 'Ad Sales Data' that starts at sheet
    row `first_row`, private columns blanked."""
    out = []
    for i, r in enumerate(block):
        if (col_a[first_row - 1 + i] or [""])[0] != MANAGER:
            continue
        r = _pad([r], DATA_COLS)[0]
        for c in BLANK_COLS:
            r[c] = ""
        out.append(r)
    return out


def tracker_settled(rows: List[List]) -> bool:
    """False while the tracker's computed columns are still loading or in
    error -- its pull / cost formulas read the live imports, and a copy taken
    mid-load would put "Loading..." on the hub. (A..I are typed, not computed.)"""
    for r in rows[1:]:
        for v in r[9:TRACKER_COLS]:
            if isinstance(v, str) and (v.startswith("#") or v.startswith("Loading")):
                return False
    return True


def tracker_ok(rows: List[List]) -> bool:
    if len(rows) < TRACKER_MIN_ROWS + 1:
        return False
    head = [str(x).strip() for x in (rows[0] + [""] * 6)[:6]]
    return head == TRACKER_HEAD and sum(1 for r in rows[1:] if len(r) > 5 and str(r[5]).strip()) >= TRACKER_MIN_ROWS


def feed_print(rows: List[List]) -> List[Tuple[str, ...]]:
    """What the board shows of each row, as text, so a number that came through
    an import (83.0) and one read off the hub (83) compare equal. Trailing
    empty rows do not count."""
    out = []
    for r in rows:
        r = list(r) + [""] * (max(FEED_COLS) + 1)
        cells = []
        for c in FEED_COLS:
            v = r[c]
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                v = "%g" % v
            cells.append(str(v).strip())
        out.append(tuple(cells))
    while out and not any(out[-1]):
        out.pop()
    return out


def next_ranges(formula: str) -> str:
    """The feed formula with its three hub ranges moved to the next set in
    FEED_RANGES, or "" when the formula is not the shape this knows (then
    nothing is written)."""
    mark = "'%s'!%%s\"" % DATA_TAB
    for i, cur in enumerate(FEED_RANGES):
        if all(formula.count(mark % x) == 1 for x in cur):
            new = formula
            for old_rng, new_rng in zip(cur, FEED_RANGES[(i + 1) % len(FEED_RANGES)]):
                new = new.replace(mark % old_rng, mark % new_rng)
            return new
    return ""


def strike(strikes: int, same: bool) -> Tuple[int, bool]:
    """(strikes to remember, re-fetch now?). One pass that differs is normal:
    the hub was written a moment ago and the import has not caught up."""
    if same:
        return 0, False
    strikes += 1
    return (0, True) if strikes >= FEED_STRIKES else (strikes, False)


def _feed_watch(van, copied: List[List], dry: bool) -> None:
    """Is the board's live tab showing what the hub holds? `copied` is what
    this pass just put in the '(sync)' copy. Never raises: the tracker's copy
    back to the hub comes after this."""
    try:
        ws = van.worksheet(DATA_TAB)
        live = feed_print(_get(ws, "A1:K"))
        try:
            strikes = int(json.loads(FEED_STATE.read_text()).get("strikes", 0))
        except Exception:  # noqa: BLE001 -- no file yet
            strikes = 0
        strikes, refetch = strike(strikes, live == feed_print(copied))
        if refetch:
            old = (ws.get("A1", value_render_option="FORMULA") or [[""]])[0][0]
            new = next_ranges(str(old))
            if not new:
                _log("feed: the live tab trails the hub, and its formula is not one I know -- left alone")
            elif dry:
                _log("feed: the live tab trails the hub -- would re-fetch the import (dry run)")
            else:
                ws.update(range_name="A1", values=[[new]], value_input_option="USER_ENTERED")
                _log("feed: the live tab trailed the hub %d passes in a row -- import re-fetched" % FEED_STRIKES)
        elif strikes:
            _log("feed: the live tab differs from the hub (pass %d of %d before a re-fetch)" % (strikes, FEED_STRIKES))
        elif dry:
            _log("feed: the live tab matches the hub (%d rows) (dry run)" % len(live))
        if not dry:
            FEED_STATE.parent.mkdir(parents=True, exist_ok=True)
            FEED_STATE.write_text(json.dumps({"strikes": strikes}))
    except Exception as e:  # noqa: BLE001
        _log("feed: watch skipped (%s)" % str(e).split("\n")[0][:120])


def run(dry: bool = False, home: str = "") -> int:
    from automations.recruiting_report.fill import open_by_key
    hub, van = open_by_key(HUB_ID), open_by_key(BOOK_ID)
    # --- hub -> Vantura: the board's feed
    src = hub.worksheet(DATA_TAB)
    col_a = _get(src, "A1:A")
    mine = [i + 1 for i, r in enumerate(col_a) if r and r[0] == MANAGER]
    if not mine:        # a bad read of the hub must not stop the tracker going back
        _log("no %s rows on the hub's '%s' -- leaving Vantura's copy alone" % (MANAGER, DATA_TAB))
    if mine:
        lo, hi = min(mine), max(mine)
        head = _pad(_get(src, "A1:%s1" % _col(DATA_COLS)), DATA_COLS)
        for c in BLANK_COLS:
            head[0][c] = ""
        rows = head + carlos_rows(col_a, _get(src, "A%d:%s%d" % (lo, _col(DATA_COLS), hi)), lo)
        _put(van.worksheet(DATA_TAB + SYNC), rows, DATA_COLS, dry)
        _log("%s: %d rows -> Vantura copy%s" % (DATA_TAB, len(rows) - 1, " (dry run)" if dry else ""))
    for tab, rng, width in ((FUNNEL_TAB, "A1:P200", 16), (HOLDS_TAB, "A1:D80", 4)):
        got = _pad(_get(hub.worksheet(tab), rng), width)
        if len(got) < 2:
            _log("%s: the hub's tab read empty -- leaving Vantura's copy alone" % tab)
            continue
        _put(van.worksheet(tab + SYNC), got, width, dry)
        _log("%s: %d rows -> Vantura copy%s" % (tab, len(got) - 1, " (dry run)" if dry else ""))
    if not dry and mine:
        ws = van.worksheet(DATA_TAB + SYNC)
        if ws.col_count < DATA_COLS + 2:
            ws.add_cols(DATA_COLS + 2 - ws.col_count)
        ws.update(range_name=STAMP_CELL, value_input_option="USER_ENTERED",
                  values=[[dt.datetime.now().strftime("%m/%d/%Y %H:%M")]])
    if mine:
        _feed_watch(van, rows, dry)
    # --- Vantura -> hub: his tracker, once it lives in Vantura
    home = home or tracker_home(van)
    if home != "vantura":
        _log("tracker: still lives in the hub -- nothing copied back")
        return 0
    t = _get(van.worksheet(TRACKER_TAB), "A1:%s400" % _col(TRACKER_COLS))
    if not tracker_ok(t):
        _log("tracker: Vantura's tab read empty or mis-shaped (%d rows) -- hub copy left as it was" % len(t))
        return 3
    if not tracker_settled(t):
        # the typed columns are what since_live / billing_holds read: send those,
        # and leave the hub's computed columns as the last good copy left them
        if not dry:
            hw = hub.worksheet(TRACKER_TAB)
            hw.update(range_name="A1", values=[r[:9] for r in _pad(t, 9)], value_input_option="RAW")
            _date_formats(hub, hw, len(t))
        _log("tracker: %d rows -> hub, columns A-I only (computed columns still loading)%s" % (
            len(t) - 1, " (dry run)" if dry else ""))
        return 0
    hw = hub.worksheet(TRACKER_TAB)
    _put(hw, _pad(t, TRACKER_COLS), TRACKER_COLS, dry)
    if not dry:
        _date_formats(hub, hw, len(t))
    _log("tracker: %d rows -> hub%s" % (len(t) - 1, " (dry run)" if dry else ""))
    return 0


def tracker_home(van) -> str:
    """'vantura' once the Vantura workbook's tracker tab says so in Q1 (a
    cell, not code, so the flip and an un-flip are one edit and no deploy)."""
    try:
        return str((van.worksheet(TRACKER_TAB).get("Q1") or [[""]])[0][0]).strip().lower().replace("home: ", "")
    except Exception:  # noqa: BLE001 -- no tab yet
        return ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    try:
        return run(a.dry_run)
    except Exception as e:  # noqa: BLE001 -- a Google hiccup: the next pass is minutes away
        _log("mirror pass failed: %s" % str(e).split("\n")[0][:160])
        return 1


if __name__ == "__main__":
    sys.exit(main())
