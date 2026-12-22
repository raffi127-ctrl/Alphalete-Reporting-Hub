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
    python -m automations.nds_metrics.activation_week_tab --picture out.png   # the morning file's picture
Python 3.9-safe.
"""
from __future__ import annotations

from typing import Dict, List, Optional

TAB = "NDS Activation by WE"
WEEK_COLS = 60                 # columns laid down for weeks (over a year of NDS)
FIRST_WEEK_COL = 2             # 0-based: A = labels, B = All NDS, C.. = weeks
HEADER_ROW = 3                 # 1-based row holding the week-ending dates

# Carlos 2026-11-29: "change stuff on the nds activation by we tab to make it
# easier to look at and read through" -- three blocks (the sale, what isn't
# active and why, disconnects) split by thin gaps; indent = "part of the row
# above": Not active = Pending + Not saveable + Cancelled, and Pending's own
# breakdown sits one step further in.
#   (label, key, level)  level 0 = headline, 1 = part of Not active,
#   2 = part of Pending; key None = a gap row
# Carlos 2026-11-29, later: "the not active row is almost pointless to look
# at. lets move it under the cancelled row. That pending row is the most
# important one for us to be looking at" -- Pending leads the second block
# (biggest, brightest), Not active is a quiet total under Cancelled.
ROWS = (
    ("Lines sold", "sold", 0),
    ("Activated", "act", 0),
    ("Activation %", "rate", 0),
    (None, None, 0),
    ("Pending", "pending", 0),
    ("Delivered - new phone", "dnew", 2),
    ("Delivered - BYOD", "dbyod", 2),
    ("eSIM BYOD (nothing shipped)", "esim", 2),     # Carlos 2026-11-29: right under Delivered BYOD
    ("Shipped - on the way", "shp", 2),
    ("Not yet shipped", "nd", 2),
    ("We've activated (marked)", "wa", 2),
    ("Not saveable", "ns", 1),
    ("Cancelled", "cxl", 1),
    ("Not active (the 3 rows above)", "notact", 3),
    (None, None, 0),
    ("Disconnected (after activating)", "dis", 0),
)
ROW_OF = {k: HEADER_ROW + 1 + i for i, (_l, k, _v) in enumerate(ROWS) if k}
LAST_ROW = HEADER_ROW + len(ROWS)

# row tints, the order log's own status colours (green active, yellow
# pending, purple not saveable, red cancelled/disconnected); Pending's
# breakdown rows stay white so the coloured rows read as the headlines
TINT = {
    "act": (0.851, 0.918, 0.827),
    "pending": (1, 0.902, 0.6), "ns": (0.898, 0.878, 0.949),
    "cxl": (0.988, 0.855, 0.867), "dis": (0.988, 0.855, 0.867),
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
    note[0] = ("Live from the '%s' tab, by the week each line was sold (Mon-Sun), newest on the left. "
               "Updates the moment a status or 'Being worked on' changes.   Not active = Pending + "
               "Not saveable + Cancelled.   Activated includes lines that later disconnected." % T.TAB)
    rows.append(note)
    head = [""] * ncols
    head[0], head[1] = "Week ending", "All NDS"
    head[FIRST_WEEK_COL] = ('=IFERROR(TRANSPOSE(SORT(UNIQUE(FILTER(%s,%s<>"")),1,FALSE)),"")'
                            % (we, we))
    rows.append(head)
    cols = {1: formulas("B$%d" % HEADER_ROW, total=True)}
    for j in range(FIRST_WEEK_COL, ncols):
        cols[j] = formulas("%s$%d" % (col_letter(j), HEADER_ROW))
    for label, key, _lvl in ROWS:
        r = [""] * ncols
        if key:
            r[0] = label
            for j, f in cols.items():
                r[j] = f[key]
        rows.append(r)
    return rows


def _rgb(t) -> dict:
    return {"red": t[0], "green": t[1], "blue": t[2]}


def format_requests(sheet_id: int, n_rules: int) -> List[dict]:
    ncols = FIRST_WEEK_COL + WEEK_COLS
    last = LAST_ROW                       # 1-based last table row
    ink, soft, line = (0.13, 0.13, 0.13), (0.38, 0.38, 0.38), (0.86, 0.86, 0.86)

    def rng(r0, r1, c0=0, c1=ncols):
        return {"sheetId": sheet_id, "startRowIndex": r0, "endRowIndex": r1,
                "startColumnIndex": c0, "endColumnIndex": c1}

    def fmt(r, cell, fields):
        return {"repeatCell": {"range": r, "cell": {"userEnteredFormat": cell}, "fields": fields}}

    def height(r0, r1, px):
        return {"updateDimensionProperties": {"range": {"sheetId": sheet_id, "dimension": "ROWS",
                                                        "startIndex": r0, "endIndex": r1},
                                              "properties": {"pixelSize": px}, "fields": "pixelSize"}}

    def width(c0, c1, px):
        return {"updateDimensionProperties": {"range": {"sheetId": sheet_id, "dimension": "COLUMNS",
                                                        "startIndex": c0, "endIndex": c1},
                                              "properties": {"pixelSize": px}, "fields": "pixelSize"}}

    def border(style="SOLID", color=line):
        return {"style": style, "color": _rgb(color)} if style != "NONE" else {"style": "NONE"}

    reqs: List[dict] = [{"deleteConditionalFormatRule": {"sheetId": sheet_id, "index": 0}}
                        for _ in range(n_rules)]
    reqs += [
        {"updateSheetProperties": {"properties": {
            "sheetId": sheet_id, "gridProperties": {"frozenRowCount": HEADER_ROW,
                                                    "frozenColumnCount": FIRST_WEEK_COL,
                                                    "hideGridlines": True}},
            "fields": "gridProperties.frozenRowCount,gridProperties.frozenColumnCount,"
                      "gridProperties.hideGridlines"}},
        # a clean slate under everything this tab draws
        {"updateBorders": {"range": rng(0, last + 10), "top": border("NONE"), "bottom": border("NONE"),
                           "left": border("NONE"), "right": border("NONE"),
                           "innerHorizontal": border("NONE"), "innerVertical": border("NONE")}},
        fmt(rng(0, last + 10), {
            "backgroundColor": _rgb((1, 1, 1)), "horizontalAlignment": "CENTER",
            "verticalAlignment": "MIDDLE", "wrapStrategy": "CLIP",
            "padding": {"left": 4, "right": 4},
            "numberFormat": {"type": "NUMBER", "pattern": '#,##0;-#,##0;"–"'},
            "textFormat": {"bold": False, "italic": False, "fontSize": 10, "fontFamily": "Arial",
                           "foregroundColor": _rgb(ink)}},
            "userEnteredFormat(backgroundColor,horizontalAlignment,verticalAlignment,wrapStrategy,"
            "padding,numberFormat,textFormat)"),
        # title + note
        fmt(rng(0, 1), {"backgroundColor": _rgb(DARK), "horizontalAlignment": "LEFT",
                        "wrapStrategy": "OVERFLOW_CELL", "padding": {"left": 10},
                        "textFormat": {"bold": True, "fontSize": 15, "foregroundColor": _rgb((1, 1, 1))}},
            "userEnteredFormat(backgroundColor,horizontalAlignment,wrapStrategy,padding,textFormat)"),
        fmt(rng(1, 2), {"horizontalAlignment": "LEFT", "wrapStrategy": "OVERFLOW_CELL",
                        "padding": {"left": 10},
                        "textFormat": {"italic": True, "fontSize": 9, "foregroundColor": _rgb(soft)}},
            "userEnteredFormat(horizontalAlignment,wrapStrategy,padding,textFormat)"),
        # the week header
        fmt(rng(HEADER_ROW - 1, HEADER_ROW), {
            "backgroundColor": _rgb((0.29, 0.345, 0.42)),
            "numberFormat": {"type": "DATE", "pattern": "m/d"},
            "textFormat": {"bold": True, "fontSize": 10, "foregroundColor": _rgb((1, 1, 1))}},
            "userEnteredFormat(backgroundColor,numberFormat,textFormat)"),
        fmt(rng(HEADER_ROW - 1, HEADER_ROW, 0, 1), {"horizontalAlignment": "LEFT", "padding": {"left": 10}},
            "userEnteredFormat(horizontalAlignment,padding)"),
        # the All NDS column: bold, set off by a heavier line on its right
        fmt(rng(HEADER_ROW, last, 1, 2), {"textFormat": {"bold": True, "fontSize": 10,
                                                         "foregroundColor": _rgb(ink)}},
            "userEnteredFormat.textFormat"),
        width(0, 1, 240), width(1, 2, 78), width(2, ncols, 60),
        height(0, 1, 36), height(1, 2, 22), height(HEADER_ROW - 1, HEADER_ROW, 30),
    ]
    for i, (label, key, lvl) in enumerate(ROWS):
        r = HEADER_ROW + i                          # 0-based
        if not key:
            reqs.append(height(r, r + 1, 10))
            continue
        tint = TINT.get(key)
        if tint:
            reqs.append(fmt(rng(r, r + 1), {"backgroundColor": _rgb(tint)},
                            "userEnteredFormat.backgroundColor"))
        size, bold, color, pad, px = {0: (11, True, ink, 10, 28), 1: (10, True, ink, 10, 25),
                                      2: (10, False, soft, 30, 22), 3: (9, False, soft, 10, 22)}[lvl]
        if key == "pending":                        # the row to watch
            size, px = 13, 34
        reqs.append(fmt(rng(r, r + 1, 0, 1), {
            "horizontalAlignment": "LEFT", "padding": {"left": pad},
            "textFormat": {"bold": bold, "fontSize": size, "foregroundColor": _rgb(color)}},
            "userEnteredFormat(horizontalAlignment,padding,textFormat)"))
        reqs.append(fmt(rng(r, r + 1, 2, ncols), {
            "textFormat": {"bold": lvl == 0, "italic": lvl == 3, "fontSize": size,
                           "foregroundColor": _rgb(color)}},
            "userEnteredFormat.textFormat"))
        if key == "pending":
            reqs.append(fmt(rng(r, r + 1, 1, 2), {
                "textFormat": {"bold": True, "fontSize": size, "foregroundColor": _rgb(ink)}},
                "userEnteredFormat.textFormat"))
        if lvl == 3:
            reqs.append(fmt(rng(r, r + 1, 0, 2), {
                "textFormat": {"bold": False, "italic": True, "fontSize": size,
                               "foregroundColor": _rgb(color)}}, "userEnteredFormat.textFormat"))
        reqs.append(height(r, r + 1, px))
    # Activation %: a percent, a size up
    r = ROW_OF["rate"] - 1
    reqs.append(fmt(rng(r, r + 1, 1, ncols), {
        "numberFormat": {"type": "PERCENT", "pattern": "0%"},
        "textFormat": {"bold": True, "fontSize": 11, "foregroundColor": _rgb(ink)}},
        "userEnteredFormat(numberFormat,textFormat)"))
    # lines: each block boxed, light rules between its rows
    blocks, start = [], None
    for i, (_l, key, _v) in enumerate(ROWS):
        r = HEADER_ROW + i
        if key and start is None:
            start = r
        if not key and start is not None:
            blocks.append((start, r))
            start = None
    if start is not None:
        blocks.append((start, HEADER_ROW + len(ROWS)))
    for r0, r1 in blocks:
        reqs.append({"updateBorders": {"range": rng(r0, r1), "top": border(), "bottom": border(),
                                       "innerHorizontal": border(), "innerVertical": border(),
                                       "left": border(), "right": border()}})
        reqs.append({"updateBorders": {"range": rng(r0, r1, 1, 2),
                                       "right": border("SOLID_MEDIUM", (0.55, 0.55, 0.55))}})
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
        ws = _retry(lambda: sh.add_worksheet(TAB, rows=LAST_ROW + 10, cols=ncols, index=idx))
        log("[nds] %s: tab created after %s" % (TAB, T.TAB))
    if ws.col_count < ncols:
        _retry(lambda: ws.resize(cols=ncols))
    if ws.row_count < LAST_ROW + 10:
        _retry(lambda: ws.resize(rows=LAST_ROW + 10))
    body = grid()
    _retry(lambda: ws.batch_clear(["A1:%s%d" % (col_letter(ncols - 1), LAST_ROW + 10)]))
    _retry(lambda: ws.update(body, "A1", value_input_option="USER_ENTERED"))
    meta = _retry(lambda: sh.fetch_sheet_metadata({"fields": "sheets(properties(sheetId),conditionalFormats)"}))
    n_rules = next((len(s.get("conditionalFormats", [])) for s in meta.get("sheets", [])
                    if s["properties"]["sheetId"] == ws.id), 0)
    _retry(lambda: sh.batch_update({"requests": format_requests(ws.id, n_rules)}))
    log("[nds] %s: formulas laid down (reads %s)" % (TAB, ", ".join(ranges().values())))


# THE MORNING FILE'S PAGE (Carlos 2026-12-22, sending a phone screenshot of
# this tab: "Let's add this screenshot to the morning file right under one of
# the activation reports"). The picture is the table as his phone showed it:
# the labels, All NDS and the newest SHOWN_WEEKS weeks, from the week header
# down (the PDF page carries the title). nds_metrics shoots it right after the
# morning order-log rewrite, so it shows that morning's numbers.
SHOWN_WEEKS = 8


def picture_range(weeks: int = SHOWN_WEEKS) -> str:
    """A1 range of the picture: labels, All NDS and the newest `weeks` weeks."""
    return "A%d:%s%d" % (HEADER_ROW, col_letter(FIRST_WEEK_COL + weeks - 1), LAST_ROW)


def ready(row) -> bool:
    """The 'Lines sold' cells for All NDS and the newest week read numbers --
    the formulas laid down a moment ago have finished (an export taken while
    they compute shows an empty table)."""
    return len(row) >= 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in row[:2])


def render_png(out_path, log=print, weeks: int = SHOWN_WEEKS, sh=None, wait_s: int = 90):
    """Export the tab's table as a PNG at `out_path` (see picture_range)."""
    import time
    from pathlib import Path
    from automations.nds_metrics import order_log_tab as T
    from automations.pnl_office.run import _token
    from automations.recruiting_report.fill import _retry, open_by_key
    from automations.sales_boards import render as R
    sh = sh or open_by_key(T.VANTURA_SHEET_ID)
    ws = _retry(lambda: sh.worksheet(TAB))
    sold = "B%d:%s%d" % (ROW_OF["sold"], col_letter(FIRST_WEEK_COL), ROW_OF["sold"])
    t0 = time.time()
    while True:
        got = _retry(lambda: ws.get(sold, value_render_option="UNFORMATTED_VALUE"))
        row = (got or [[]])[0] if got else []
        if ready(row):
            break
        if time.time() - t0 > wait_s:
            raise RuntimeError("%s: %s still has no numbers after %ds (%r)" % (TAB, sold, wait_s, row))
        time.sleep(5)
    rng = picture_range(weeks)
    img = R.export(T.VANTURA_SHEET_ID, ws.id, rng, _token())
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    log("[nds] %s: picture %s (%d lines sold in all) -> %s" % (TAB, rng, int(row[0]), out.name))
    return out


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 2 and sys.argv[1] == "--picture":
        render_png(sys.argv[2])            # a picture only: lays nothing down, drops nothing
    else:
        lay_down()
