"""'NDS Activation by WE' -- a LIVE tab beside the NDS Order Log.

Carlos 2026-11-29: "make a tab next to the NDS order log where I want to see
the activation by week-ending report. I want a rolling one for every week
ending since we've been on NDS, with the most recent week ending to the far
left. I want it color-coded ... the total amount of lines that we have sold,
how many have activated, activation %, how many are not active, how many are
pending [not cancelled, not disconnected, not marked 'Not saveable'], how
many are canceled, how many are disconnected ... it should update in real
time if a line gets switched over to not savable."

So the tab is FORMULAS over the NDS Order Log, not numbers written by Lucy:
every cell recounts the moment a status, a date or "Being worked on" changes
on the order log (by hand or by the morning rewrite). Lucy only lays the
formulas down -- once here, and again after every order-log rewrite so they
always point at the columns by their CURRENT letters (resolved from
order_log_tab.HEADERS, never typed in).

One column per Week Ending (the order log's Week Ending: the Sunday closing
the order's Mon-Sun week), newest at the left, plus an "All NDS" column.
Each order-log row is one LINE. Per line:
  * Activated     -- has an Activation Date, or its Line Status is Active.
                     A line that activated and later disconnected still
                     counts (the NDS activation boards' rule).
  * Disconnected  -- Line Status says Disconnected.
  * Cancelled     -- never activated and Line Status says Cancelled/Canceled
                     or Returned (a returned phone is a cancel).
  * Not saveable  -- never activated, not cancelled/disconnected, and
                     "Being worked on" = Not saveable.
  * Pending       -- everything else that never activated.
  * Delivered new phone / Delivered BYOD -- the Pending lines delivered
                     (Line Status Delivered, a Delivered date, or Shipping
                     Status "Delivered ..."), split by whether the line is a
                     BYOD (Carlos 2026-11-29).
  * Shipped       -- the Pending lines not delivered yet but on their way:
                     Line Status Shipped, or Shipping Status In transit /
                     Held for pickup / Delayed / Out for delivery.
  * Not yet shipped -- (was "Not delivered" until Carlos 2026-11-29: "one
                     line needs to be 'not yet shipped' one line should be
                     'shipped'") the Pending lines not delivered AND not
                     shipped. Before that it was every line whose phone/SIM hadn't arrived: no
                     Delivered date, Line Status not Delivered, Shipping
                     Status not "Delivered ..." (Carlos 2026-11-29: "under
                     the pending row lets add a not delivered" row). eSIM
                     BYODs are left out: "BYODs with no shipping info are
                     esim BYODs that should have been activated at point of
                     sale. These are pending so should not count under the
                     not delivered" -- a BYOD line with no Ship Date whose
                     Line Status isn't Shipped / Pending Shipment.
  * eSIM BYOD      -- the Pending eSIM BYODs (never shipped, not delivered).
                     Delivered new + Delivered BYOD + Shipped + Not yet
                     shipped + eSIM BYOD = Pending.
  * We've activated -- the Pending lines marked "We've Activated" under
                     "Being worked on" (Carlos 2026-11-29: we turned it on,
                     the data doesn't show it yet). A row UNDER Pending and
                     part of it; once the line reads Active it leaves this
                     row and counts as Activated.
  * Not active    -- Lines sold - Activated (= Pending + Not saveable +
                     Cancelled).
Activation % colours on the activation boards' bands
(vantura_churn.fill.BANDS): a week up to 30 days old green >= 75%, yellow
>= 65%; older weeks green >= 80%, yellow >= 70%; red below.

    python -m automations.nds_metrics.activation_week_tab          # lay it down now
Python 3.9-safe.
"""
from __future__ import annotations

from typing import Dict, List, Optional

TAB = "NDS Activation by WE"
WEEK_COLS = 60                 # columns laid down for weeks (over a year of NDS)
FIRST_WEEK_COL = 2             # 0-based: A = labels, B = All NDS, C.. = weeks
HEADER_ROW = 3                 # 1-based row holding the week-ending dates

ROWS = (  # (label, key) top to bottom from row 4
    ("Lines sold", "sold"),
    ("Activated", "act"),
    ("Activation %", "rate"),
    ("Not active", "notact"),
    ("Pending", "pending"),
    ("  ↳ Delivered new phone", "dnew"),
    ("  ↳ Delivered BYOD", "dbyod"),
    ("  ↳ eSIM BYOD", "esim"),          # Carlos 2026-11-29: right under Delivered BYOD (row 10)
    ("  ↳ Shipped", "shp"),
    ("  ↳ Not yet shipped", "nd"),
    ("  ↳ We've activated", "wa"),
    ("Not saveable", "ns"),
    ("Cancelled", "cxl"),
    ("Disconnected", "dis"),
)
ROW_OF = {k: HEADER_ROW + 1 + i for i, (_l, k) in enumerate(ROWS)}

# row tints, the order log's own status colours (green active, yellow
# pending, purple not saveable, red cancelled/disconnected)
TINT = {
    "act": (0.851, 0.918, 0.827), "pending": (1, 0.949, 0.8), "dnew": (1, 0.976, 0.902), "dbyod": (1, 0.976, 0.902),
    "shp": (1, 0.976, 0.902), "nd": (1, 0.976, 0.902), "esim": (1, 0.976, 0.902), "wa": (0.937, 0.965, 0.886),
    "ns": (0.851, 0.824, 0.914), "cxl": (1, 0.78, 0.808), "dis": (0.957, 0.8, 0.8),
    "notact": (0.937, 0.937, 0.937),
}
GREEN, YELLOW, RED = (0.718, 0.882, 0.804), (0.988, 0.91, 0.698), (0.957, 0.78, 0.765)
DARK = (0.2, 0.255, 0.333)


def col_letter(i: int) -> str:
    """0-based column index -> A1 letters."""
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def ranges() -> Dict[str, str]:
    """The order-log columns this tab reads, by their CURRENT letters."""
    from automations.nds_metrics import order_log_tab as T
    out = {}
    for key, name in (("we", "Week Ending"), ("ls", "Line Status"),
                      ("act", "Activation Date"), ("bw", "Being worked on"),
                      ("dlv", "Delivered"), ("ss", "Shipping Status"),
                      ("dev", "Device"), ("ship", "Ship Date")):
        L = col_letter(T._COL[name])
        out[key] = "'%s'!$%s$2:$%s" % (T.TAB, L, L)
    return out


def formulas(cell: str, total: bool = False) -> Dict[str, str]:
    """{row key: formula} for one column; `cell` is that column's week-ending
    header (e.g. 'C$3'). The total column counts every row with a week."""
    r = ranges()
    wk = '(%s<>"")' % r["we"] if total else "(%s=%s)" % (r["we"], cell)
    act = '(((%s<>"")+(%s="Active"))>0)' % (r["act"], r["ls"])
    cxl = 'REGEXMATCH(LOWER(%s),"cancel|return")' % r["ls"]
    dis = 'REGEXMATCH(LOWER(%s),"disconnect")' % r["ls"]
    ns = '(LOWER(TRIM(%s))="not saveable")' % r["bw"]
    # delivered: the feed says Delivered, it has a Delivered date, or the
    # carrier's Shipping Status reads "Delivered ..."
    dlv = '(((%s="Delivered")+(%s<>"")+REGEXMATCH(LOWER(%s),"^delivered"))>0)' % (
        r["ls"], r["dlv"], r["ss"])
    # an eSIM BYOD: the customer's own phone and nothing ever shipped (no Ship
    # Date, Line Status not Shipped / Pending Shipment) -- activated at the
    # point of sale, so it is pending but never "not delivered"
    byod = 'REGEXMATCH(LOWER(%s&" "&%s),"byod")' % (r["dev"], r["ls"])
    # ... except "BYOD - Motorola" / "BYOD - Galaxy S21": AT&T's stand-ins on
    # SIM-kit BYODs (Carlos 2026-11-29: "safe to assume those are shipped
    # sims") -- with no ship info they are Not yet shipped, not eSIM
    kit = 'REGEXMATCH(LOWER(%s),"^byod - (motorola|galaxy s21)$")' % r["dev"]
    esim = ('(%s*(1-%s)*(%s="")*(1-REGEXMATCH(LOWER(%s),"shipped|shipment")))'
            % (byod, kit, r["ship"], r["ls"]))
    # on its way: Line Status Shipped, or the carrier has it moving ("Not
    # shipped yet" / "No record yet" are not)
    shipped = ('(((%s="Shipped")+REGEXMATCH(LOWER(%s),"^(shipped|in transit|held for pickup|delayed|out for delivery)"))>0)'
               % (r["ls"], r["ss"]))
    wa = 'REGEXMATCH(LOWER(TRIM(%s)),"^we.ve activated$")' % r["bw"]   # straight or curly apostrophe
    never = "(1-%s)" % act
    open_ = "%s*(1-%s)*(1-%s)" % (never, cxl, dis)

    def sp(expr: str) -> str:
        return "SUMPRODUCT(--(%s))" % expr if expr == wk else "SUMPRODUCT(%s*%s)" % (wk, expr)

    col = cell.split("$")[0]
    row = lambda k: "%s%d" % (col, ROW_OF[k])  # noqa: E731
    guard = "" if total else '%s="",""' % cell
    f = {
        "sold": sp(wk),
        "act": sp(act),
        "rate": 'IF(%s=0,"",%s/%s)' % (row("sold"), row("act"), row("sold")),
        "notact": "%s-%s" % (row("sold"), row("act")),
        "pending": sp("%s*(1-%s)" % (open_, ns)),
        "dnew": sp("%s*(1-%s)*%s*(1-%s)" % (open_, ns, dlv, byod)),
        "dbyod": sp("%s*(1-%s)*%s*%s" % (open_, ns, dlv, byod)),
        "shp": sp("%s*(1-%s)*(1-%s)*%s" % (open_, ns, dlv, shipped)),
        "nd": sp("%s*(1-%s)*(1-%s)*(1-%s)*(1-%s)" % (open_, ns, dlv, shipped, esim)),
        "esim": sp("%s*(1-%s)*(1-%s)*%s" % (open_, ns, dlv, esim)),
        "wa": sp("%s*(1-%s)*%s" % (open_, ns, wa)),
        "ns": sp("%s*%s" % (open_, ns)),
        "cxl": sp("%s*%s" % (never, cxl)),
        "dis": sp(dis),
    }
    if guard:
        f = {k: "=IF(%s,%s)" % (guard, v) for k, v in f.items()}
    else:
        f = {k: "=" + v for k, v in f.items()}
    return f


def grid() -> List[List[str]]:
    """Rows 1.. of the tab (USER_ENTERED values/formulas)."""
    from automations.nds_metrics import order_log_tab as T
    we = ranges()["we"]
    ncols = FIRST_WEEK_COL + WEEK_COLS
    rows: List[List[str]] = []
    title = [""] * ncols
    title[0] = "NDS Activation by Week Ending"
    rows.append(title)
    note = [""] * ncols
    note[0] = ("Live from the '%s' tab: every line by its Week Ending (the Sunday of the order's "
               "Mon-Sun week), newest week on the left. It recounts the moment a status, an "
               "activation date or 'Being worked on' changes. Activated includes lines that later "
               "disconnected; Pending = not active, not cancelled, not disconnected, not marked "
               "Not saveable ('We've activated' = the pending lines marked so under Being worked on)." % T.TAB)
    rows.append(note)
    head = [""] * ncols
    head[0], head[1] = "Week ending", "All NDS"
    head[FIRST_WEEK_COL] = ('=IFERROR(TRANSPOSE(SORT(UNIQUE(FILTER(%s,%s<>"")),1,FALSE)),"")'
                            % (we, we))
    rows.append(head)
    cols = {1: formulas("B$%d" % HEADER_ROW, total=True)}
    for j in range(FIRST_WEEK_COL, ncols):
        cols[j] = formulas("%s$%d" % (col_letter(j), HEADER_ROW))
    for label, key in ROWS:
        r = [""] * ncols
        r[0] = label
        for j, f in cols.items():
            r[j] = f[key]
        rows.append(r)
    return rows


def _rgb(t) -> dict:
    return {"red": t[0], "green": t[1], "blue": t[2]}


def format_requests(sheet_id: int, n_rules: int) -> List[dict]:
    ncols = FIRST_WEEK_COL + WEEK_COLS
    last_row = ROW_OF[ROWS[-1][1]]

    def rng(r0, r1, c0=0, c1=ncols):
        return {"sheetId": sheet_id, "startRowIndex": r0, "endRowIndex": r1,
                "startColumnIndex": c0, "endColumnIndex": c1}

    def fmt(r, cell, fields):
        return {"repeatCell": {"range": r, "cell": {"userEnteredFormat": cell}, "fields": fields}}

    reqs: List[dict] = [{"deleteConditionalFormatRule": {"sheetId": sheet_id, "index": 0}}
                        for _ in range(n_rules)]
    reqs += [
        {"updateSheetProperties": {"properties": {
            "sheetId": sheet_id, "gridProperties": {"frozenRowCount": HEADER_ROW,
                                                    "frozenColumnCount": FIRST_WEEK_COL}},
            "fields": "gridProperties.frozenRowCount,gridProperties.frozenColumnCount"}},
        fmt(rng(0, last_row), {"backgroundColor": _rgb((1, 1, 1)),
                               "textFormat": {"bold": False, "italic": False, "fontSize": 10,
                                              "foregroundColor": _rgb((0, 0, 0))},
                               "horizontalAlignment": "CENTER", "verticalAlignment": "MIDDLE",
                               "wrapStrategy": "CLIP"},
            "userEnteredFormat(backgroundColor,textFormat,horizontalAlignment,verticalAlignment,wrapStrategy)"),
        fmt(rng(0, 1), {"backgroundColor": _rgb(DARK), "horizontalAlignment": "LEFT",
                        "wrapStrategy": "OVERFLOW_CELL",
                        "textFormat": {"bold": True, "fontSize": 14,
                                       "foregroundColor": _rgb((1, 1, 1))}},
            "userEnteredFormat(backgroundColor,horizontalAlignment,wrapStrategy,textFormat)"),
        fmt(rng(1, 2), {"horizontalAlignment": "LEFT", "wrapStrategy": "OVERFLOW_CELL",
                        "textFormat": {"italic": True, "fontSize": 9,
                                       "foregroundColor": _rgb((0.4, 0.4, 0.4))}},
            "userEnteredFormat(horizontalAlignment,wrapStrategy,textFormat)"),
        fmt(rng(HEADER_ROW - 1, HEADER_ROW), {
            "backgroundColor": _rgb(DARK), "numberFormat": {"type": "DATE", "pattern": "m/d"},
            "textFormat": {"bold": True, "foregroundColor": _rgb((1, 1, 1))}},
            "userEnteredFormat(backgroundColor,numberFormat,textFormat)"),
        fmt(rng(HEADER_ROW, last_row, 0, 1), {"horizontalAlignment": "LEFT",
                                              "textFormat": {"bold": True}},
            "userEnteredFormat(horizontalAlignment,textFormat)"),
        fmt(rng(HEADER_ROW, last_row, 1, 2), {"textFormat": {"bold": True}},
            "userEnteredFormat.textFormat"),
        fmt(rng(ROW_OF["rate"] - 1, ROW_OF["rate"], 1, ncols),
            {"numberFormat": {"type": "PERCENT", "pattern": "0%"}, "textFormat": {"bold": True}},
            "userEnteredFormat(numberFormat,textFormat)"),
        {"updateBorders": {"range": rng(HEADER_ROW - 1, last_row),
                           "innerHorizontal": {"style": "SOLID", "color": _rgb((0.85, 0.85, 0.85))},
                           "innerVertical": {"style": "SOLID", "color": _rgb((0.85, 0.85, 0.85))},
                           "bottom": {"style": "SOLID", "color": _rgb((0.6, 0.6, 0.6))}}},
        {"updateDimensionProperties": {"range": {"sheetId": sheet_id, "dimension": "COLUMNS",
                                                 "startIndex": 0, "endIndex": 1},
                                       "properties": {"pixelSize": 130}, "fields": "pixelSize"}},
        {"updateDimensionProperties": {"range": {"sheetId": sheet_id, "dimension": "COLUMNS",
                                                 "startIndex": 1, "endIndex": ncols},
                                       "properties": {"pixelSize": 64}, "fields": "pixelSize"}},
    ]
    for key, tint in TINT.items():
        r = ROW_OF[key] - 1
        reqs.append(fmt(rng(r, r + 1, 0, ncols), {"backgroundColor": _rgb(tint)},
                        "userEnteredFormat.backgroundColor"))
    # Activation %: the activation boards' bands, by the week's age
    r = ROW_OF["rate"] - 1
    c = col_letter(FIRST_WEEK_COL)
    cell, hdr = "%s%d" % (c, r + 1), "%s$%d" % (c, HEADER_ROW)
    green = "IF(TODAY()-%s<=30,0.75,0.8)" % hdr
    yellow = "IF(TODAY()-%s<=30,0.65,0.7)" % hdr
    for i, (cond, color) in enumerate((
            ('=AND(ISNUMBER(%s),%s>=%s)' % (cell, cell, green), GREEN),
            ('=AND(ISNUMBER(%s),%s>=%s)' % (cell, cell, yellow), YELLOW),
            ('=ISNUMBER(%s)' % cell, RED))):
        reqs.append({"addConditionalFormatRule": {"index": i, "rule": {
            "ranges": [rng(r, r + 1, FIRST_WEEK_COL, ncols)],
            "booleanRule": {"condition": {"type": "CUSTOM_FORMULA", "values": [{"userEnteredValue": cond}]},
                            "format": {"backgroundColor": _rgb(color)}}}}})
    return reqs


def lay_down(sh=None, log=print) -> None:
    """(Re)write the tab's formulas + formatting; create it right after the
    NDS Order Log if it is missing."""
    from automations.nds_metrics import order_log_tab as T
    from automations.recruiting_report.fill import _retry, open_by_key
    sh = sh or open_by_key(T.VANTURA_SHEET_ID)
    titles = {w.title: w for w in _retry(lambda: sh.worksheets())}
    ncols = FIRST_WEEK_COL + WEEK_COLS
    ws = titles.get(TAB)
    if ws is None:
        idx = titles[T.TAB].index + 1 if T.TAB in titles else None
        ws = _retry(lambda: sh.add_worksheet(TAB, rows=ROW_OF[ROWS[-1][1]] + 5, cols=ncols, index=idx))
        log("[nds] %s: tab created after %s" % (TAB, T.TAB))
    if ws.col_count < ncols:
        _retry(lambda: ws.resize(cols=ncols))
    body = grid()
    _retry(lambda: ws.update(body, "A1", value_input_option="USER_ENTERED"))
    meta = _retry(lambda: sh.fetch_sheet_metadata({"fields": "sheets(properties(sheetId),conditionalFormats)"}))
    n_rules = next((len(s.get("conditionalFormats", [])) for s in meta.get("sheets", [])
                    if s["properties"]["sheetId"] == ws.id), 0)
    _retry(lambda: sh.batch_update({"requests": format_requests(ws.id, n_rules)}))
    log("[nds] %s: formulas laid down (reads %s)" % (TAB, ", ".join(ranges().values())))


if __name__ == "__main__":
    lay_down()
