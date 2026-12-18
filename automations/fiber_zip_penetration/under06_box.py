"""The running 'zips under 0.6%' box on Raf's Line Up, under his zip table.

Eve 2026-12-13: an ongoing record on the Line Up itself, newest day on the LEFT
(Raf's Loom drew it in that same spot). First only the count per day; then the
same breakdown as the daily picture, so it isn't only seen on Slack:

    X            Y          Z          AA         AB ...
    City, State | Zip Code | Sun 12/13 | Sat 12/12 | ...     (2 rows, merged)
    Amount of Zip Codes    | 34        | 34        | ...
    Dallas, TX  | 75243    | 0.61%     | 0.61%     | ...     red / yellow / green

Colors and order are the picture's (under06.py). A zip is listed if it was under
0.66% or close (0.66-0.69%) on ANY of the days, so none drops off the record.

Every value is rebuilt from the Zip Code Tracker tab each run. The new week's
Line Up is made by hand, usually on Sunday and without this box: the next 4am
run puts it there with every day since 11/30, and the week that ended keeps its
own as it was. The box finds itself by its label; new, it goes 2 blank rows
under the Total row. It never writes over a cell somebody else filled.
"""
from __future__ import annotations

import re
from typing import List, Optional, Tuple

from automations.fiber_zip_penetration import core, feed, under06
from automations.fiber_zip_penetration.core import a1, norm

# The box on the live Line Up. Eve saw it on a copy first, 2026-12-13.
ENABLED = True

LABEL = "Amount of Zip Codes under " + under06.LIMIT_TEXT
# The box is found by its label whatever the % on it: the limit moved once
# (0.6 -> 0.66, Raf 2026-12-18) and the box already there has to be updated.
LABEL_RE = re.compile(r"^amount of zip codes under [\d.]+ ?%$", re.I)
MAX_DAYS = 60             # the tracker tab keeps everything
TOP = 3                   # header (2 merged rows) + the count row
DAY = re.compile(r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun) \d{1,2}/\d{1,2}$")   # feed._day


def place(values: List[List[str]]) -> Tuple[Optional[dict], str]:
    """({'row', 'col', 'new', 'rows', 'width'}, why not). rows / width = how far
    the box already on the tab reaches."""
    lay = core.layout(values)
    if not lay:
        return None, "no zip table"
    zc = lay["zip"]

    def cell(r: int, c: int) -> str:
        return str(values[r][c]).strip() if r < len(values) and c < len(values[r]) else ""

    total = next((r for r in range(lay["header_row"] + 1, len(values))
                  if norm(cell(r, zc)) == "total"), None)
    if total is None or zc < 1:
        return None, "no Total row under the zips"
    col = zc - 1
    for r in range(total + 1, len(values)):
        if LABEL_RE.match(" ".join(cell(r, col).split())):
            top = r - 2
            if top <= total:
                return None, "the zip table grew into the box"
            width, rows = 1, TOP
            while cell(top, col + width):
                width += 1
            # A column inserted in the zip table above cuts the box in two
            # (12/17: Raf's 0.6% columns). Its days go on after the gap.
            for c in range(col + width, len(values[top])):
                if DAY.match(cell(top, c)):
                    width = c - col + 1
            while len(cell(top + rows, zc)) == 5 and cell(top + rows, zc).isdigit():
                rows += 1
            return {"row": top, "col": col, "new": False, "rows": rows, "width": width}, ""
    return {"row": total + 3, "col": col, "new": True, "rows": 0, "width": 0}, ""


def blocked(values: List[List[str]], spot: dict, rows: int, width: int) -> List[str]:
    """Cells in the way that aren't the box's own. A column without a header
    (inserted through the box) isn't its own: a note typed there is kept."""
    r0, c0 = spot["row"], spot["col"]
    head = values[r0] if r0 < len(values) else []

    def own(r: int, c: int) -> bool:
        return (r < r0 + spot["rows"] and c < c0 + spot["width"]
                and c < len(head) and bool(str(head[c]).strip()))

    return [a1(r, c) for r in range(r0, min(r0 + max(rows, spot["rows"]), len(values)))
            for c in range(c0, min(c0 + max(width, spot["width"]), len(values[r])))
            if str(values[r][c]).strip() and not own(r, c)]


def _rgb(hexa: str) -> dict:
    return {k: int(hexa[i:i + 2], 16) / 255.0 for k, i in (("red", 1), ("green", 3), ("blue", 5))}


def _cell(value, fill: str, size: int, pattern: str = "") -> dict:
    line = {"style": "SOLID", "color": _rgb("#000000")}
    fmt = {"backgroundColor": _rgb(fill), "horizontalAlignment": "CENTER",
           "verticalAlignment": "MIDDLE", "wrapStrategy": "WRAP",
           "borders": {k: line for k in ("top", "bottom", "left", "right")},
           "textFormat": {"fontFamily": "Arial", "fontSize": size, "bold": True,
                          "italic": False, "foregroundColor": _rgb("#000000")}}
    if pattern:
        fmt["numberFormat"] = {"type": "PERCENT" if "%" in pattern else "NUMBER",
                               "pattern": pattern}
    out = {"userEnteredFormat": fmt}
    if value not in (None, ""):
        out["userEnteredValue"] = ({"stringValue": value} if isinstance(value, str)
                                   else {"numberValue": value})
    return out


def grid(wk: dict) -> List[List[dict]]:
    """wk = under06.week(..., record=True) -> the box's cells, value and look.
    Dates are text ('Sun 12/13'), zips are numbers like on his table."""
    U, days = under06, wk["days"]
    out = [[_cell(t, U.HEAD, 14) for t in
            ["City, State", "Zip Code"] + [feed._day(d) for d, _ in days]],
           [_cell("", U.HEAD, 14) for _ in range(len(days) + 2)],
           [_cell(LABEL, U.COUNT, 14), _cell("", U.COUNT, 14)]
           + [_cell(n, U.COUNT, 18, "0") for _, n in days]]
    for city, z, cells in wk["rows"]:
        out.append([_cell(city, "#FFFFFF", 14), _cell(int(z), "#FFFFFF", 14, "00000")]
                   + [_cell(None if p is None else round(p, 4), U.color(p, under), 14, "0.00%")
                      for p, under in cells])
    return out


def requests(sheet_id: int, spot: dict, g: List[List[dict]]) -> List[dict]:
    r0, c0, rows, width = spot["row"], spot["col"], len(g), len(g[0])

    def rng(r1, r2, c1, c2):
        return {"sheetId": sheet_id, "startRowIndex": r0 + r1, "endRowIndex": r0 + r2,
                "startColumnIndex": c0 + c1, "endColumnIndex": c0 + c2}

    def height(r1, r2, px):
        return {"updateDimensionProperties": {
            "range": {"sheetId": sheet_id, "dimension": "ROWS",
                      "startIndex": r0 + r1, "endIndex": r0 + r2},
            "properties": {"pixelSize": px}, "fields": "pixelSize"}}

    out = []
    if not spot["new"]:       # yesterday's box goes first: it may have been longer
        old = rng(0, spot["rows"], 0, spot["width"])
        out += [{"unmergeCells": {"range": old}},
                {"updateCells": {"range": old, "fields": "userEnteredValue,userEnteredFormat"}}]
    return out + [
        {"updateCells": {"range": rng(0, rows, 0, width), "rows": [{"values": r} for r in g],
                         "fields": "userEnteredValue,userEnteredFormat"}},
        {"mergeCells": {"range": rng(0, 2, 0, width), "mergeType": "MERGE_COLUMNS"}},
        {"mergeCells": {"range": rng(2, 3, 0, 2), "mergeType": "MERGE_ALL"}},
        height(0, 2, 28), height(2, 3, 48)]


def write(ws, tracker_values: List[List[str]], dry_run: bool = False) -> bool:
    values = ws.get_all_values()
    spot, why = place(values)
    wk = under06.week(tracker_values, MAX_DAYS, record=True)
    if not spot or not wk:
        print("      under-0.6%% box on '%s': not written (%s)" % (ws.title, why or "no days"))
        return False
    g = grid(wk)
    hit = blocked(values, spot, len(g), len(g[0]))
    if hit:
        print("      under-0.6%% box on '%s': not written, cells in use: %s" % (ws.title, hit[:10]))
        return False
    print("      under-0.6%% box on '%s': %s at %s, %d days, %d zips, today %d%s"
          % (ws.title, "NEW" if spot["new"] else "updated", a1(spot["row"], spot["col"]),
             len(wk["days"]), len(wk["rows"]), wk["days"][0][1], " (dry run)" if dry_run else ""))
    if dry_run:
        return True
    if ws.col_count < spot["col"] + len(g[0]):
        ws.add_cols(spot["col"] + len(g[0]) - ws.col_count)
    if ws.row_count < spot["row"] + len(g):
        ws.add_rows(spot["row"] + len(g) - ws.row_count)
    ws.spreadsheet.batch_update({"requests": requests(ws.id, spot, g)})
    return True


def fill(today) -> bool:
    """This week's Line Up (and next week's, if made) from the tracker tab.
    Never raises: the zip numbers are already in."""
    if not ENABLED:
        return True
    try:
        from automations.fiber_zip_penetration import config
        from automations.recruiting_report.fill import open_by_key
        o = next(t for t in config.TRACKERS if t["owner"] == under06.OWNER)
        sh = open_by_key(o["sheet"])
        values = sh.worksheet(o["tab"]).get_all_values()
        return all([write(sh.worksheet(t), values) for t in
                    core.target_tabs([w.title for w in sh.worksheets()], today)])
    except Exception as e:  # noqa: BLE001
        print("      under-0.6%% box skipped: %s: %s" % (type(e).__name__, e))
        return False
