"""NDS Team Leaderboard -- a page of the Morning Reports PDF.

Carlos 2026-12-14, with a picture of a "Team Leaderboard" (SALES PERFORMANCE
TIERS, reps in tier sections): "Make something like this. Wire sales is
customers so let's change it to say customers. On the far right instead of
saying the tier they're on change it to revenue generated (the tier they're on
is obvious by the section they're in) include this in the morning file. Today's
should show where everyone finished Monday - Sunday".

Every number is the NDS Revenue Board's own, for the same week (Monday = the
week that just closed, Mon-Sun; Tuesday on = this week to date,
revenue_extras.board_day) -- run.team_week gathers them:
  CUSTOMERS  = the rep's tier orders (orders with a port line; a double-tier
               day counts twice), what decides the tier and so the section
  LINES SOLD = the board's apps (port phones + BYODs + Airs)
  REVENUE    = the board's week total for the rep (base comp, line by line)
Tier sections are the rep-tier bands (sow_rates rep_tier: 4 / 5-6 / 7-8 / 9+);
under the first band is Tier 0. Ranked by customers, then lines, then revenue.
A tier nobody is in is left out. DNQ is never shown (Carlos, the Revenue Board).

What each tier pays (Carlos 2026-12-31, on this page: "add how much the tier
is worth. like tier 1 is $30 etc."): with `pay` (the same bands' $ per line
activated, sow_rates rep_tier -- $30 / $50 / $75 / $110, the AT&T Comp Grid's
"Rep tier bonus" row) the legend gives every tier its $ a line and each
section carries its own; Tier 0 is $0. Without `pay` the page is as before
(the owners' pages, Khalil's office page).
"""
from __future__ import annotations

import datetime as dt
import html
from pathlib import Path
from typing import Dict, List, Optional, Sequence

# Tier colours, the picture Carlos sent: green 4, yellow 3, orange 2, pink 1, red 0.
TIER_COLORS = {4: "#5fe0a1", 3: "#f4e04d", 2: "#f2a54a", 1: "#e79bdc", 0: "#ef4b4b"}
DEFAULT_THRESHOLDS = (4, 5, 7, 9)
WIDTH = 820


def tier_of(customers: int, thresholds: Sequence[int] = DEFAULT_THRESHOLDS) -> int:
    """0 below the first band, else the number of the highest band reached."""
    t = 0
    for i, thr in enumerate(sorted(thresholds)):
        if customers >= thr:
            t = i + 1
    return t


def band_labels(thresholds: Sequence[int] = DEFAULT_THRESHOLDS) -> Dict[int, str]:
    """{tier: '0–3' | '4' | '5–6' | '7–8' | '9+'}."""
    th = sorted(thresholds)
    lows = [0] + list(th)
    out = {}
    for t, lo in enumerate(lows):
        hi = lows[t + 1] - 1 if t + 1 < len(lows) else None
        out[t] = "%d+" % lo if hi is None else ("%d" % lo if hi == lo else "%d–%d" % (lo, hi))
    return out


def tier_pay(thresholds: Sequence[int] = DEFAULT_THRESHOLDS,
             pay: Optional[Sequence[float]] = None) -> Dict[int, float]:
    """{tier: $ per line activated} -- `pay` lines up with `thresholds`
    (band by band); Tier 0 pays nothing. {} without `pay`."""
    if not pay:
        return {}
    if len(pay) != len(thresholds):
        raise ValueError("pay has %d amount(s) for %d band(s)" % (len(pay), len(thresholds)))
    out = {0: 0.0}
    for t, (_thr, amt) in enumerate(sorted(zip(thresholds, pay)), start=1):
        out[t] = float(amt)
    return out


def pay_label(amount: float) -> str:
    """'$30/line'; Tier 0 just '$0'."""
    return money(amount) + ("/line" if amount else "")


def ranked(reps: Sequence[dict]) -> List[dict]:
    """Customers, then lines, then revenue (highest first), then name."""
    return sorted(reps, key=lambda r: (-int(r.get("customers") or 0), -int(r.get("lines") or 0),
                                       -float(r.get("revenue") or 0.0), str(r.get("rep") or "")))


def money(v: float) -> str:
    return "$" + format(int(round(float(v or 0.0))), ",")


def week_label(monday: dt.date, through: dt.date, final: bool) -> str:
    """'FINAL · MON DEC 7 – SUN DEC 13' on Monday's page (the week that just
    closed), else 'WEEK TO DATE · MON DEC 14 – WED DEC 16' (through
    yesterday's sales)."""
    def d(x: dt.date) -> str:
        return "%s %s %d" % (x.strftime("%a").upper(), x.strftime("%b").upper(), x.day)
    lead = "FINAL" if final else "WEEK TO DATE"
    if through <= monday:
        return "%s · %s" % (lead, d(monday))
    return "%s · %s – %s" % (lead, d(monday), d(through))


_CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{background:#0a1120;font-family:"Helvetica Neue",Helvetica,Arial,sans-serif;color:#e8eef8}
.wrap{width:%(w)dpx;padding:26px 26px 20px;background:linear-gradient(180deg,#0f1b33 0%%,#0a1120 38%%,#090f1c 100%%)}
.top{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;margin-bottom:18px}
.kick{color:#3d8bfd;font-weight:800;font-size:13px;letter-spacing:.06em}
h1{font-size:37px;font-weight:900;color:#fff;letter-spacing:-.01em;line-height:1.05;margin-top:4px;white-space:nowrap}
.sub{color:#3d8bfd;font-weight:800;font-size:12.5px;letter-spacing:.05em;margin-top:5px}
.legend{display:flex;border:1px solid #26324a;border-radius:9px;background:#0d1628;overflow:hidden}
.lg{display:flex;align-items:center;gap:5px;padding:6px 7px;border-left:1px solid #26324a}
.lg:first-child{border-left:none}
.dot{width:13px;height:13px;border-radius:50%%;flex:none}
.lgt{font-size:10px;line-height:1.2;font-weight:800;white-space:nowrap}
.lgt span{display:block;color:#e8eef8;font-weight:700}
.lgt i{display:block;font-style:normal;color:#9fb0c8;font-weight:500;font-size:9px}
.lgt b{display:block;font-weight:900;font-size:11px;margin-top:2px}
.lgnote{color:#9fb0c8;font-size:9px;font-weight:700;letter-spacing:.05em;text-align:right;margin-top:5px}
.cols{display:grid;grid-template-columns:102px 38px 1fr 128px 88px 88px 104px;align-items:end;
 color:#3d8bfd;font-size:10.5px;font-weight:800;letter-spacing:.05em;padding:0 6px 6px}
.cols div{text-align:center}.cols .l{text-align:left}
.sec{display:flex;border:2px solid;border-radius:10px;margin-bottom:10px;padding:5px 6px}
.lab{width:100px;flex:none;display:flex;flex-direction:column;justify-content:center;align-items:center;
 font-weight:800;font-size:14.5px;line-height:1.3;text-align:center;padding-right:6px}
.pay{margin-top:5px;border-radius:4px;color:#0b1220;font-weight:800;font-size:11.5px;line-height:1;
 padding:4px 8px;white-space:nowrap}
.rows{flex:1;display:flex;flex-direction:column;justify-content:center}
.row{display:grid;grid-template-columns:38px 1fr 128px 88px 88px 104px;align-items:center;height:25.5px;
 border-bottom:1px solid #18233a}
.row:last-child{border-bottom:none}
.rk{width:30px;height:19px;border-radius:4px;color:#0b1220;font-weight:800;font-size:11.5px;
 display:flex;align-items:center;justify-content:center}
.nm{font-size:12.5px;font-weight:600;color:#f3f6fb;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
 padding:0 8px 0 4px;text-transform:uppercase}
.track{height:14px;background:#162238;border-radius:3px;overflow:hidden;margin-right:10px}
.bar{height:100%%;border-radius:3px}
.num{text-align:center;font-size:13px;font-weight:600;color:#f3f6fb}
.rev{justify-self:center;min-width:84px;height:19px;border-radius:4px;color:#0b1220;font-weight:800;
 font-size:11.5px;display:flex;align-items:center;justify-content:center;padding:0 8px}
.foot{display:flex;justify-content:space-between;color:#3d8bfd;font-size:10.5px;font-weight:800;
 letter-spacing:.05em;margin-top:8px;padding:0 2px}
.none{color:#8b97ab;font-size:14px;text-align:center;padding:30px 0}
"""


def page_html(reps: Sequence[dict], monday: dt.date, through: dt.date, final: bool,
              thresholds: Sequence[int] = DEFAULT_THRESHOLDS, title: str = "Team Leaderboard",
              kicker: str = "SALES PERFORMANCE TIERS", pay: Optional[Sequence[float]] = None) -> str:
    """The page as one HTML document (render() screenshots its .wrap).
    `pay`: $ per line activated for each band in `thresholds` (module doc)."""
    esc = html.escape
    bands = band_labels(thresholds)
    worth = tier_pay(thresholds, pay)
    rows = ranked(reps)
    top = max([int(r.get("customers") or 0) for r in rows] + [1])
    legend = "".join(
        '<div class="lg"><div class="dot" style="background:%s"></div><div class="lgt" style="color:%s">'
        'Tier %d<span>%s</span><i>customers</i>%s</div></div>'
        % (TIER_COLORS[t], TIER_COLORS[t], t, bands[t],
           "<b>%s</b>" % esc(pay_label(worth[t])) if worth else "")
        for t in sorted(bands))
    legend = "<div class='legend'>%s</div>" % legend
    if worth:
        legend = "<div>%s<div class='lgnote'>TIER BONUS · PAID PER LINE ACTIVATED</div></div>" % legend
    secs = []
    rank = 0
    for t in sorted(bands, reverse=True):
        members = [r for r in rows if tier_of(int(r.get("customers") or 0), thresholds) == t]
        if not members:
            continue
        col = TIER_COLORS[t]
        trs = []
        for r in members:
            rank += 1
            c = int(r.get("customers") or 0)
            pct = 0 if c <= 0 else max(4.0, 100.0 * c / top)
            trs.append(
                '<div class="row"><div class="rk" style="background:%s">%d</div>'
                '<div class="nm">%s</div>'
                '<div class="track"><div class="bar" style="width:%.1f%%;background:%s"></div></div>'
                '<div class="num">%d</div><div class="num">%d</div>'
                '<div class="rev" style="background:%s">%s</div></div>'
                % (col, rank, esc(str(r.get("rep") or "")), pct, col, c, int(r.get("lines") or 0),
                   col, money(r.get("revenue") or 0.0)))
        chip = ('<div class="pay" style="background:%s">%s</div>' % (col, esc(pay_label(worth[t])))
                if worth else "")
        secs.append(
            '<div class="sec" style="border-color:%s;box-shadow:0 0 10px %s55">'
            '<div class="lab" style="color:%s"><div>TIER %d<br>%s<br>Customers</div>%s</div>'
            '<div class="rows">%s</div></div>' % (col, col, col, t, bands[t], chip, "".join(trs)))
    body = "".join(secs) or '<div class="none">No sales yet this week.</div>'
    n_c = sum(int(r.get("customers") or 0) for r in rows)
    n_l = sum(int(r.get("lines") or 0) for r in rows)
    n_r = sum(float(r.get("revenue") or 0.0) for r in rows)
    return ("<!doctype html><html><head><meta charset='utf-8'><style>%s</style></head><body>"
            "<div class='wrap'><div class='top'><div><div class='kick'>&#127942; %s</div>"
            "<h1>%s</h1><div class='sub'>%s</div></div>%s</div>"
            "<div class='cols'><div class='l'>RANK</div><div></div><div class='l'>NAME</div><div></div>"
            "<div>CUSTOMERS</div><div>LINES SOLD</div><div>REVENUE</div></div>%s"
            "<div class='foot'><div>TEAM: %d CUSTOMERS · %d LINES · %s · %d REPS</div>"
            "<div>RANKED BY CUSTOMERS, THEN LINES</div></div></div></body></html>"
            % (_CSS % {"w": WIDTH}, esc(kicker), esc(title), esc(week_label(monday, through, final)), legend, body,
               n_c, n_l, money(n_r), len(rows)))


def render(reps: Sequence[dict], monday: dt.date, through: dt.date, final: bool, dest: Path,
           thresholds: Sequence[int] = DEFAULT_THRESHOLDS, title: str = "Team Leaderboard",
           kicker: str = "SALES PERFORMANCE TIERS", pay: Optional[Sequence[float]] = None) -> Path:
    """Draw the page to `dest` (PNG) with headless Chrome, 2x."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".html")
    tmp.write_text(page_html(reps, monday, through, final, thresholds, title, kicker, pay),
                   encoding="utf-8")
    from patchright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = None
        for kw in ({"channel": "chrome"}, {}):
            try:
                browser = p.chromium.launch(headless=True, **kw)
                break
            except Exception:  # noqa: BLE001
                continue
        if browser is None:
            raise RuntimeError("no headless Chrome/Chromium")
        try:
            page = browser.new_page(device_scale_factor=2, viewport={"width": WIDTH + 40, "height": 1000})
            page.goto(tmp.as_uri(), wait_until="networkidle")
            page.query_selector(".wrap").screenshot(path=str(dest))
        finally:
            browser.close()
    return dest


def through_day(today: dt.date, asof: dt.date) -> dt.date:
    """The last day the page's label names: the week's Sunday on a Monday
    (final), else yesterday -- the morning's order log runs through yesterday."""
    if today.weekday() == 0:
        return asof
    return max(asof - dt.timedelta(days=1), asof - dt.timedelta(days=asof.weekday()))
