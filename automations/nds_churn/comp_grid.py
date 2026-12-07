"""The AT&T (NDS) comp grid as one picture.

Carlos 2026-12-06, holding up the Verizon comp grid card: "these are verizons.
way easier to read. are you able to make ours easier to read and understand".
Same card as verizon_office/payout.py, in AT&T blue:

  * NON-BYODs / BYODs: $ per activated port line by the office's 0-30 day churn
    tier (row) x 90-day churn tier (column) -- Schedule A charts 2 and 4 out of
    comp.py -- best -> worst so the top-left cell pays the most, tinted green
    (both tiers good) -> red (both bad).
  * Under each grid an OFFICE CHURN table: "Paying now" = the latest Churn
    Notice (comp.NOTICE) and "Today" = the NDS CHURN tab's live 0-30 box row
    (the 06:00 nds_churn write, port phone lines, reconciled to Tableau) -> the
    tier that rate lands in -> its $.
  * The rep tier bonus (+ its DQ line) and "everything else".

Carlos's calls on 12/6: the grids stay big and the churn tables go UNDER them
("the NON byod and BYOd boxs got made smaller i don't like that"); no grey
lead, no "how to read it" note, no INFP -$20 / auto Tier 3-3 / clawback lines
("remove this in the gray"); headings just "NON-BYODs" / "BYODs".

Sent with the 9am rep order-log DMs on Mondays and Fridays (nds_metrics
--rep-shot ... --daily; Carlos 12/6: "Every monday and friday include this comp
grid with the rep order log to the rep"). The B2B Vantura doc's 'NDS Payout'
tab holds the same grids as native tables (no churn tables -- those change
daily).

    python -m automations.nds_churn.comp_grid            # -> output/nds_churn/att_comp_grid.png
Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from automations.nds_churn import comp

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "output" / "nds_churn"
TITLE = "AT&T Comp Grid"
BLUE, BLUE_DARK, INK = "#0568ae", "#00396b", "#1b1b1b"
# tier sum (0-30 tier + 90-day tier, 8 = both best) -> cell tint
TINT = {8: "#cdeccf", 7: "#e1f3e2", 6: "#f1f8e2", 5: "#fff3c4", 4: "#ffe6c2", 3: "#ffd3cc", 2: "#ffb8b0"}

# The band labels, best tier first -- the notice's own bounds (test_comp_grid
# checks them against comp's band lists).
NB_30 = [("0 – 2.20%", 4), ("2.21 – 4.85%", 3), ("4.86 – 7.50%", 2), ("7.51%+", 1)]
NB_90 = [("0 – 8%", 4), ("8.01 – 11%", 3), ("11.01 – 14%", 2), ("14.01%+", 1)]
BY_30 = [("0 – 5.5%", 4), ("5.51 – 10.5%", 3), ("10.51 – 15%", 2), ("15.01%+", 1)]
BY_90 = [("0 – 15.5%", 4), ("15.51 – 23%", 3), ("23.01 – 30%", 2), ("30.01%+", 1)]

# Our first NDS activations are from October 2026 (12/6: nothing 61+ days old
# on Tableau's churn view), so nothing sits in Smart Circle's 90-day window
# (lines 90-120 days old) before this date: until then the 90-day half of
# "today" is the auto Tier 3 (19 or fewer activations in the window). After it
# the card falls back to the notice's own 90-day tier -- revisit then.
NO_90_DAY_LINES_BEFORE = dt.date(2027, 1, 6)
AUTO_90_TIER = comp.split_tier(comp.AUTO_TIER)[1]

BONUS = [["< 4 orders", "4 orders", "5–6 orders", "7–8 orders", "9+ orders"],
         ["$0", "$30", "$50", "$75", "$110"]]
DQ = ("DQ: 0–30 day churn over %d%% (with %d+ activations) or activation rate under %d%% (with %d+ sales)."
      % (comp.DNQ_CHURN_PCT, comp.DNQ_CHURN_MIN_ACTIVATIONS, comp.DNQ_ACT_RATE_PCT, comp.DNQ_ACT_RATE_MIN_SALES))
EVERYTHING_ELSE = [
    ["Item", "Pay", "Add-on", "Pay"],
    ["New line — no port", "$25", "Unlimited Premium plan", "+$15"],
    ["Wireless upgrade", "$30", "Unlimited Extra plan", "+$10"],
    ["Tablet / wearable (non-BYOD)", "$25", "Next Up", "+$15"],
    ["Internet Air — no Auto Bill Pay", "$83", "Protect Advantage — 1 device", "+$15"],
    ["Internet Air — with Auto Bill Pay", "$113", "Protect Advantage — 4 devices", "+$50"],
    ["Port from a VoIP carrier", "$0", "Phone line + Air together (OOF bundle)", "+$25"],
    ["Line disconnected the same week", "$0", "", ""],
]


# ------------------------------------------------------------- the numbers --

def office_today(log=print) -> Optional[Dict[str, Tuple[int, int]]]:
    """{'non_byod': (disconnects, activations), 'byod': (...)} off the NDS CHURN
    tab's top box (All Wireless = non-BYOD phones, BYODs), or None when the tab
    can't be read -- the card then ships without a "Today" number."""
    try:
        from automations.nds_churn import sheet as S
        from automations.recruiting_report.fill import _retry, open_by_key
        rows = _retry(lambda: open_by_key(S.SHEET_ID).worksheet(S.TAB).get(
            "A%d:C%d" % (S.BOX_FIRST_ROW, S.BOX_LAST_ROW)))
        label = dict(S.BOX_ROWS)
        want = {"non_byod": label["wireless"], "byod": label["byod"]}
        got: Dict[str, Tuple[int, int]] = {}
        for r in rows or []:
            r = list(r) + ["", "", ""]
            for key, name in want.items():
                if r[0].strip() == name:
                    got[key] = (int(str(r[1]).replace(",", "") or 0), int(str(r[2]).replace(",", "") or 0))
        if set(got) != set(want):
            log("[comp-grid] NDS CHURN box rows missing (%s) -- no 'Today' row" % sorted(set(want) - set(got)))
            return None
        return got
    except Exception as e:  # noqa: BLE001 -- the grid still ships without it
        log("[comp-grid] NDS CHURN tab unreadable (%s: %s) -- no 'Today' row" % (type(e).__name__, str(e)[:120]))
        return None


def churn_box(byod: bool, today_counts: Optional[Tuple[int, int]], today: dt.date) -> dict:
    """What the office churn table under one grid shows."""
    now_code = comp.NOTICE["byod" if byod else "non_byod"]
    box = {"title": "OFFICE CHURN — %s" % ("BYODs" if byod else "NON-BYODs"),
           "now_code": now_code, "now_pay": comp.payout(now_code, byod)[0],
           "notice": "Churn Notice %s" % _md(dt.date.fromisoformat(comp.NOTICE["effective"])),
           "rate": None, "today_90": None, "today_code": None, "today_pay": None}
    if today_counts and today_counts[1] > 0:
        disc, act = today_counts
        pct = 100.0 * disc / act
        t30 = comp.tier_for(pct, comp.BYOD_0_30 if byod else comp.NONBYOD_0_30)
        if today < NO_90_DAY_LINES_BEFORE:
            t90, box["today_90"] = AUTO_90_TIER, "none yet"
        else:
            t90, box["today_90"] = comp.notice_90(byod), "per notice"
        code = "%d-%d" % (t30, t90)
        box.update(rate="%.1f%%" % pct, today_code=code, today_pay=comp.payout(code, byod)[0])
    return box


def _md(d: dt.date) -> str:
    return "%d/%d" % (d.month, d.day)


# --------------------------------------------------------------------- html --

def _grid(title: str, rows30, cols90, byod: bool, box: dict, today: dt.date) -> str:
    head = ('<tr><th class="corner" rowspan="2">0–30 day churn</th><th colspan="4">90-day churn &rarr;</th></tr><tr>'
            + "".join('<th>%s<span>Tier %d</span></th>' % (b, t) for b, t in cols90) + "</tr>")
    body = []
    for band, t30 in rows30:
        cells = "".join('<td class="money" style="background:%s">$%d</td>'
                        % (TINT[t30 + t90], comp.payout("%d-%d" % (t30, t90), byod)[0]) for _b, t90 in cols90)
        body.append('<tr><td class="lab">%s<span>Tier %d</span></td>%s</tr>' % (band, t30, cells))
    return ('<div class="half"><h2 class="kind">%s</h2><table class="grid">%s%s</table>%s</div>'
            % (title, head, "".join(body), _box_html(box, today)))


def _box_html(b: dict, today: dt.date) -> str:
    if b["rate"] is None:
        today_row = '<tr><td class="l">Today</td><td colspan="4" class="src">not available</td></tr>'
        note = ""
    else:
        today_row = ('<tr><td class="l">Today</td><td><b>%s</b></td><td>%s</td><td>%s</td><td class="m">$%d</td></tr>'
                     % (b["rate"], b["today_90"], b["today_code"], b["today_pay"]))
        note = ("today = NDS churn report %s · no 90-day lines yet = Tier %d" % (_md(today), AUTO_90_TIER)
                if b["today_90"] == "none yet" else "today = NDS churn report %s" % _md(today))
    return ('<div class="churnbox"><div class="cb-t">%s</div><table>'
            '<tr><th></th><th>0–30 day</th><th>90-day</th><th>Tier</th><th>Port line</th></tr>'
            '<tr><td class="l">Paying now</td><td colspan="2" class="src">%s</td><td>%s</td><td class="m">$%d</td></tr>'
            '%s</table>%s</div>'
            % (b["title"], b["notice"], b["now_code"], b["now_pay"], today_row,
               ('<div class="cb-n">%s</div>' % note) if note else ""))


def _table(rows: Sequence[Sequence[str]], row_cls: str = "", tcls: str = "") -> str:
    out = []
    for i, r in enumerate(rows):
        if i == 0:
            out.append("<tr>" + "".join("<th>%s</th>" % html.escape(c) for c in r) + "</tr>")
            continue
        out.append('<tr class="%s">' % row_cls + "".join(
            '<td class="%s">%s</td>' % ("money" if c.startswith(("$", "+$")) else "", html.escape(c)) for c in r)
            + "</tr>")
    return '<table class="%s">%s</table>' % (tcls, "".join(out))


def page_html(today: Optional[dt.date] = None, counts: Optional[dict] = None) -> str:
    """The whole card. `counts` = office_today() (None = no "Today" row)."""
    today = today or dt.date.today()
    counts = counts or {}
    grids = (_grid("NON-BYODs", NB_30, NB_90, False, churn_box(False, counts.get("non_byod"), today), today)
             + _grid("BYODs", BY_30, BY_90, True, churn_box(True, counts.get("byod"), today), today))
    return f"""<html><head><meta charset="utf-8"><style>
body{{margin:0;background:#fff;font-family:-apple-system,Helvetica,Arial,sans-serif;color:{INK}}}
#card{{padding:0 0 24px;display:inline-block;width:1300px;text-align:center}}
.top{{background:{BLUE};color:#fff;padding:22px 30px 18px}} h1{{font:800 26px/1.2 Georgia,serif;margin:0;letter-spacing:.01em}}
h2{{font-size:14px;margin:22px 0 8px;color:{BLUE_DARK};letter-spacing:.04em;text-transform:uppercase}}
h2.kind{{text-transform:none;font-size:19px;margin-bottom:10px}}
.halves{{display:flex;justify-content:center;align-items:flex-start;gap:40px}}
table{{border-collapse:collapse;margin:0 auto}} th{{background:{BLUE};color:#fff;font-size:12.5px;padding:8px 18px;border:1px solid {BLUE_DARK}}}
td{{border:1px solid #d6d9de;padding:7px 18px;text-align:center;font-size:13.5px;font-weight:600}}
td.money{{color:{BLUE_DARK};font-weight:800;font-size:14.5px}} tr.bonus td{{background:#fff3c4}}
th span,td.lab span{{display:block;font-size:10.5px;font-weight:600;opacity:.85;margin-top:1px}}
table.grid th{{padding:9px 14px;min-width:84px;font-size:14.5px}} table.grid th.corner{{min-width:116px}} table.grid th span{{font-size:12px}}
table.grid td{{padding:13px 14px}} table.grid td.lab{{background:#eef4fa;font-size:15.5px}}
table.grid td.lab span{{color:#555;font-size:12px}} table.grid td.money{{font-size:23px}}
table.wide{{width:1224px}} table.wide td{{font-size:15px;padding:9px 14px}} table.wide td.money{{font-size:16.5px}}
.churnbox{{display:inline-block;margin-top:12px;background:#fff;color:{INK};border:2px solid {BLUE};border-radius:8px;padding:6px 10px 6px;text-align:center}}
.churnbox .cb-t{{font-size:11.5px;font-weight:800;color:{BLUE_DARK};letter-spacing:.04em;margin-bottom:4px}}
.churnbox table{{margin:0}} .churnbox th{{font-size:12px;padding:5px 10px;white-space:nowrap}} .churnbox td{{font-size:14px;padding:5px 11px;font-weight:600;white-space:nowrap}}
.churnbox td.l{{text-align:left}} .churnbox td.m{{color:{BLUE_DARK};font-weight:800}} .churnbox td.src{{font-size:10.5px;color:#555;font-weight:600}}
.churnbox .cb-n{{font-size:10px;color:#666;margin-top:3px}}
.note{{font-size:11.5px;color:#555;margin:8px auto 0;max-width:1000px}}
</style></head><body><div id="card">
<div class="top"><h1>{html.escape(TITLE)}</h1></div>
<div class="halves">{grids}</div>
<h2>Rep tier bonus — per line activated, by the rep's orders that week</h2>{_table(BONUS, row_cls="bonus")}
<div class="note">{html.escape(DQ)}</div>
<h2>Everything else</h2>{_table(EVERYTHING_ELSE, tcls="wide")}
</div></body></html>"""


def render_png(out: Optional[Path] = None, today: Optional[dt.date] = None, log=print) -> Path:
    """Draw the card with today's office churn -> the PNG path."""
    from automations.tableau_screenshots.email_tracker import _screenshot_html
    today = today or dt.date.today()
    out = Path(out or OUT_DIR / ("att_comp_grid_%s.png" % today.isoformat()))
    out.parent.mkdir(parents=True, exist_ok=True)
    counts = office_today(log=log)
    if counts:
        log("[comp-grid] today: Non-BYOD %d/%d, BYOD %d/%d" % (counts["non_byod"] + counts["byod"]))
    _screenshot_html(page_html(today, counts), out)
    log("[comp-grid] drew %s" % out)
    return out


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--out", default=None, help="PNG path (default output/nds_churn/att_comp_grid_<date>.png)")
    a = ap.parse_args(argv)
    print(render_png(Path(a.out) if a.out else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
