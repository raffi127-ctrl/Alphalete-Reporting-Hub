"""Carlos's ad ranking page: HTML, then a picture for the morning PDF.

The layout and colors are the ones Carlos settled on 2026-12-17:
  * ranked by cost per 2nd round booked, cost per hire beside it;
  * 2nds showed: 60%+ green, 50-59% yellow, under 50% red ("For second round
    show, 50% ... yellow. 60% is green. Anything under 50% is red");
  * Hires booked of offered and Showed / scheduled: 70%+ green, 60-69% yellow,
    under 60% red (he left those colors to me: Raf's targets are 70% offers
    accepted and 60% new starts showing);
  * gray when fewer than 3 people;
  * "Scheduled to start" = first days still ahead;
  * closed ads stay, grayed, with "closed" in the budget column; Kinetic
    (Raf pays) in its own table; ads under a week old in "Too new to rank".
"""
from __future__ import annotations  # Lucy 2 runs Python 3.9

import datetime as dt
import html
from pathlib import Path
from typing import Dict, List, Sequence

from automations.ad_ranking import build as B

# Shorter titles so the ad column fits beside eight number columns.
SHORT_TITLES = {
    "Entry Level Sales Representative – Verizon": "Entry Level Sales Rep, Verizon",
    "Verizon Sales Representative": "Verizon Sales Rep",
    "AT&T Sales Representative": "AT&T Sales Rep",
    "AT&T Sales Representative (Spanish Required)": "AT&T Sales Rep (Spanish)",
    "Event Marketing & Sales Assistant (Spanish Needed)": "Event Mktg & Sales Asst (Spanish)",
    "AT&T Wireless Associate (Spanish Required)": "AT&T Wireless Associate (Spanish)",
    "Verizon Wireless Associate (Spanish Required)": "Verizon Wireless Associate (Spanish)",
    "Customer Sales Associate – AT&T – Spanish Needed": "Customer Sales Associate, AT&T (Spanish)",
    "AT&T Account Manager (Spanish Needed)": "AT&T Account Manager (Spanish)",
    "Entry Level Sales Manager (Spanish Required)": "Entry Level Sales Manager (Spanish)",
    "Verizon Enrollment Representative - Entry Level": "Verizon Enrollment Rep",
    "Account Representative (Spanish Required)": "Account Rep (Spanish)",
    "Account Representative(Spanish Required)": "Account Rep (Spanish)",
}

CSS = """
*{box-sizing:border-box}body{margin:0;background:#fff}
.page{width:8.5in;padding:.34in .34in .28in;font:10px/1.25 -apple-system,"Helvetica Neue",Arial,sans-serif;color:#16202b;background:#fff}
h1{font-size:20px;margin:0;letter-spacing:-.2px}.sub{color:#5a6673;margin:2px 0 9px;font-size:10.5px}
h2{font-size:12.5px;margin:11px 0 3px}h2 small{font-weight:400;color:#5a6673;font-size:10px}
.b{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}.b div{border:1px solid #d5dce3;border-radius:6px;padding:6px 10px}.b div.me{background:#12324d;color:#fff;border-color:#12324d}
.b i{font-style:normal;display:block;font-size:9.5px;opacity:.8}.b b{font-size:17px;font-variant-numeric:tabular-nums}.b em{font-style:normal;font-size:11px;margin-left:6px;opacity:.85}
.w{margin:8px 0 0;background:#fdf0ec;border:1px solid #e8b8a8;border-radius:6px;padding:6px 10px;color:#7c2410;font-size:10.5px}
table{width:100%;border-collapse:collapse;table-layout:fixed;font-variant-numeric:tabular-nums}
th{font-size:8.8px;font-weight:600;color:#5a6673;text-align:right;padding:3px 5px;border-bottom:1.5px solid #16202b;vertical-align:bottom;white-space:normal}
th.l{text-align:left}td{padding:3.1px 5px;border-bottom:1px solid #e6ebf0;text-align:right;white-space:nowrap}
td.ad{text-align:left;overflow:hidden;text-overflow:ellipsis;font-size:9.6px}td.ad span{color:#5a6673;margin-left:5px;font-size:9.2px}
td.n,table.rk th:first-child{text-align:center;color:#5a6673}td.k{font-weight:700;font-size:11px}
td.sh i{font-style:normal;color:#5a6673;font-size:9px;margin-right:5px}td.z{color:#a3adb8}
b.g,b.y,b.r,b.x{display:inline-block;min-width:33px;text-align:center;border-radius:3px;padding:0 4px;font-size:10px}
b.x{background:#e3e7ec;color:#36424f}b.g{background:#bfe6c8;color:#0f4a22}b.y{background:#fbe08a;color:#5c4300}b.r{background:#f6b9ae;color:#7a1607}
tr.gone td:not(:last-child){opacity:.42}em.cl{font-style:normal;background:#e3e7ec;color:#36424f;border-radius:3px;padding:0 4px;font-size:8.8px}
table.rk tr>*:nth-child(1){width:22px}table.rk tr>*:nth-child(3){width:6.6%}table.rk tr>*:nth-child(4){width:5.3%}
table.rk tr>*:nth-child(5),table.rk tr>*:nth-child(6),table.rk tr>*:nth-child(7){width:9.9%}
table.rk tr>*:nth-child(8){width:7%}table.rk tr>*:nth-child(9){width:6.3%}table.rk tr>*:nth-child(10){width:6%}
table.nw tr>*:nth-child(1){width:41.5%}table.nw tr>*:nth-child(2){width:6.8%}table.nw tr>*:nth-child(3){width:6%}
table.nw tr>*:nth-child(4){width:6%}table.nw tr>*:nth-child(5){width:9.9%}table.nw tr>*:nth-child(6){width:9.9%}
table.nw tr>*:nth-child(7){width:6.6%}table.nw tr>*:nth-child(8){width:6.4%}
.lgs{margin-top:8px}.lg{margin:4px 0 0;font-size:10px;color:#36424f}.lg:first-child{margin-top:0}.lg b{margin:0 4px 0 0}.lg u{display:inline-block;width:124px;text-decoration:none;font-weight:700}
.f{color:#5a6673;font-size:9px;margin-top:8px}.none{color:#5a6673;font-style:italic;padding:4px 0}
"""

e = html.escape
MULTI_ZIP_CITIES = {"Dallas", "Fort Worth"}


def money(x: float) -> str:
    return "${:,.0f}".format(x)


def chip(n: int, d: int, green: int, yellow: int, none: str) -> str:
    if not d:
        return '<td class="sh"><i>%s</i></td>' % none
    p = int(100.0 * n / d + .5)
    c = "x" if d < 3 else "g" if p >= green else "y" if p >= yellow else "r"
    return '<td class="sh"><i>%d/%d</i><b class="%s">%d%%</b></td>' % (n, d, c, p)


def _city(a: Dict) -> str:
    return a["city"] + (" " + a["zip"] if a["city"] in MULTI_ZIP_CITIES else "")


def _ad(a: Dict) -> str:
    return '<td class="ad"><b>%s</b><span>%s, %s</span></td>' % (
        e(SHORT_TITLES.get(a["title"], a["title"])), e(a["account"]), e(_city(a)))


def _sched(a: Dict) -> str:
    return '<td class="%s">%d</td>' % ("z" if not a["sched"] else "", a["sched"])


def _budget(a: Dict) -> str:
    return '<em class="cl">closed</em>' if not a["live"] else money(a["budget"])


def ranked(rows: Sequence[Dict]) -> str:
    if not rows:
        return '<div class="none">none</div>'
    h = ('<tr><th>#</th><th class="l">Ad</th><th>Cost per<br>2nd booked</th><th>2nds<br>booked</th>'
         '<th>2nds showed</th><th>Hires booked<br>of offered</th><th>Showed /<br>scheduled</th>'
         '<th>Scheduled<br>to start</th><th>Cost per<br>hire</th><th>Daily<br>budget</th></tr>')
    for i, a in enumerate(rows, 1):
        c2 = money(a["spend"] / a["s2"]) if a["s2"] else "none yet"
        ch = money(a["spend"] / a["hire"]) if a["hire"] else "none yet"
        h += ('<tr%s><td class="n">%d</td>%s<td class="k">%s</td><td>%d</td>%s%s%s%s<td>%s</td><td>%s</td></tr>'
              % ('' if a["live"] else ' class="gone"', i, _ad(a), c2, a["s2"],
                 chip(a["s2s"], a["due2"], 60, 50, "none due yet"),
                 chip(a["hire"], a["off"], 70, 60, "none offered"),
                 chip(a["hs"], a["due_st"], 70, 60, "none due yet"), _sched(a), ch, _budget(a)))
    return '<table class="rk">%s</table>' % h


def too_new(rows: Sequence[Dict]) -> str:
    if not rows:
        return '<div class="none">none</div>'
    h = ('<tr><th class="l">Ad</th><th>Applicants</th><th>1sts<br>booked</th><th>2nds<br>booked</th>'
         '<th>2nds showed</th><th>Hires booked<br>of offered</th><th>Scheduled<br>to start</th>'
         '<th>Spent</th><th>Daily<br>budget</th></tr>')
    for a in rows:
        h += ('<tr%s>%s<td>%d</td><td>%d</td><td class="k">%d</td>%s%s%s<td>%s</td><td>%s</td></tr>'
              % ('' if a["live"] else ' class="gone"', _ad(a), a["apps"], a["f1"], a["s2"],
                 chip(a["s2s"], a["due2"], 60, 50, "none due yet"),
                 chip(a["hire"], a["off"], 70, 60, "none offered"), _sched(a), money(a["spend"]), _budget(a)))
    return '<table class="nw">%s</table>' % h


def _day(d: dt.date) -> str:
    return "%s, %s %d" % (d.strftime("%A"), d.strftime("%B"), d.day)


def page_html(ads: Sequence[Dict], now: dt.datetime, warnings: Sequence[str] = (),
              spend_through: str = "") -> str:
    S = B.sections(ads)
    bud = B.budgets(ads)
    mine_n, mine_b = bud["mine"]
    raf_n, raf_b = bud["raf"]
    all_n, all_b = bud["all"]
    gone = sum(1 for a in S["mine"] if not a["live"])
    held = sum(1 for a in ads if a["live"] and not a["raf"] and a["status"].lower() != "open")
    ranked_mine = [a for a in S["mine"]]
    tot_hs = sum(a["hs"] for a in ranked_mine)
    tot_due = sum(a["due_st"] for a in ranked_mine)
    yours = (" Yours together: %d/%d, %d%%." % (tot_hs, tot_due, int(100.0 * tot_hs / tot_due + .5))
             if tot_due else "")
    yday = now.date() - dt.timedelta(days=1)
    warn = "".join('<div class="w">%s</div>' % w for w in warnings)
    return """<!doctype html><meta charset=utf-8><title>Indeed ads by cost per 2nd round</title><style>%s</style>
<div class="page">
<h1>Indeed ads, ranked by cost per 2nd round booked</h1>
<div class=sub>Carlos Hidalgo, DFW &nbsp;|&nbsp; %s, %d &nbsp;|&nbsp; %s</div>
<div class=b><div class=me><i>Your ads (%d%s)</i><b>%s</b> a day<em>%s a week</em></div>
<div><i>Kinetic, Raf pays (%d)</i><b>%s</b> a day<em>%s a week</em></div>
<div><i>Everything (%d)</i><b>%s</b> a day<em>%s a week</em></div></div>
%s
<div class=lgs><div class=lg><u>2nds showed</u><b class=g>60%%+</b><b class=y>50-59%%</b><b class=r>under 50%%</b> &nbsp;Out of 2nds scheduled through yesterday.</div>
<div class=lg><u>Hires booked of offered</u><b class=g>70%%+</b><b class=y>60-69%%</b><b class=r>under 60%%</b> &nbsp;Yesterday's offers may still book. &nbsp;<b class=x>Gray</b> fewer than 3 people.</div>
<div class=lg><u>Showed / scheduled</u><b class=g>70%%+</b><b class=y>60-69%%</b><b class=r>under 60%%</b> &nbsp;First days that already came. Raf's floor is 60%%.%s</div></div>
<h2>Your ads <small>a week old or more%s</small></h2>%s
<h2>Too new to rank <small>posted in the last %d days</small></h2>%s
<h2>Kinetic <small>Raf pays for these</small></h2>%s
<div class=f>Cost = everything the ad has spent since it was posted, divided by 2nd rounds (or hires) booked. Offered = marked offered after a 2nd round, through %s. Hires booked = first day of training booked, including first days still to come. Showed / scheduled = showed up for their first day, out of hires whose first day already came. Scheduled to start = first days still to come. Bookings as of %s. %s</div>
</div>""" % (CSS, _day(now.date()), now.year, now.strftime("%-I:%M %p"),
             mine_n, ", %d flagged" % held if held else "", money(mine_b), money(mine_b * 7), raf_n, money(raf_b), money(raf_b * 7),
             all_n, money(all_b), money(all_b * 7), warn, yours,
             " &nbsp;(%d closed, grayed out)" % gone if gone else "", ranked(S["mine"]),
             B.NEW_DAYS, too_new(S["new"]), ranked(S["raf"]),
             _day(yday), now.strftime("%-I:%M %p"), e(spend_through))


def render_png(page: str, out: Path) -> Path:
    """The .page element as a picture, twice the pixels (same headless Chrome
    the boards use)."""
    out = Path(out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".html")
    tmp.write_text(page, encoding="utf-8")
    from patchright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = None
        for kw in ({"channel": "chrome"}, {}):
            try:
                browser = p.chromium.launch(headless=True, **kw)
                break
            except Exception:  # noqa: BLE001 -- try the next launcher
                continue
        if browser is None:
            raise RuntimeError("no headless Chromium/Chrome available to render")
        try:
            pg = browser.new_page(device_scale_factor=2, viewport={"width": 830, "height": 1000})
            pg.goto(tmp.as_uri(), wait_until="networkidle")
            pg.query_selector(".page").screenshot(path=str(out))
        finally:
            browser.close()
    return out
