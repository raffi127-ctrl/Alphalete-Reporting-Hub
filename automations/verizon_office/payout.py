"""The Verizon payout grid -- what every line, add-on and bonus pays, in the
B2B Vantura doc's "NDS Payout" layout. Carlos 2026-11-15: "make me a comp grid
that looks similar to the one that we have on the B2B Vantura Google Doc, in
the tab called NDS payout ... makes it just easy to see what everyone gets
paid out for everything. Send it to me on Slack, and then add it into that B2B
Vantura doc and also into the Vantura master sales board sheet."

Every number comes from verizon_office/comp.py, which is the four Credico
PDFs in resources/verizon_comp/ (SOW Schedule A 6.16.26, Churn Schedule 2026,
Activation Bonus, AutoPay Bonus). The "where the office sits" line is live:
the Verizon Order Log tab's approval dates against Credico's churn calendar.

Three outputs, same content:
  * the 'Verizon Payout' tab on the Vantura Master Sales Board (--write-tab)
  * a PNG for Slack (--png / revenue --board payout --dm)
  * a section at the end of the B2B Vantura doc's "Verizon Breakdowns" tab
    (--doc; needs a Google Docs token, which lives on Carlos's Mac)

    python -m automations.verizon_office.payout --png                    # output/verizon_office/verizon_payout.png
    python -m automations.verizon_office.payout --write-tab              # the Vantura Master tab
    python -m automations.verizon_office.payout --doc                    # the Google Doc section
Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.verizon_office import comp as C

ROOT = Path(__file__).resolve().parents[2]
SHEET_ID = "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"       # Vantura Master Sales Board
TAB = "Verizon Payout"
DOC_ID = "12LSUQ10vb-vdOfbbvL6USBuAfXxVV9lp0I25Osmt2u0"          # B2B Vantura (Google Doc)
DOC_TAB_ID = "t.uofb92lc0bvk"                                     # its "Verizon Comp Grid" tab (made 2026-11-15, right after Office Payout)
GDOCS_TOKEN = Path.home() / ".config" / "brand-audit" / "gdocs-token.json"
TITLE = "Verizon Wireless Comp Grid"
LEAD = ("Pay triggers on the APPROVAL date and runs ~2 weeks behind. (Approval is different than the activation date: "
        "approval is when the sale has been confirmed good to pay out.)")

TIER_BANDS = {1: "0 – 4.99%", 2: "5 – 6.99%", 3: "7 – 8.99%", 4: "9 – 14.99%", 5: "15 – 19.99%",
              6: "20 – 26.99%", 7: "27 – 33.99%", 8: "34%+"}


def tables() -> List[Tuple[str, List[List[str]], Optional[str]]]:
    """[(heading, rows incl. header row, footnote)] in the NDS Payout order:
    the churn-tier grid, the rep tier bonus, everything else."""
    tier_rows = [["0–30 Day Churn (office)", "Tier", "New PORT smartphone"]]
    for t in range(1, 9):
        tier_rows.append([TIER_BANDS[t], "Tier %d%s" % (t, " (neutral)" if t == C.NEUTRAL_TIER else ""),
                          "$%d" % C.PORT_TIER_PAY[t]])
    bonus_rows = [["< 4 orders", "4 orders", "5–6 orders", "7–8 orders", "9+ orders"],
                  ["$0"] + ["$%d" % rate for thr, _n, rate in sorted(C.WEEKLY_TIERS) if thr > 0]]
    else_rows = [["Item", "Pay", "Item", "Pay"],
                 ["New line — no port", "$%d" % C.FLAT_LINE, "AutoPay enrolled (shows usage)", "+$%d" % C.AUTOPAY],
                 ["CPO — port or no port", "$%d" % C.FLAT_LINE, "Unlimited Plus / Unlimited Ultimate", "+$%d" % C.PREMIUM_PLAN],
                 ["BYOD — port or no port", "$%d" % C.FLAT_LINE, "Mobile Protect / Mobile Secure (any size)", "+$%d" % C.PROTECT],
                 ["Unlimited Welcome / Simplicity plan", "$0", "Tablet, watch, hotspot lines", "not on the grid"],
                 # Carlos 2026-12-06, after Credico's fee records showed $190 / $225 on 19
                 # lines carrying Wireless Phone Protection and never the +$35: only
                 # Mobile Protect / Mobile Secure pay (comp.lines reads it that way too).
                 ["", "", "Wireless Phone Protection", "$0 — not Mobile Protect"]]
    return [
        # Carlos 2026-11-15: no grey wording under the tier grid or Everything
        # Else, no "where the office sits" box, no source line; the bonus
        # heading without "by unique customer orders ..." and its note stays
        ("NEW PORT-IN SMARTPHONE — by the office's churn tier", tier_rows, None),
        ("REP TIER BONUS — per line activated with an approval date", bonus_rows,
         "Option 1, wireless-only mix (75%+ VZ Wireless). DQ: a 90-day cancel rate of 40%+ (lines cancelled with no approval date vs. "
         "compensable lines; 0% until the rep has placed 20 lines)."),
        ("EVERYTHING ELSE", else_rows, None),
    ]


def office_status(today: Optional[dt.date] = None, log=print) -> List[str]:
    """Where the office sits: the block paying now, the next block (processed
    ~5 weeks ahead), and the one forming -- off the Verizon Order Log tab's
    approval dates against comp.CHURN_CALENDAR. [] if the tab can't be read."""
    today = today or dt.date.today()
    try:
        from automations.recruiting_report.fill import open_by_key
        from automations.verizon_office import order_log_tab as OL
        rows = open_by_key(OL.PROD_SHEET_ID).worksheet(OL.TAB).get_all_values()
    except Exception as e:  # noqa: BLE001
        log("[payout] office status skipped (%s)" % e)
        return []
    col = {h: i for i, h in enumerate(rows[0])}

    def d(s):
        try:
            return dt.datetime.strptime(s, "%m/%d/%Y").date()
        except (ValueError, TypeError):
            return None
    out = []
    blocks = sorted(C.CHURN_CALENDAR)
    cur = max((b for b in blocks if b[0] <= today), default=None, key=lambda b: b[0])
    if not cur:
        return []
    idx = blocks.index(cur)
    for label, (start, w0, w1) in (("Paying now", cur),) + tuple(
            (lab, blocks[idx + k]) for k, lab in ((1, "Next block"), (2, "After that")) if idx + k < len(blocks)):
        end = start + dt.timedelta(days=27)
        base = [r for r in rows[1:] if d(r[col["Activation Date"]]) and d(r[col["Approval Date"]]) and w0 <= d(r[col["Approval Date"]]) <= w1]
        gone = [r for r in base if r[col["Line Status"]] == "Disconnected" and d(r[col["Cancel Date"]])
                and (d(r[col["Cancel Date"]]) - d(r[col["Activation Date"]])).days <= 30]
        if len(base) < C.NEUTRAL_UNTIL_ACTIVATIONS:
            tier, why = C.NEUTRAL_TIER, "%d approved line(s) in the window, under %d" % (len(base), C.NEUTRAL_UNTIL_ACTIVATIONS)
        else:
            rate = len(gone) / len(base)
            tier = next(t for ceil, t in C.CHURN_TIERS if rate < ceil)
            why = "%.1f%% churn (%d of %d approved lines)" % (100 * rate, len(gone), len(base))
        out.append("%s — sales weeks %d/%d–%d/%d, scored on approvals %d/%d–%d/%d: %s → Tier %d, $%d per port line%s"
                   % (label, start.month, start.day, end.month, end.day, w0.month, w0.day, w1.month, w1.day, why, tier,
                      C.PORT_TIER_PAY[tier], "" if label == "Paying now" else " (still moving until Credico processes it)"))
    return out


# ------------------------------------------------------------------ html ----

RED, RED_DARK, INK = "#cd040b", "#8f0208", "#1b1b1b"
_TIER_TINT = {1: "#d9f2dc", 2: "#e4f5e6", 3: "#f1f8e2", 4: "#fff3c4", 5: "#ffe6c2", 6: "#ffd9d2", 7: "#ffc9c2", 8: "#ffb3ab"}


def churn_box_html(today: Optional[dt.date] = None) -> str:
    """A small 'current office churn' box for the comp grid's top-right corner
    (Carlos 2026-12-06: the churn tiers card and the comp grid "actually
    arent that different. on the comp grid on the top right lets just a
    current office churn little box/table"). Paying-now block, next block."""
    try:
        wins = office_windows(today)
    except Exception:  # noqa: BLE001 -- the grid still ships without it
        return ""
    if not wins:
        return ""
    rows = ""
    for w in wins[:2]:
        rate = ("%.1f%%" % (100 * w["rate"])) if w["rate"] is not None else "neutral"
        rows += ('<tr><td class="l">%s</td><td><b>%s</b></td><td>Tier %d</td><td class="m">$%d</td></tr>'
                 % (html.escape("Paying now" if w["final"] else "Next block"), rate, w["tier"], C.PORT_TIER_PAY[w["tier"]]))
    return ('<div class="churnbox"><div class="cb-t">Office churn</div><table>'
            '<tr><th></th><th>30-day</th><th>Tier</th><th>Port line</th></tr>%s</table>'
            '<div class="cb-n">scored on approvals %s</div></div>' % (rows, html.escape(wins[0]["window"])))


def render_html(status: List[str], today: Optional[dt.date] = None) -> str:
    """Verizon red, everything centered, the tier rows tinted green -> red
    (Carlos 2026-11-15: "add some more coloring (red, since that's Verizon's
    colors ...) and center things overall")."""
    today = today or dt.date.today()
    parts = []
    for heading, rows, note in tables():
        trs = []
        for i, r in enumerate(rows):
            if i == 0:
                trs.append("<tr>" + "".join(f"<th>{html.escape(c)}</th>" for c in r) + "</tr>")
                continue
            tint = ""
            if heading.startswith("NEW PORT-IN") and r[1].startswith("Tier "):
                t = int(r[1].split()[1])
                tint = f' style="background:{_TIER_TINT[t]}"'
            elif heading.startswith("REP TIER"):
                tint = ' class="bonus"'
            cells = "".join(f'<td class="{"money" if c.startswith(("$", "+$")) else ""}">{html.escape(c)}</td>' for c in r)
            trs.append(f"<tr{tint}>{cells}</tr>")
        parts.append(f'<h2>{html.escape(heading)}</h2><table>{"".join(trs)}</table>'
                     + (f'<div class="note">{html.escape(note)}</div>' if note else ""))
    stat = "".join(f'<li class="{"now" if s.startswith("Paying now") else ""}">{html.escape(s)}</li>' for s in status)
    day = today.strftime("%-m/%-d") if sys.platform != "win32" else today.strftime("%#m/%#d")
    return f"""<html><head><style>
body{{margin:0;background:#fff;font-family:-apple-system,Helvetica,Arial,sans-serif;color:{INK}}}
#card{{padding:0 0 22px;display:inline-block;width:1180px;text-align:center}}
.top{{background:{RED};color:#fff;padding:22px 30px 18px}} h1{{font:800 26px/1.2 Georgia,serif;margin:0;letter-spacing:.01em}}
.lead{{font-size:13px;color:#ffe3e3;margin:8px auto 0;max-width:1000px}}
h2{{font-size:14px;margin:22px 0 8px;color:{RED_DARK};letter-spacing:.04em;text-transform:uppercase}}
table{{border-collapse:collapse;margin:0 auto}} th{{background:{RED};color:#fff;font-size:12.5px;padding:8px 18px;border:1px solid {RED_DARK}}}
td{{border:1px solid #d6d9de;padding:7px 18px;text-align:center;font-size:13.5px;font-weight:600}}
td.money{{color:{RED_DARK};font-weight:800;font-size:14.5px}} tr.bonus td{{background:#fff3c4}}
.note{{font-size:11.5px;color:#555;margin:6px auto 0;max-width:1000px}}
.status{{margin:22px auto 0;width:1040px;text-align:left;border:2px solid {RED};border-radius:8px;padding:12px 18px;background:#fff7f7;font-size:12.5px}}
.status b{{color:{RED_DARK}}} .status ul{{margin:6px 0 0;padding-left:18px}} .status li{{margin:4px 0}}
.status li.now{{font-weight:800}} .foot{{font-size:11px;color:#777;margin:14px auto 0;max-width:1000px}}
/* the churn box hangs just under the red band on the right, floating -- it never moves the tables in the
   middle (Carlos 2026-12-06: "bring it down right below the red" / "but dont change the main box in the middle") */
.top{{position:relative}}
.churnbox{{position:absolute;right:14px;top:100%;margin-top:10px;background:#fff;color:{INK};border:2px solid {RED};border-radius:8px;padding:6px 10px 6px;text-align:center}}
.churnbox .cb-t{{font-size:11px;font-weight:800;color:{RED_DARK};letter-spacing:.04em;text-transform:uppercase;margin-bottom:3px}}
.churnbox table{{margin:0}} .churnbox th{{font-size:10.5px;padding:3px 8px}} .churnbox td{{font-size:12px;padding:3px 8px;font-weight:600}}
.churnbox td.l{{text-align:left}} .churnbox td.m{{color:{RED_DARK};font-weight:800}} .churnbox .cb-n{{font-size:10px;color:#666;margin-top:3px}}
</style></head><body><div id="card">
<div class="top"><h1>{html.escape(TITLE)}</h1><div class="lead">{html.escape(LEAD)}</div>{churn_box_html(today)}</div>
{''.join(parts)}
</div></body></html>"""


# ------------------------------------------------------------ churn card ----

CHURN_TITLE = "Verizon Wireless Churn Tiers"
CHURN_LEAD = ("One 30-day churn rate for the office sets what every NEW PORT-IN smartphone pays for a 4-week block of sales weeks. "
              "Credico scores it on lines that show an APPROVAL date inside a fixed window about two months back, "
              "and counts a line as churn when it disconnects within 30 days of activating.")


def office_windows(today: Optional[dt.date] = None) -> List[dict]:
    """The three Credico blocks that matter now, as dicts: label, sales weeks,
    approval window, approved lines, dropped within 30 days, rate, tier,
    still-inside-30-days count. Off the live Verizon Order Log tab."""
    from automations.recruiting_report.fill import _retry, open_by_key
    from automations.verizon_office import order_log_tab as OL
    today = today or dt.date.today()
    rows = _retry(lambda: open_by_key(OL.PROD_SHEET_ID).worksheet(OL.TAB).get_all_values())
    if not rows:
        return []
    col = {h: i for i, h in enumerate(rows[0])}

    def d(s):
        try:
            return dt.datetime.strptime(s, "%m/%d/%Y").date()
        except Exception:  # noqa: BLE001
            return None
    week_start = C.sales_week(today)[0]
    blocks = [b for b in C.CHURN_CALENDAR if b[0] <= week_start]
    if not blocks:
        return []
    cur = blocks[-1]
    all_blocks = list(C.CHURN_CALENDAR)
    idx = all_blocks.index(cur)
    out = []
    for label, (start, w0, w1) in (("Paying now", cur),) + tuple(
            (lab, all_blocks[idx + k]) for k, lab in ((1, "Next block"), (2, "After that")) if idx + k < len(all_blocks)):
        end = start + dt.timedelta(days=27)
        base = [r for r in rows[1:] if d(r[col["Activation Date"]]) and d(r[col["Approval Date"]]) and w0 <= d(r[col["Approval Date"]]) <= w1]
        gone = [r for r in base if r[col["Line Status"]] == "Disconnected" and d(r[col["Cancel Date"]])
                and (d(r[col["Cancel Date"]]) - d(r[col["Activation Date"]])).days <= 30]
        inside = [r for r in base if r[col["Line Status"]] != "Disconnected" and (today - d(r[col["Activation Date"]])).days < 30]
        if len(base) < C.NEUTRAL_UNTIL_ACTIVATIONS:
            tier, rate = C.NEUTRAL_TIER, None
        else:
            rate = len(gone) / len(base)
            tier = next(t for ceil, t in C.CHURN_TIERS if rate < ceil)
        out.append(dict(label=label, sales="%d/%d – %d/%d" % (start.month, start.day, end.month, end.day),
                        window="%d/%d – %d/%d" % (w0.month, w0.day, w1.month, w1.day), approved=len(base),
                        dropped=len(gone), rate=rate, tier=tier, inside=len(inside), final=(label == "Paying now")))
    return out


def churn_html(windows: List[dict], today: Optional[dt.date] = None) -> str:
    """The churn tiers in the comp grid's own card (Carlos 2026-12-06: "do we
    have something for the churn tiers that looks nice like the comp grid?")."""
    today = today or dt.date.today()
    now_tier = next((w["tier"] for w in windows if w["final"]), None)
    trs = ["<tr><th>Tier</th><th>Office 0–30 day churn</th><th>New port-in smartphone</th><th></th></tr>"]
    for t in range(1, 9):
        mark = "◀ paying now" if t == now_tier else ""
        trs.append(f'<tr style="background:{_TIER_TINT[t]}"><td>Tier {t}{" (neutral)" if t == C.NEUTRAL_TIER else ""}</td>'
                   f'<td>{TIER_BANDS[t]}</td><td class="money">${C.PORT_TIER_PAY[t]}</td><td class="mark">{mark}</td></tr>')
    grid = "<table>" + "".join(trs) + "</table>"
    wrs = ["<tr><th>Block</th><th>Sales weeks</th><th>Scored on approvals</th><th>Approved lines</th>"
           "<th>Dropped within 30 days</th><th>Churn</th><th>Tier</th><th>$ / port line</th><th>Still inside 30 days</th></tr>"]
    for w in windows:
        rate = ("%.1f%%" % (100 * w["rate"])) if w["rate"] is not None else "under %d lines — neutral" % C.NEUTRAL_UNTIL_ACTIVATIONS
        note = "" if w["final"] else " — can still move"
        wrs.append(f'<tr style="background:{_TIER_TINT[w["tier"]]}"{" class=now" if w["final"] else ""}>'
                   f'<td>{html.escape(w["label"])}</td><td>{w["sales"]}</td><td>{w["window"]}</td><td>{w["approved"]}</td>'
                   f'<td>{w["dropped"]}</td><td><b>{rate}</b></td><td>Tier {w["tier"]}</td><td class="money">${C.PORT_TIER_PAY[w["tier"]]}</td>'
                   f'<td>{w["inside"]}{note}</td></tr>')
    wins = "<table>" + "".join(wrs) + "</table>"
    day = today.strftime("%-m/%-d/%Y") if sys.platform != "win32" else today.strftime("%#m/%#d/%Y")
    return f"""<html><head><style>
body{{margin:0;background:#fff;font-family:-apple-system,Helvetica,Arial,sans-serif;color:{INK}}}
#card{{padding:0 0 22px;display:inline-block;width:1180px;text-align:center}}
.top{{background:{RED};color:#fff;padding:22px 30px 18px}} h1{{font:800 26px/1.2 Georgia,serif;margin:0;letter-spacing:.01em}}
.lead{{font-size:13px;color:#ffe3e3;margin:8px auto 0;max-width:1000px}}
h2{{font-size:14px;margin:22px 0 8px;color:{RED_DARK};letter-spacing:.04em;text-transform:uppercase}}
table{{border-collapse:collapse;margin:0 auto}} th{{background:{RED};color:#fff;font-size:12.5px;padding:8px 18px;border:1px solid {RED_DARK}}}
td{{border:1px solid #d6d9de;padding:7px 18px;text-align:center;font-size:13.5px;font-weight:600}}
td.money{{color:{RED_DARK};font-weight:800;font-size:14.5px}} td.mark{{color:{RED_DARK};font-weight:800;min-width:110px}}
tr.now td{{font-weight:800}}
.note{{font-size:11.5px;color:#555;margin:6px auto 0;max-width:1000px}}
.foot{{font-size:11px;color:#777;margin:14px auto 0;max-width:1000px}}
</style></head><body><div id="card">
<div class="top"><h1>{html.escape(CHURN_TITLE)}</h1><div class="lead">{html.escape(CHURN_LEAD)}</div></div>
<h2>Churn tier → pay per new port-in smartphone</h2>{grid}
<div class="note">Every other line (new no-port, CPO, BYOD) pays a flat ${C.FLAT_LINE} whatever the tier. A new office sits at Tier 4 until it has {C.NEUTRAL_UNTIL_ACTIVATIONS} approved activations in the window.</div>
<h2>Where the office sits — as of {day}</h2>{wins}
<div class="note">Approved lines = lines with a Credico approval date inside the window. Dropped = disconnected within 30 days of activating. "Still inside 30 days" = approved lines that could still drop and move the rate.</div>
<div class="foot">Source: Verizon Wireless SOW Schedule A (6.16.26) Table 1 and Churn Schedule Wireless 2026 (v1.13.26), via the Verizon Order Log tab (Credico's Daily Sales Verification).</div>
</div></body></html>"""


def churn_png(out: Path, today: Optional[dt.date] = None) -> Path:
    from automations.tableau_screenshots.email_tracker import _screenshot_html
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    return _screenshot_html(churn_html(office_windows(today), today), out)


def render_png(out: Path, status: Optional[List[str]] = None, today: Optional[dt.date] = None) -> Path:
    from automations.tableau_screenshots.email_tracker import _screenshot_html
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    return _screenshot_html(render_html(office_status(today) if status is None else status, today), out)


# ----------------------------------------------------------------- sheet ----

def grid(status: List[str]) -> Tuple[List[List[str]], dict]:
    """The tab as rows + marks for formatting."""
    W = 5
    g: List[List[str]] = []
    marks = {"title": [], "headers": [], "notes": [], "tables": []}

    def row(vals=(), at=0):
        r = [""] * W
        for i, v in enumerate(vals):
            r[at + i] = str(v)
        g.append(r)
        return len(g)
    marks["title"].append(row([TITLE]))
    marks["notes"].append(row([LEAD]))
    row()
    for heading, rows, note in tables():
        marks["headers"].append(row([heading]))
        first = len(g) + 1
        for i, r in enumerate(rows):
            n = row(r)
            if i == 0:
                marks["headers"].append(n)
        marks["tables"].append((first, len(g), len(rows[0])))
        if note:
            marks["notes"].append(row([note]))
        row()
    return g, marks


def write_tab(sheet_id: str = SHEET_ID, status: Optional[List[str]] = None, log=print) -> int:
    import gspread
    from automations.recruiting_report.fill import _retry, open_by_key
    status = office_status() if status is None else status
    g, marks = grid(status)
    sh = open_by_key(sheet_id)
    try:
        ws = sh.worksheet(TAB)
    except gspread.WorksheetNotFound:
        ws = _retry(lambda: sh.add_worksheet(title=TAB, rows=max(60, len(g) + 10), cols=5))
    _retry(lambda: ws.resize(rows=max(60, len(g) + 10), cols=5))
    _retry(lambda: ws.clear())
    _retry(lambda: ws.update(g, "A1", value_input_option="RAW"))
    sid = ws.id
    NAVY, LIGHT = (0.80, 0.02, 0.04), (1.0, 0.95, 0.95)       # Verizon red

    def rng(r0, r1, c0, c1):
        return {"sheetId": sid, "startRowIndex": r0, "endRowIndex": r1, "startColumnIndex": c0, "endColumnIndex": c1}
    solid = {"style": "SOLID", "width": 1, "color": {"red": 0, "green": 0, "blue": 0}}
    reqs = [{"repeatCell": {"range": rng(0, len(g) + 5, 0, 5), "cell": {"userEnteredFormat": {
                "backgroundColor": {"red": 1, "green": 1, "blue": 1}, "wrapStrategy": "WRAP", "verticalAlignment": "MIDDLE",
                "horizontalAlignment": "CENTER", "textFormat": {"bold": False, "italic": False, "fontSize": 10, "foregroundColor": {"red": 0, "green": 0, "blue": 0}}}},
             "fields": "userEnteredFormat(backgroundColor,wrapStrategy,verticalAlignment,horizontalAlignment,textFormat)"}},
            {"updateBorders": {"range": rng(0, len(g) + 5, 0, 5), "top": {"style": "NONE"}, "bottom": {"style": "NONE"}, "left": {"style": "NONE"},
                               "right": {"style": "NONE"}, "innerHorizontal": {"style": "NONE"}, "innerVertical": {"style": "NONE"}}}]
    for r in marks["title"]:
        reqs.append({"mergeCells": {"range": rng(r - 1, r, 0, 5), "mergeType": "MERGE_ALL"}})
        reqs.append({"repeatCell": {"range": rng(r - 1, r, 0, 5), "cell": {"userEnteredFormat": {"backgroundColor": {"red": NAVY[0], "green": NAVY[1], "blue": NAVY[2]},
                     "horizontalAlignment": "CENTER", "textFormat": {"bold": True, "fontSize": 13, "foregroundColor": {"red": 1, "green": 1, "blue": 1}}}},
                     "fields": "userEnteredFormat(backgroundColor,horizontalAlignment,textFormat)"}})
    for r in marks["notes"]:
        reqs.append({"mergeCells": {"range": rng(r - 1, r, 0, 5), "mergeType": "MERGE_ALL"}})
        reqs.append({"repeatCell": {"range": rng(r - 1, r, 0, 5), "cell": {"userEnteredFormat": {"horizontalAlignment": "CENTER", "wrapStrategy": "WRAP",
                     "textFormat": {"italic": True, "fontSize": 9, "foregroundColor": {"red": 0.3, "green": 0.3, "blue": 0.3}}}},
                     "fields": "userEnteredFormat(horizontalAlignment,wrapStrategy,textFormat)"}})
        reqs.append({"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "ROWS", "startIndex": r - 1, "endIndex": r},
                                                   "properties": {"pixelSize": 44}, "fields": "pixelSize"}})
    for r in marks["headers"]:
        width = 5
        reqs.append({"repeatCell": {"range": rng(r - 1, r, 0, width), "cell": {"userEnteredFormat": {"backgroundColor": {"red": NAVY[0], "green": NAVY[1], "blue": NAVY[2]},
                     "textFormat": {"bold": True, "foregroundColor": {"red": 1, "green": 1, "blue": 1}}}}, "fields": "userEnteredFormat(backgroundColor,textFormat)"}})
    for first, last, ncols in marks["tables"]:
        reqs.append({"updateBorders": {"range": rng(first - 1, last, 0, ncols), "top": solid, "bottom": solid, "left": solid, "right": solid,
                                       "innerHorizontal": solid, "innerVertical": solid}})
        reqs.append({"repeatCell": {"range": rng(first, last, 0, ncols), "cell": {"userEnteredFormat": {"textFormat": {"bold": True}}},
                     "fields": "userEnteredFormat.textFormat.bold"}})
        reqs.append({"repeatCell": {"range": rng(first, last, 0, 1), "cell": {"userEnteredFormat": {"backgroundColor": {"red": LIGHT[0], "green": LIGHT[1], "blue": LIGHT[2]}}},
                     "fields": "userEnteredFormat.backgroundColor"}})
        if ncols == 3 and last - first == 8:                     # the tier grid: green -> red by tier
            tints = {1: (0.85, 0.95, 0.86), 2: (0.89, 0.96, 0.90), 3: (0.95, 0.97, 0.89), 4: (1, 0.95, 0.77), 5: (1, 0.90, 0.76), 6: (1, 0.85, 0.82), 7: (1, 0.79, 0.76), 8: (1, 0.70, 0.67)}
            for t in range(1, 9):
                reqs.append({"repeatCell": {"range": rng(first + t - 1, first + t, 0, 3), "cell": {"userEnteredFormat": {"backgroundColor": {"red": tints[t][0], "green": tints[t][1], "blue": tints[t][2]}}},
                             "fields": "userEnteredFormat.backgroundColor"}})
    for c, px in ((0, 300), (1, 150), (2, 230), (3, 300), (4, 150)):
        reqs.append({"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": c, "endIndex": c + 1},
                                                   "properties": {"pixelSize": px}, "fields": "pixelSize"}})
    _retry(lambda: sh.batch_update({"requests": reqs}))
    log("[payout] '%s' tab written on %s (%d rows)" % (TAB, sh.title, len(g)))
    return len(g)


# ------------------------------------------------------------ google doc ----

def _docs_token() -> str:
    import json
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    d = json.loads(GDOCS_TOKEN.read_text())
    creds = Credentials.from_authorized_user_info(d, d.get("scopes"))
    creds.refresh(Request())
    return creds.token


def write_doc(status: Optional[List[str]] = None, doc_id: str = DOC_ID, tab_id: str = DOC_TAB_ID, log=print) -> bool:
    """Append the payout section (heading, lead, the three tables with their
    notes, the status lines) at the END of the doc tab. Tables are built the
    way the Docs API wants: insert the table, then fill cells back-to-front so
    earlier indexes never shift."""
    import requests
    status = office_status() if status is None else status
    token = _docs_token()
    hdr = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    base = "https://docs.googleapis.com/v1/documents/%s" % doc_id

    def doc():
        r = requests.get(base + "?includeTabsContent=true", headers=hdr, timeout=60)
        r.raise_for_status()
        return r.json()

    def tab_body(j):
        for t in j.get("tabs", []):
            if t["tabProperties"]["tabId"] == tab_id:
                return t["documentTab"]["body"]["content"]
            for c in t.get("childTabs", []):
                if c["tabProperties"]["tabId"] == tab_id:
                    return c["documentTab"]["body"]["content"]
        raise RuntimeError("doc tab %s not found" % tab_id)

    def end_index(j):
        return tab_body(j)[-1]["endIndex"] - 1

    def batch(reqs):
        r = requests.post(base + ":batchUpdate", headers=hdr, json={"requests": reqs}, timeout=60)
        if not r.ok:
            raise RuntimeError("docs batchUpdate %s: %s" % (r.status_code, r.text[:300]))
        return r.json()

    loc = lambda i: {"index": i, "tabId": tab_id}  # noqa: E731
    # 1. heading + lead
    j = doc()
    i = end_index(j)
    text = "\n" + TITLE + "\n" + LEAD + "\n"
    batch([{"insertText": {"location": loc(i), "text": text}},
           {"updateParagraphStyle": {"range": {"startIndex": i + 1, "endIndex": i + 1 + len(TITLE), "tabId": tab_id},
                                     "paragraphStyle": {"namedStyleType": "HEADING_1"}, "fields": "namedStyleType"}}])
    # 2. each table: heading line, then the table, then cells, then note
    for heading, rows, note in tables():
        j = doc(); i = end_index(j)
        batch([{"insertText": {"location": loc(i), "text": heading + "\n"}},
               {"updateTextStyle": {"range": {"startIndex": i, "endIndex": i + len(heading), "tabId": tab_id},
                                    "textStyle": {"bold": True}, "fields": "bold"}}])
        j = doc(); i = end_index(j)
        batch([{"insertTable": {"rows": len(rows), "columns": len(rows[0]), "location": loc(i)}}])
        # find the table we just made (the last table in the tab) and fill it back-to-front
        j = doc()
        tbl = [el for el in tab_body(j) if "table" in el][-1]["table"]
        cells = []
        for ri, trow in enumerate(tbl["tableRows"]):
            for ci, cell in enumerate(trow["tableCells"]):
                cells.append((cell["content"][0]["startIndex"], rows[ri][ci], ri == 0))
        reqs = []
        for start, val, is_hdr in sorted(cells, key=lambda c: -c[0]):
            if val:
                reqs.append({"insertText": {"location": loc(start), "text": val}})
                if is_hdr:
                    reqs.append({"updateTextStyle": {"range": {"startIndex": start, "endIndex": start + len(val), "tabId": tab_id},
                                                     "textStyle": {"bold": True}, "fields": "bold"}})
        if reqs:
            batch(reqs)
        if note:
            j = doc(); i = end_index(j)
            batch([{"insertText": {"location": loc(i), "text": note + "\n"}},
                   {"updateTextStyle": {"range": {"startIndex": i, "endIndex": i + len(note), "tabId": tab_id},
                                        "textStyle": {"italic": True, "fontSize": {"magnitude": 9, "unit": "PT"}}, "fields": "italic,fontSize"}}])
    if status:
        j = doc(); i = end_index(j)
        text = "Where the office sits (approval-date windows, off the Verizon Order Log, %s):\n" % dt.date.today().strftime("%m/%d/%Y") + "\n".join("• " + s for s in status) + "\n"
        batch([{"insertText": {"location": loc(i), "text": text}}])
    log("[payout] section appended to the B2B Vantura doc tab %s" % tab_id)
    return True


def _rgb(hexstr: str) -> dict:
    h = hexstr.lstrip("#")
    return {"color": {"rgbColor": {"red": int(h[0:2], 16) / 255, "green": int(h[2:4], 16) / 255, "blue": int(h[4:6], 16) / 255}}}


def style_doc(tab_id: str = DOC_TAB_ID, doc_id: str = DOC_ID, log=print) -> int:
    """Colour the tab the way the PNG is coloured (Carlos 2026-11-15: "you
    added on to the B2B Vantura doc with no coloring whatsoever"): the title
    red and centered, every table's header row Verizon red with white bold
    text, the tier rows tinted green -> red, the bonus row yellow, money
    cells dark red, every cell centered. Styles the LAST three tables of the
    tab in place, so it can be re-run."""
    import requests
    token = _docs_token()
    hdr = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    base = "https://docs.googleapis.com/v1/documents/%s" % doc_id
    j = requests.get(base + "?includeTabsContent=true", headers=hdr, timeout=60).json()
    body = None
    for t in j.get("tabs", []):
        if t["tabProperties"]["tabId"] == tab_id:
            body = t["documentTab"]["body"]["content"]
    if body is None:
        raise RuntimeError("tab %s not found" % tab_id)
    reqs = []
    # title + headings: red, centered; every paragraph centered
    for el in body:
        if "paragraph" not in el:
            continue
        txt = "".join(e.get("textRun", {}).get("content", "") for e in el["paragraph"]["elements"]).strip()
        rng = {"startIndex": el["startIndex"], "endIndex": el["endIndex"], "tabId": tab_id}
        reqs.append({"updateParagraphStyle": {"range": rng, "paragraphStyle": {"alignment": "CENTER"}, "fields": "alignment"}})
        if txt == TITLE:
            reqs.append({"updateTextStyle": {"range": rng, "textStyle": {"bold": True, "fontSize": {"magnitude": 20, "unit": "PT"},
                                             "foregroundColor": _rgb(RED)}, "fields": "bold,fontSize,foregroundColor"}})
        elif txt.startswith(("NEW PORT-IN", "REP TIER BONUS", "EVERYTHING ELSE")):
            reqs.append({"updateTextStyle": {"range": rng, "textStyle": {"bold": True, "foregroundColor": _rgb(RED_DARK)}, "fields": "bold,foregroundColor"}})
    tables = [el for el in body if "table" in el][-3:]
    for el in tables:
        tbl = el["table"]
        start = {"index": el["startIndex"], "tabId": tab_id}
        n_rows, n_cols = len(tbl["tableRows"]), len(tbl["tableRows"][0]["tableCells"])
        is_tier = n_cols == 3 and n_rows == 9
        is_bonus = n_rows == 2 and n_cols == 5

        def cell_style(r, c, bg):
            return {"updateTableCellStyle": {"tableRange": {"tableCellLocation": {"tableStartLocation": start, "rowIndex": r, "columnIndex": c},
                                                            "rowSpan": 1, "columnSpan": 1},
                                             "tableCellStyle": {"backgroundColor": _rgb(bg)}, "fields": "backgroundColor"}}
        for r, trow in enumerate(tbl["tableRows"]):
            for c, cell in enumerate(trow["tableCells"]):
                crng = {"startIndex": cell["startIndex"], "endIndex": cell["endIndex"] - 1, "tabId": tab_id}
                txt = "".join("".join(e.get("textRun", {}).get("content", "") for e in p2.get("paragraph", {}).get("elements", [])) for p2 in cell["content"]).strip()
                reqs.append({"updateParagraphStyle": {"range": crng, "paragraphStyle": {"alignment": "CENTER"}, "fields": "alignment"}})
                if r == 0:
                    reqs.append(cell_style(r, c, RED))
                    reqs.append({"updateTextStyle": {"range": crng, "textStyle": {"bold": True, "foregroundColor": _rgb("#ffffff")}, "fields": "bold,foregroundColor"}})
                    continue
                if is_tier:
                    reqs.append(cell_style(r, c, _TIER_TINT[r]))
                elif is_bonus:
                    reqs.append(cell_style(r, c, "#fff3c4"))
                bold = True
                color = RED_DARK if txt.startswith(("$", "+$")) else "#1b1b1b"
                if txt:
                    reqs.append({"updateTextStyle": {"range": crng, "textStyle": {"bold": bold, "foregroundColor": _rgb(color)}, "fields": "bold,foregroundColor"}})
    r = requests.post(base + ":batchUpdate", headers=hdr, json={"requests": reqs}, timeout=120)
    if not r.ok:
        raise RuntimeError("docs batchUpdate %s: %s" % (r.status_code, r.text[:400]))
    log("[payout] doc tab %s styled (%d request(s), %d table(s))" % (tab_id, len(reqs), len(tables)))
    return len(reqs)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--png", action="store_true")
    ap.add_argument("--churn-png", action="store_true", help="the churn tiers card -> output/verizon_office/verizon_churn_tiers.png")
    ap.add_argument("--write-tab", action="store_true")
    ap.add_argument("--sheet-id", default=SHEET_ID)
    ap.add_argument("--doc", action="store_true")
    ap.add_argument("--doc-tab", default=DOC_TAB_ID, help="the B2B Vantura doc tab to append to")
    ap.add_argument("--style-doc", action="store_true", help="colour the doc tab's title and tables in place")
    ap.add_argument("--no-status", action="store_true", help="skip the live 'where the office sits' lines")
    a = ap.parse_args(argv)
    status = [] if a.no_status else office_status()
    for s in status:
        print("  " + s)
    if a.png:
        print("✓ %s" % render_png(ROOT / "output" / "verizon_office" / "verizon_payout.png", status))
    if a.write_tab:
        write_tab(a.sheet_id, status)
    if a.doc:
        write_doc(status, tab_id=a.doc_tab)
    if a.style_doc:
        style_doc(a.doc_tab)
    if a.churn_png:
        print("✓ %s" % churn_png(ROOT / "output" / "verizon_office" / "verizon_churn_tiers.png"))
    if not (a.png or a.write_tab or a.doc or a.style_doc or a.churn_png):
        for heading, rows, note in tables():
            print("\n" + heading)
            for r in rows:
                print("   " + " | ".join(r))
            if note:
                print("   (" + note + ")")
    return 0


if __name__ == "__main__":
    sys.exit(main())
