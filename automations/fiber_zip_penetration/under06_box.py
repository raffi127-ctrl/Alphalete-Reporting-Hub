"""The running 'zips under 0.6%' box on Raf's Line Up, under his zip table.

Eve 2026-12-13: an ongoing box on the Line Up itself, looking like the Focus
Report's Due Diligence box, newest day on the LEFT so it reads where we stand
today at a glance (Raf's Loom drew it in that same spot).

    X                          Y          Z          AA ...
    Date                     | Sun 12/13 | Sat 12/12 | Fri 12/11 ...   (2 rows, merged)
    Amount of Zip Codes ...  | 34        | 34        | 34

Today sits in the Zip Code column on purpose: Z:AE and AG:AL are groups people
fold, and today must never fold away. Every value is rebuilt from the Zip Code
Tracker tab each run. The new week's Line Up is made by hand, usually on Sunday
and without this box (Eve 2026-12-13): the next 4am run puts it there with every
day since 11/30, and the week that ended keeps its own as it was. The box finds itself by its label; new, it goes 2 blank rows under the
Total row. It never writes over a cell somebody else filled.
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from automations.fiber_zip_penetration import core, feed
from automations.fiber_zip_penetration.core import a1, norm

# The box on the live Line Up. Eve saw it on a copy first, 2026-12-13.
ENABLED = True

CORNER = "Date"           # not "Zip Code Tracker": that's the tab (Eve)
LABEL = "Amount of Zip Codes under 0.6%"
MAX_DAYS = 60             # the tracker tab keeps everything
LIGHT = {"red": 0.635, "green": 0.769, "blue": 0.788}    # #a2c4c9
TODAY = {"red": 0.816, "green": 0.878, "blue": 0.89}     # #d0e0e3
WHITE = {"red": 1, "green": 1, "blue": 1}


def place(values: List[List[str]]) -> Tuple[Optional[dict], str]:
    """({'row': top row, 'col': label column, 'new': bool}, why not)."""
    lay = core.layout(values)
    if not lay:
        return None, "no zip table"
    zc = lay["zip"]
    total = next((r for r in range(lay["header_row"] + 1, len(values))
                  if zc < len(values[r]) and norm(values[r][zc]) == "total"), None)
    if total is None or zc < 1:
        return None, "no Total row under the zips"
    col = zc - 1
    for r in range(total + 1, len(values)):
        if col < len(values[r]) and norm(values[r][col]) == norm(LABEL):
            if r - 2 <= total:
                return None, "the zip table grew into the box"
            return {"row": r - 2, "col": col, "new": False}, ""
    return {"row": total + 3, "col": col, "new": True}, ""


def grid(days) -> List[List[object]]:
    """days = under06.days_under(...), oldest first -> 3 rows, newest first."""
    shown = list(reversed(days))[:MAX_DAYS]
    # No band over the dates: Eve took it off on the copy, 2026-12-13.
    return [[CORNER] + [feed._day(d) for d, _ in shown],
            [""] * (len(shown) + 1),
            [LABEL] + [len(z) for _, z in shown]]


def blocked(values: List[List[str]], spot: dict, width: int) -> List[str]:
    """Cells in the way that aren't the box's own (yesterday's box is as wide
    as its row of dates; it grows one day to the right every day)."""
    first = spot["col"]
    if not spot["new"]:
        dates = values[spot["row"]]
        first += 1
        while first < len(dates) and str(dates[first]).strip():
            first += 1
    return [a1(r, c) for r in range(spot["row"], min(spot["row"] + 3, len(values)))
            for c in range(first, min(spot["col"] + width, len(values[r])))
            if str(values[r][c]).strip()]


def requests(sheet_id: int, spot: dict, width: int) -> List[dict]:
    r0, c0 = spot["row"], spot["col"]

    def rng(r1, r2, c1, c2):
        return {"sheetId": sheet_id, "startRowIndex": r0 + r1, "endRowIndex": r0 + r2,
                "startColumnIndex": c0 + c1, "endColumnIndex": c0 + c2}

    def paint(where, color, size=14, number=None):
        fmt = {"backgroundColor": color, "horizontalAlignment": "CENTER",
               "verticalAlignment": "MIDDLE", "wrapStrategy": "WRAP",
               "textFormat": {"fontFamily": "Arial", "fontSize": size, "bold": True,
                              "italic": False,
                              "foregroundColor": {"red": 0, "green": 0, "blue": 0}}}
        if number:
            fmt["numberFormat"] = {"type": "NUMBER", "pattern": number}
        return {"repeatCell": {"range": where, "cell": {"userEnteredFormat": fmt},
                               "fields": "userEnteredFormat(%s)" % ",".join(fmt)}}

    line = {"style": "SOLID", "color": {"red": 0, "green": 0, "blue": 0}}
    out = [{"unmergeCells": {"range": rng(0, 3, 0, width)}},
           {"mergeCells": {"range": rng(0, 2, 0, width), "mergeType": "MERGE_COLUMNS"}}]
    return out + [
        paint(rng(0, 2, 0, width), LIGHT),
        paint(rng(2, 3, 0, 1), WHITE), paint(rng(2, 3, 1, width), WHITE, 18, "0"),
        paint(rng(2, 3, 1, 2), TODAY, 18, "0"),
        {"updateBorders": dict({"range": rng(0, 3, 0, width)},
                               **{k: line for k in ("top", "bottom", "left", "right",
                                                    "innerHorizontal", "innerVertical")})},
    ] + [{"updateDimensionProperties": {
            "range": {"sheetId": sheet_id, "dimension": "ROWS",
                      "startIndex": r0 + a, "endIndex": r0 + b},
            "properties": {"pixelSize": px}, "fields": "pixelSize"}}
        for a, b, px in ((0, 2, 28), (2, 3, 48))]


def write(ws, days, dry_run: bool = False) -> bool:
    values = ws.get_all_values()
    spot, why = place(values)
    if not spot or not days:
        print("      under-0.6%% box on '%s': not written (%s)" % (ws.title, why or "no days"))
        return False
    g = grid(days)
    width = len(g[0])
    hit = blocked(values, spot, width)
    if hit:
        print("      under-0.6%% box on '%s': not written, cells in use: %s" % (ws.title, hit[:10]))
        return False
    print("      under-0.6%% box on '%s': %s at %s, %d days, today %s%s"
          % (ws.title, "NEW" if spot["new"] else "updated", a1(spot["row"], spot["col"]),
             width - 1, g[2][1], " (dry run)" if dry_run else ""))
    if dry_run:
        return True
    if ws.col_count < spot["col"] + width:
        ws.add_cols(spot["col"] + width - ws.col_count)
    if ws.row_count < spot["row"] + 3:
        ws.add_rows(spot["row"] + 3 - ws.row_count)
    ws.spreadsheet.batch_update({"requests": requests(ws.id, spot, width)})
    # RAW: 'Sun 12/13' stays text, never a date.
    ws.spreadsheet.values_batch_update({"valueInputOption": "RAW", "data": [
        {"range": "'%s'!%s" % (ws.title.replace("'", "''"), a1(spot["row"], spot["col"])),
         "values": g}]})
    return True


def fill(today) -> bool:
    """This week's Line Up (and next week's, if made) from the tracker tab.
    Never raises: the zip numbers are already in."""
    if not ENABLED:
        return True
    try:
        from automations.fiber_zip_penetration import config, under06
        from automations.recruiting_report.fill import open_by_key
        o = next(t for t in config.TRACKERS if t["owner"] == under06.OWNER)
        sh = open_by_key(o["sheet"])
        days = under06.days_under(sh.worksheet(o["tab"]).get_all_values())
        return all([write(sh.worksheet(t), days) for t in
                    core.target_tabs([w.title for w in sh.worksheets()], today)])
    except Exception as e:  # noqa: BLE001
        print("      under-0.6%% box skipped: %s: %s" % (type(e).__name__, e))
        return False
