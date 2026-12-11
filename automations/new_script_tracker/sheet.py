"""The live sheet (Megan 2026-12-11: "we should make a live sheet to show
ongoing"): one tab per tracked person, one row per day since the start date,
plus a chart that grows with the rows. Rewritten in full each evening from the
ARS web, so a 2nd round marked late fixes its day the next evening.

Only this tracker's own spreadsheet (config.json 'sheet_id') is ever written,
and inside it only the person's tab: rows 5+ (values, no formulas) and the
'Updated' line. Owned by alphaletereporting@ -- the Sheets identity of this
Mac and of Lucy 3, which runs the 7 PM pass.
"""
from __future__ import annotations

import datetime as dt
from typing import List, Optional

HEAD = ["Date", "2nd Rounds Booked", "Showed", "Not Marked Yet", "Show % (Day)",
        "Show % (Since Start)", "Goal", "Before Script", "1st Rounds", "Booked To 2nd Round"]
HEADER_ROW = 4                       # 1-based; data starts on the next row
LAST_ROW = 400
FONT = "Georgia"                     # house report look: Georgia, bold headers, centered


def day_label(d: dt.date) -> str:
    return f"{d:%a} {d.month}/{d.day}"


def table(rows: List[dict], goal: Optional[float], before: Optional[float]) -> List[list]:
    out = []
    for r in rows:
        out.append([day_label(r["day"]), r["booked"], r["showed"], r["unmarked"],
                    "" if r["pct"] is None else round(r["pct"], 4),
                    "" if r["since"] is None else round(r["since"], 4),
                    "" if goal is None else goal, "" if before is None else before,
                    r["firsts"], r["firsts_booked"]])
    return out


def _rgb(hex_: str) -> dict:
    h = hex_.lstrip("#")
    return {"red": int(h[0:2], 16) / 255, "green": int(h[2:4], 16) / 255, "blue": int(h[4:6], 16) / 255}


def _setup_requests(sid: int) -> list:
    """Formatting + the chart, sent once when the tab is created."""
    rng = lambda r0, r1, c0, c1: {"sheetId": sid, "startRowIndex": r0, "endRowIndex": r1,
                                  "startColumnIndex": c0, "endColumnIndex": c1}
    h0 = HEADER_ROW - 1
    reqs = [
        {"repeatCell": {"range": rng(0, LAST_ROW, 0, len(HEAD)),
                        "cell": {"userEnteredFormat": {"textFormat": {"fontFamily": FONT, "fontSize": 12},
                                                       "horizontalAlignment": "CENTER"}},
                        "fields": "userEnteredFormat(textFormat,horizontalAlignment)"}},
        {"repeatCell": {"range": rng(0, 1, 0, 1),
                        "cell": {"userEnteredFormat": {"textFormat": {"fontFamily": FONT, "fontSize": 16, "bold": True},
                                                       "horizontalAlignment": "LEFT"}},
                        "fields": "userEnteredFormat(textFormat,horizontalAlignment)"}},
        {"repeatCell": {"range": rng(1, 2, 0, 1),
                        "cell": {"userEnteredFormat": {"textFormat": {"fontFamily": FONT, "fontSize": 11,
                                                                      "foregroundColor": _rgb("#666666")},
                                                       "horizontalAlignment": "LEFT"}},
                        "fields": "userEnteredFormat(textFormat,horizontalAlignment)"}},
        {"repeatCell": {"range": rng(h0, h0 + 1, 0, len(HEAD)),
                        "cell": {"userEnteredFormat": {
                            "textFormat": {"fontFamily": FONT, "fontSize": 12, "bold": True,
                                           "foregroundColor": _rgb("#FFFFFF")},
                            "backgroundColor": _rgb("#1F3A5F"), "wrapStrategy": "WRAP",
                            "verticalAlignment": "MIDDLE", "horizontalAlignment": "CENTER"}},
                        "fields": "userEnteredFormat(textFormat,backgroundColor,wrapStrategy,verticalAlignment,horizontalAlignment)"}},
        {"repeatCell": {"range": rng(h0 + 1, LAST_ROW, 4, 8),
                        "cell": {"userEnteredFormat": {"numberFormat": {"type": "PERCENT", "pattern": "0%"}}},
                        "fields": "userEnteredFormat.numberFormat"}},
        {"repeatCell": {"range": rng(h0 + 1, LAST_ROW, 0, 1),
                        "cell": {"userEnteredFormat": {"textFormat": {"fontFamily": FONT, "fontSize": 12, "bold": True}}},
                        "fields": "userEnteredFormat.textFormat"}},
        {"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "COLUMNS",
                                                 "startIndex": 0, "endIndex": len(HEAD)},
                                       "properties": {"pixelSize": 125}, "fields": "pixelSize"}},
        {"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "ROWS",
                                                 "startIndex": h0, "endIndex": h0 + 1},
                                       "properties": {"pixelSize": 48}, "fields": "pixelSize"}},
        {"updateSheetProperties": {"properties": {"sheetId": sid, "gridProperties": {"frozenRowCount": HEADER_ROW}},
                                   "fields": "gridProperties.frozenRowCount"}},
        # Day % green at/over the goal, red under before-the-script (same as the DM's bars).
        {"addConditionalFormatRule": {"index": 0, "rule": {
            "ranges": [rng(h0 + 1, LAST_ROW, 4, 5)],
            "booleanRule": {"condition": {"type": "CUSTOM_FORMULA",
                                          "values": [{"userEnteredValue": "=AND(ISNUMBER($E5),ROUND($E5*100)>=ROUND($G5*100))"}]},
                            "format": {"backgroundColor": _rgb("#B7E1CD")}}}}},
        {"addConditionalFormatRule": {"index": 1, "rule": {
            "ranges": [rng(h0 + 1, LAST_ROW, 4, 5)],
            "booleanRule": {"condition": {"type": "CUSTOM_FORMULA",
                                          "values": [{"userEnteredValue": "=AND(ISNUMBER($E5),ROUND($E5*100)<ROUND($H5*100))"}]},
                            "format": {"backgroundColor": _rgb("#F4C7C3")}}}}},
        {"addConditionalFormatRule": {"index": 2, "rule": {
            "ranges": [rng(h0 + 1, LAST_ROW, 4, 5)],
            "booleanRule": {"condition": {"type": "CUSTOM_FORMULA",
                                          "values": [{"userEnteredValue": "=ISNUMBER($E5)"}]},
                            "format": {"backgroundColor": _rgb("#FCE5CD")}}}}},
    ]
    src = lambda c: {"sourceRange": {"sources": [rng(h0, LAST_ROW, c, c + 1)]}}
    series = [
        {"series": src(4), "targetAxis": "LEFT_AXIS", "type": "COLUMN", "color": _rgb("#6AA84F")},
        {"series": src(5), "targetAxis": "LEFT_AXIS", "type": "LINE", "color": _rgb("#1F3A5F"), "lineStyle": {"width": 3}},
        {"series": src(6), "targetAxis": "LEFT_AXIS", "type": "LINE", "color": _rgb("#2E7D32"),
         "lineStyle": {"width": 2, "type": "MEDIUM_DASHED"}},
        {"series": src(7), "targetAxis": "LEFT_AXIS", "type": "LINE", "color": _rgb("#8A8A8A"),
         "lineStyle": {"width": 2, "type": "MEDIUM_DASHED"}},
    ]
    reqs.append({"addChart": {"chart": {
        "spec": {"title": "2nd Round Show-Up by Day",
                 "fontName": FONT,
                 "basicChart": {"chartType": "COMBO", "legendPosition": "BOTTOM_LEGEND", "headerCount": 1,
                                "axis": [{"position": "LEFT_AXIS", "title": "Show %",
                                          "viewWindowOptions": {"viewWindowMin": 0, "viewWindowMax": 1,
                                                                "viewWindowMode": "EXPLICIT"}}],
                                "domains": [{"domain": src(0)}],
                                "series": series}},
        "position": {"overlayPosition": {"anchorCell": {"sheetId": sid, "rowIndex": 1, "columnIndex": len(HEAD) + 1},
                                         "widthPixels": 900, "heightPixels": 460}}}}})
    return reqs


def sync(sheet_id: str, person: dict, rows: List[dict], goal: Optional[float],
         before: Optional[float], updated: dt.datetime, logfn=print) -> str:
    """Write the person's tab. Creates (and formats, and charts) it the first
    time. Returns the tab's URL."""
    from automations.recruiting_report import fill
    sh = fill.open_by_key(sheet_id)
    title = person["name"]
    # The tab list read fresh (worksheets() fetches), not a cached handle's.
    ws = next((w for w in sh.worksheets() if w.title.strip().lower() == title.strip().lower()), None)
    new = ws is None
    if new:
        ws = sh.add_worksheet(title=title, rows=LAST_ROW, cols=len(HEAD) + 12)
        new = True
        logfn(f"    sheet: created tab '{title}'")
    start = dt.date.fromisoformat(person["start"])
    g = "" if goal is None else f"{round(goal * 100)}%"
    b = "" if before is None else f"{round(before * 100)}%"
    top = [[f"{title} · New 1st Round Script"],
           [f"Counting her 1st rounds from {day_label(start)} · Goal {g} · Before the script {b} · "
            f"Updated {updated:%m/%d %I:%M %p} CT · Source: Camila's ARS web, tab Interviews"],
           [""], [*HEAD]]
    body = table(rows, goal, before)
    ws.batch_clear([f"A{HEADER_ROW + 1}:J{LAST_ROW}"])
    ws.update(values=top, range_name=f"A1:J{HEADER_ROW}", value_input_option="RAW")
    if body:
        ws.update(values=body, range_name=f"A{HEADER_ROW + 1}:J{HEADER_ROW + len(body)}",
                  value_input_option="RAW")
    if new:
        sh.batch_update({"requests": _setup_requests(ws.id)})
        logfn("    sheet: formatted + chart added")
    logfn(f"    sheet: {len(body)} day row(s) written")
    return f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit#gid={ws.id}"
