"""'6+ Days by Rep - <Captain> (ATT Fiber)' tabs, redrawn from the log.

ONE table (Eve 2026-12-23): the captainship, every owner's office total, and
their reps folded under the '+'. Each day is a block of five columns, newest on
the left:
    Sales | 6+ days | Rep | AT&T | No FAD
Sales = that person's New Internet sales in the window; the other four are a
percent of those sales, and 6+ days = Rep + AT&T + No FAD. Nobody types here.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import List, Optional

from automations.fiber_activation_rate.sheet import _title, short
from automations.nds_activation_rate import sheet as _nds
from automations.six_days_by_rep import run as _run

DAYS_SHOWN = 30
COLS = ("Sales", "6+ days", "Rep", "AT&T", "No FAD")
STEP = len(COLS)
FIRST = 2                       # day blocks start in column C
PAL = _nds.PALETTE["30-60"]
DATE_BAR = _nds._hex("#4A1F00")          # darker than the column names under it
# Reps alternate line by line, both in the owner row's orange family.
REP_BANDS = (_nds._hex("#FBD3A6"), _nds._hex("#FDEBD7"))
HEAD_ROWS = 4                   # title, note, dates, column names


def tab_name(team: str) -> str:
    return f"6+ Days by Rep - {short(team)} (ATT Fiber)"


def _cells(c) -> List:
    """c = [sales, rep, att, nofad] -> the five cells of one day."""
    if not c or not c[0]:
        return [""] * STEP
    n = c[0]
    return [n, (c[1] + c[2] + c[3]) / n, c[1] / n, c[2] / n, c[3] / n]


def render(team: str, grid, note: Optional[str] = None):
    """-> (rows, kinds, n_days); kinds = [(row number, kind, owner index)]."""
    vals = defaultdict(dict)        # (owner, rep) -> {day: [sales, rep, att, nofad]}
    for r in grid[1:]:
        if len(r) < 8 or r[1] != team:
            continue
        c = [int(x or 0) for x in r[4:8]]
        vals[(r[2], r[3])][r[0]] = c
        if r[3] == _run.TOTAL:
            avg = vals[("", "")]
            avg[r[0]] = [a + b for a, b in zip(avg.get(r[0], [0] * 4), c)]
    days = sorted(vals[("", "")], reverse=True)[:DAYS_SHOWN]
    newest = days[0]
    # Today's captainship only: an owner who moved shows under the new captain.
    owners = [o for (o, rep), per in vals.items()
              if rep == _run.TOTAL and newest in per]

    def line(key):
        return [x for d in days for x in _cells(vals[key].get(d))]

    def rank(key):                  # most "Rep" first, no sales last
        c = vals[key].get(newest) or [0] * 4
        return (not c[0], -(c[1] / c[0] if c[0] else 0), -c[0], key[0], key[1])

    if note is None:
        start, _ = _run.window(dt.date.fromisoformat(newest))
        note = (f"New Internet sales since {start.month}/{start.day}/{start:%y}, canceled "
                "left out. Rep = AT&T had an earlier day. AT&T = nothing sooner. "
                "No FAD = AT&T gave no date.")
    rows: List[List] = [
        [f"{short(team).upper()}'S CAPTAINSHIP - 6+ DAYS OUT BY REP"], [note],
        ["Status by", ""] + [x for d in days for x in [_nds._label(d)] + [""] * (STEP - 1)],
        ["Owner", "Rep name"] + list(COLS) * len(days),
        ["Captainship Total", ""] + line(("", ""))]
    kinds: List = [(1, "title", -1), (2, "note", -1), (3, "date", -1),
                   (4, "head", -1), (5, "avg", -1)]
    for i, key in enumerate(sorted(((o, _run.TOTAL) for o in owners), key=rank)):
        rows.append([_title(key[0]), "Office total"] + line(key))
        kinds.append((len(rows), "owner", i))
        for k in sorted((k for k in vals if k[0] == key[0] and k[1] != _run.TOTAL
                         and any(d in vals[k] for d in days)), key=rank):
            rows.append(["", "   " + _nds.tidy_name(k[1])] + line(k))
            kinds.append((len(rows), "rep", i))
    return rows, kinds, len(days)


def requests(sid: int, rows, kinds, n_days: int) -> List[dict]:
    """Everything that makes the tab readable, as Sheets requests."""
    width, last = FIRST + STEP * n_days, len(rows)
    thin = {"style": "SOLID", "color": _nds._hex("#9E9E9E")}
    edge = {"style": "SOLID_MEDIUM", "color": _nds._hex("#333333")}

    def rng(r0, r1, c0=0, c1=width):        # 1-based rows, 0-based columns
        return {"sheetId": sid, "startRowIndex": r0 - 1, "endRowIndex": r1,
                "startColumnIndex": c0, "endColumnIndex": c1}

    def fmt(r0, r1, c0=0, c1=width, **f):
        return {"repeatCell": {"range": rng(r0, r1, c0, c1),
                               "cell": {"userEnteredFormat": f},
                               "fields": "userEnteredFormat(" + ",".join(f) + ")"}}

    def text(bold=False, size=11, white=False):
        t = {"bold": bold, "fontSize": size}
        if white:
            t["foregroundColor"] = _nds.WHITE
        return t

    look = {"title": dict(textFormat=text(True, 14)),
            "note": dict(textFormat=text(size=10)),
            "date": dict(backgroundColor=DATE_BAR, textFormat=text(True, 11, True)),
            "head": dict(backgroundColor=PAL["header"], textFormat=text(True, 11, True)),
            "avg": dict(backgroundColor=PAL["avg"], textFormat=text(True, 12, True)),
            "owner": dict(backgroundColor=PAL["owner"], textFormat=text(True))}
    reqs = [
        {"updateSheetProperties": {"properties": {"sheetId": sid, "gridProperties": {
            "frozenColumnCount": FIRST, "frozenRowCount": HEAD_ROWS + 1,
            "rowGroupControlAfter": False}},
            "fields": "gridProperties(frozenColumnCount,frozenRowCount,rowGroupControlAfter)"}},
        fmt(3, last, FIRST, horizontalAlignment="CENTER"),
        fmt(HEAD_ROWS + 1, last, FIRST, numberFormat={"type": "PERCENT", "pattern": "0%"})]
    band = 0
    for r, kind, _i in kinds:
        band = band + 1 if kind == "rep" else 0     # every office starts the same
        f = look.get(kind) or dict(
            backgroundColor=REP_BANDS[(band - 1) % 2], textFormat=text())
        c1 = 1 if kind in ("title", "note") else width
        reqs.append(fmt(r, r, 0, c1, **f))
    reqs.append({"updateBorders": {"range": rng(3, last), "innerHorizontal": thin,
                                   "innerVertical": thin, "top": edge, "bottom": edge,
                                   "left": edge, "right": edge}})
    for r, kind, _i in kinds:
        if kind in ("head", "avg", "owner"):
            reqs.append({"updateBorders": {"range": rng(r, r), "top": edge, "bottom": edge}})
    # 'Status by' reads into the date beside it: a block is dated by the day the
    # numbers were taken, not the sale day (Eve's own edit, 2026-12-23).
    reqs += [{"mergeCells": {"range": rng(3, 3, 0, FIRST), "mergeType": "MERGE_ALL"}},
             fmt(3, 3, 0, FIRST, horizontalAlignment="RIGHT")]
    for d in range(n_days):
        c = FIRST + d * STEP
        reqs += [{"mergeCells": {"range": rng(3, 3, c, c + STEP), "mergeType": "MERGE_ALL"}},
                 fmt(HEAD_ROWS + 1, last, c, c + 1,
                     numberFormat={"type": "NUMBER", "pattern": "#,##0"}),
                 {"updateBorders": {"range": rng(3, last, c, c + STEP),
                                    "left": edge, "right": edge}},
                 {"repeatCell": {"range": rng(HEAD_ROWS + 1, last, c + 2, c + 3),
                                 "cell": {"userEnteredFormat": {"textFormat": {"bold": True}}},
                                 "fields": "userEnteredFormat.textFormat.bold"}}]
    for c0, c1, px in ((0, 1, 210), (1, 2, 230), (FIRST, width, 78)):
        reqs.append({"updateDimensionProperties": {"range": {
            "sheetId": sid, "dimension": "COLUMNS", "startIndex": c0, "endIndex": c1},
            "properties": {"pixelSize": px}, "fields": "pixelSize"}})
    # Reps fold under their owner; '+' opens one office.
    runs: List[list] = []
    for r, kind, i in kinds:
        if kind == "rep":
            if runs and runs[-1][2] == i:
                runs[-1][1] = r
            else:
                runs.append([r, r, i])
    groups = [{"sheetId": sid, "dimension": "ROWS", "startIndex": a - 1, "endIndex": b}
              for a, b, _i in runs]
    reqs += [{"addDimensionGroup": {"range": g}} for g in groups]
    reqs += [{"updateDimensionGroup": {"dimensionGroup": {
        "range": g, "depth": 1, "collapsed": True}, "fields": "collapsed"}} for g in groups]
    return reqs


def write_tab(book, title: str, rows, kinds, n_days: int, *, logfn=print) -> str:
    width = FIRST + STEP * n_days
    ws = _nds._ws(book, title, rows=len(rows) + 50, cols=width + 3)
    if ws.row_count < len(rows) + 5:
        ws.add_rows(len(rows) + 50 - ws.row_count)
    if ws.col_count < width + 1:
        ws.add_cols(width + 3 - ws.col_count)
    full = {"sheetId": ws.id, "startRowIndex": 0, "endRowIndex": ws.row_count,
            "startColumnIndex": 0, "endColumnIndex": ws.col_count}
    meta = book.fetch_sheet_metadata({"fields": "sheets(properties.sheetId,rowGroups)"})
    old = next((s.get("rowGroups", []) for s in meta["sheets"]
                if s["properties"]["sheetId"] == ws.id), [])
    book.batch_update({"requests": [
        {"deleteDimensionGroup": {"range": g["range"]}}
        for g in sorted(old, key=lambda g: -g.get("depth", 1))] + [
        {"unmergeCells": {"range": full}},
        {"updateCells": {"range": full, "fields": "userEnteredValue,userEnteredFormat"}}]})
    # RAW: dates stay the text they read as, numbers stay numbers.
    ws.update(values=[r + [""] * (width - len(r)) for r in rows], range_name="A1",
              value_input_option="RAW")
    book.batch_update({"requests": requests(ws.id, rows, kinds, n_days)})
    logfn(f"  tab '{title}': {len(rows)} row(s), {n_days} day(s)")
    return title


def draw(book, grid, log_ws=None, *, logfn=print) -> List[str]:
    body = [r for r in grid[1:] if len(r) > 3 and r[0]]
    newest = max(r[0] for r in body)
    done = []
    for team in sorted({r[1] for r in body if r[0] == newest}):
        done.append(write_tab(book, tab_name(team), *render(team, grid), logfn=logfn))
    if log_ws is not None:
        sid = log_ws.id
        book.batch_update({"requests": [
            {"updateSheetProperties": {"properties": {
                "sheetId": sid, "gridProperties": {"frozenRowCount": 1}},
                "fields": "gridProperties.frozenRowCount"}},
            {"repeatCell": {
                "range": {"sheetId": sid, "startRowIndex": 0, "endRowIndex": 1},
                "cell": {"userEnteredFormat": {
                    "backgroundColor": _nds._hex("#0B3D91"), "horizontalAlignment": "CENTER",
                    "textFormat": {"bold": True, "foregroundColor": _nds.WHITE}}},
                "fields": "userEnteredFormat(backgroundColor,horizontalAlignment,textFormat)"}},
            {"updateDimensionProperties": {
                "range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": 1, "endIndex": 4},
                "properties": {"pixelSize": 190}, "fields": "pixelSize"}}]})
    return done
