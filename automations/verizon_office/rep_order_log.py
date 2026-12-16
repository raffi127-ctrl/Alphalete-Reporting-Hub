# -*- coding: utf-8 -*-
"""Per-rep Verizon Order Log pictures, the NDS rep order log's shape
(nds_metrics/rep_order_log.py), on Credico's pay calendar and comp.

Carlos 2026-12-06: "recreate the nds rep order log that gets sent to the
reps and send it to me. Reminder their pay schedule is different" -- and, the
same day: "put it into one file so I can just click it, and I can see every
rep individually". So: one PNG per rep (name, a blue band per pay week with a
Total row, an orange Pending / Disconnect / Cancel band, the calendar / payout
/ tier / sales boxes underneath) and ONE PDF with a page per rep.

THE SOURCE is the 'Verizon Order Log' tab on the Vantura Master
(verizon_office/order_log_tab.py): every wireless line Credico has listed,
merged daily, with the customer's name, device, plan, AutoPay, add-ons,
status and dates, plus Address / Zip / Phone # once Optix sent the sold
house. No Credico file is read here; the tab is the merged truth.

PAY WEEKS ARE CREDICO'S, BY THE SALE WEEK: the Sun-Sat week the line was
SIGNED, paid the Friday two weeks after that Saturday, once the line shows
an APPROVAL date (Credico: "Compensation is triggered upon successful
completion and order showing approval date in the Daily Sales
Verification"; Carlos 2026-12-06 asked whether the bands key on activation
or approval -- approval). An activated line with no approval date yet sits
in the orange band as "Active (not approved)", yellow. Checked against Credico's own fee
records on the 'VZ Credico Lines' tab (2026-12-06): 244 of 268 paid lines
were paid exactly two sale weeks later (the rest 3-5 weeks: approved late),
and only 28 were paid the week they were approved -- so the pay week hangs
off the SALE date, not the activation date (order_log_tab.pay_period_for
still keys off activation; Carlos 2026-11-07 "two weeks behind"). The band
reads "Sold Week 11/22 to 11/28 • Paid Friday 12/11"; a line not yet
activated / approved sits in the orange band until it is. A line that
activated and then disconnected stays in its sale week at $0 ("Activated
(Disconnected)", red), so the rep sees which Friday lost it.

EST. REVENUE is comp.line_pay: a NEW smartphone (port or not -- Credico
pays the tier on both, and the daily file never flags the port) at the
office's churn tier (Tier 4 neutral = $190 until 15 approved activations in
Credico's window; comp.office_tier), every other line a flat $25; AutoPay
+$60, Unlimited Plus / Ultimate +$35, Mobile Protect / Mobile Secure +$35
(NOT Wireless Phone Protection: Credico paid $190 / $225 on 19 such lines,
never the extra $35 -- VZ Credico Lines, 2026-12-06); PLUS the weekly
activation bonus on an activated line -- the rep's unique orders in the
line's MON-SUN sales week (Credico's Bonus Incentive Tracker: "a modified
sales week, running from Monday to Sunday") -> 4 / 5-6 / 7-8 / 9+ orders ->
$30 / $50 / $75 / $110 a line (comp.WEEKLY_TIERS). AutoPay's $60 and the
bonus come as a separate "kicker" on Credico's fee report; here they sit in
the line's Est. Revenue. $0 on a
cancelled or disconnected line: Credico charges back anything that drops
inside 90 days. The Tier column is that bonus band ("T1".."T4"), blank when
the week earned none. The payout columns are the rep's share (30 / 40 / 45 /
50%, the NDS payout levels).

    python -m automations.verizon_office.rep_order_log                 # every rep -> PNGs + one PDF
    python -m automations.verizon_office.rep_order_log --rep "Diego"   # one rep
    python -m automations.verizon_office.rep_order_log --dm U046G04P5LG   # ... and DM the PDF as Lucy
Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import html as _html
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from automations.nds_metrics.rep_order_log import (_CSS, PAYOUT_COLS, PAYOUT_PCTS,
                                                   _fmt_cell, fmt_phone)
from automations.verizon_office import comp as C
from automations.verizon_office import order_log_tab as OL

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "output" / "verizon_office" / "rep_order_log"
# Approval Date beside Activation Date (Carlos 2026-12-06: "lets add an
# approval date") -- it is what triggers Credico's pay.
# Actually Paid (Carlos 2026-12-06, was "Credico Paid"): what Credico's own fee report paid on the line (base + kicker)
# and in which pay week -- the 'VZ Credico Lines' tab, Lucy 1's pull of the
# ARC Commissions workbooks (Carlos 2026-12-06: "backtrack all of the prior
# paid sales and see if they line up with the direct deposit that Nico got
# through Arc"). Blank until Credico pays; the Total row sums it.
# "Actually Paid" is read (it still drives the payout columns once a line is
# paid) but no longer drawn: Carlos 2026-12-06, "lets get rid of the actual
# pay line. its rarely wrong in a negative way to the rep".
# Order / Activation / Approval dates stacked in ONE column (Carlos
# 2026-12-06: "can order date, activation date, approval date be in one
# column so it takes up less space?")
DATES_COL = "Ordered \u00b7 Activated \u00b7 Approved"
# Its own heading: on the NDS picture the plan moved into this cell and a
# Tracking Number column came in (Carlos 2026-12-16); Credico's file carries
# no tracking number, and here the plan keeps its column.
DEVICE_COL = "Device \u00b7 Phone \u00b7 Zip"
COLUMNS = (DATES_COL, "Customer Name", "Status", DEVICE_COL, "Plan", "Tier",
           "Est. Revenue") + PAYOUT_COLS
MONEY_COLS = ("Est. Revenue",) + PAYOUT_COLS
ACT_DISC = "Activated (Disconnected)"
PAID_STATUSES = ("Active", ACT_DISC)
CAL_WEEKS = 5
SALES_WEEKS = 5
PAY_LAG_DAYS = 7          # Credico pays one Friday later than the house Friday-after
# The picture carries the last DAYS_SHOWN days of orders (Carlos 2026-12-06:
# "lets just do the last 30 days of orders" -- the tab's 60 days ran nine pay
# weeks tall). Pricing, tiers and the office churn still read the whole tab.
DAYS_SHOWN = 30
# Verizon's leadership steps sit higher than NDS's 10 / 14 (Carlos 2026-12-06:
# "for verizons 45% payout they need 12 sales and 16 sales for 50%").
PAYOUT_LEVELS = (("Entry-level pay", "30%"),
                 ("Leadership pay", "40%"),
                 ("Leadership pay at 12 sales", "45%"),
                 ("Leadership pay at 16 sales", "50%"))


def rep_levels(log=print) -> Dict[str, str]:
    """{name key: 'entry' | 'leader'} off the Vantura Master's 'Verizon Sales
    Board' tab, its 'Leadership Status' column (Entry Level / Level 1 /
    Level 2 / Mastermind / In Training / Terminated). Level 1, Level 2 and
    Mastermind are leaders; everything else is entry. Carlos 2026-12-06: "if
    the rep is a leader lets just get rid of the 30% payout. if they're an
    entry level it'll still show the 30% and forward" / "can't you see it on
    the sales board". Names there are shorter (Will Bautista, Eric Dylan
    Reese, Nico Murrugarra), so the key is first-3-letters + last name.
    {} if unreachable -- everyone entry."""
    try:
        from automations.recruiting_report.fill import open_by_key
        v = open_by_key(OL.PROD_SHEET_ID).worksheet("Verizon Sales Board").get_all_values()
    except Exception as e:  # noqa: BLE001
        log("[verizon] rep order log: no Sales Board levels (%s) -- everyone entry" % str(e)[:80])
        return {}
    hdr_i = next((i for i, r in enumerate(v) if "REP" in r and "Leadership Status" in r), None)
    if hdr_i is None:
        log("[verizon] rep order log: Sales Board has no 'Leadership Status' column -- everyone entry")
        return {}
    hdr = v[hdr_i]
    i_rep, i_lvl = hdr.index("REP"), hdr.index("Leadership Status")
    out = {}
    for r in v[hdr_i + 1:]:
        name = r[i_rep].strip() if len(r) > i_rep else ""
        if not name or not name[0].isalpha():
            continue
        lvl = (r[i_lvl] if len(r) > i_lvl else "").strip().lower()
        out[name_key(name)] = "leader" if (lvl.startswith("level") or lvl == "mastermind") else "entry"
    return out


def name_key(name: str) -> str:
    parts = " ".join(name.split()).lower().split()
    return (parts[0][:3] + " " + parts[-1]) if parts else ""


def payout_cols_for(level: str) -> Tuple[str, ...]:
    """A leader's picture starts at 40%; entry level keeps 30% and up."""
    return PAYOUT_COLS[1:] if level == "leader" else PAYOUT_COLS


def payout_box() -> str:
    rows = "".join('<tr><td class="l">%s</td><td class="b">%s</td></tr>' % (_html.escape(lbl), pct)
                   for lbl, pct in PAYOUT_LEVELS)
    return ('<div><table class="cal"><tr><td class="t" colspan="2">Payout Levels</td></tr>'
            '<tr><th>Level</th><th>Payout</th></tr>' + rows + '</table></div>')


# ------------------------------------------------------------- the tab ----

def _d(s) -> Optional[dt.date]:
    s = str(s or "").strip()
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def tab_rows(sheet_id: str = OL.PROD_SHEET_ID) -> List[List[str]]:
    from automations.recruiting_report.fill import _retry, open_by_key
    ws = open_by_key(sheet_id).worksheet(OL.TAB)
    return _retry(lambda: ws.get_all_values())


def lines_of(rows: Sequence[Sequence[str]], log=print) -> List[dict]:
    """Every line on the tab as one dict: the picture's columns plus what
    comp.py prices on (status / port_new / autopay / premium / protect /
    sold / activated / approved / ended)."""
    if not rows:
        return []
    at = {h.strip(): i for i, h in enumerate(rows[0])}

    def g(r, h):
        i = at.get(h)
        return str(r[i]).strip() if i is not None and i < len(r) else ""

    out = []
    tab_has_ports = any(str(g(r, "Type")).strip().lower() == "port" for r in rows)
    if not tab_has_ports:
        log("[verizon] rep order log: the tab shows no port on any line -- the daily file carried no Port Indicator; "
            "pricing every NEW device smartphone at the tier (see lines_of)")
    for r in rows[1:]:
        if not g(r, "Rep") or not g(r, "Order #"):
            continue
        st = g(r, "Line Status")
        act, can = _d(g(r, "Activation Date")), _d(g(r, "Cancel Date"))
        low = st.lower()
        if low.startswith("disc"):
            status = "Disconnected"
        elif low.startswith("canc"):
            status = "Cancelled"
        elif act or low == "active":
            status = "Active"
        else:
            status = "Pending"
        plan = g(r, "Plan")
        addons = g(r, "Add-ons").lower()
        device = g(r, "Device")
        dev_up = device.upper()
        # tier pay on a NEW smartphone that PORTS IN (the tab's Type column,
        # off the daily file's Port Indicator); a NEW no-port line, CPO, BYOD
        # and a tablet line are the flat $25 -- Credico paid exactly that
        # (450 port lines at the tier, 3 no-port at $25; comp.py item 1).
        # SAFETY NET: if the tab shows NO port on any line, the daily file
        # carried no Port Indicator (Credico's 12/10 file: "-" or blank on
        # every row, where the 12/6 file flagged 1,076 ports), so fall back
        # to "NEW device smartphone" rather than price the office at $25.
        device_new = (bool(dev_up) and "BYOD" not in dev_up and "CPO" not in dev_up
                      and "tablet" not in plan.lower())
        port_new = device_new and (g(r, "Type").strip().lower() == "port" if tab_has_ports else True)
        out.append({
            "rep": g(r, "Rep"), "order": g(r, "Order #"), "line": g(r, "Line"),
            "Customer Name": g(r, "Customer"), "Order Date": _d(g(r, "Order Date")),
            "Activation Date": act, "Approval Date": _d(g(r, "Approval Date")),
            "Device": device + (" (BYOD)" if "BYOD" in dev_up else ""),
            "Phone Number": g(r, "Phone #"), "Zip Code": g(r, "Zip"), "Plan": plan,
            "Status": ACT_DISC if status == "Disconnected" and act else status,
            # comp.py's keys
            "status": {"Active": "Posted", "Cancelled": "Canceled"}.get(status, status),
            "sold": _d(g(r, "Order Date")), "activated": act, "approved": _d(g(r, "Approval Date")),
            "ended": can, "port_new": port_new, "byod": "BYOD" in dev_up,
            "autopay": g(r, "AutoPay").lower() == "yes",
            "premium": plan.lower().startswith(("unlimited plus", "unlimited ultimate")),
            "protect": "mobile protect" in addons or "mobile secure" in addons,
        })
    return out


# ---------------------------------------------------------------- money ----

def bonus_week(d: dt.date) -> dt.date:
    """The Monday of Credico's Mon-Sun bonus week ("Results Week")."""
    return d - dt.timedelta(days=d.weekday())


def weekly_orders(lines: Sequence[dict]) -> Dict[Tuple[str, dt.date], int]:
    """{(rep, bonus-week monday): unique orders} -- cancelled orders COUNTED:
    the Incentive Notice ties the tier to "sales ... Secured/Placed per Agent
    Code during a given Week", and against Credico's own kicker on 529 paid
    lines (2026-12-06) Mon-Sun unique orders including cancels matched the
    paid tier on 73%, excluding them 62%, counting lines 22%. The 40% cancel
    rate disqualifier is a separate rule."""
    seen: Dict[Tuple[str, dt.date], set] = collections.defaultdict(set)
    for l in lines:
        if l["sold"]:
            seen[(l["rep"], bonus_week(l["sold"]))].add(l["order"])
    return {k: len(v) for k, v in seen.items()}


def price(lines: List[dict], today: dt.date) -> Tuple[int, str]:
    """Fill Est. Revenue / Tier / the payout columns on every line. -> the
    office tier and why."""
    # the tier Credico actually paid on a block beats the churn forecast
    # (12/12 fee file: Tier 5 / $174 from 11/22 where the maths said Tier 1)
    paid_tiers = C.paid_block_tier(lines)
    tier, why = C.office_tier(lines, today, paid=paid_tiers)
    orders = weekly_orders(lines)
    # a line pays at the tier of ITS sales week's 4-week block (Credico locks
    # the tier per block), not today's
    by_week: Dict[dt.date, int] = {}
    for l in lines:
        wk = C.sales_week(l["sold"])[0] if l["sold"] else C.sales_week(today)[0]
        if wk not in by_week:
            by_week[wk] = C.office_tier(lines, wk, paid=paid_tiers)[0]
        base = C.line_pay(l, by_week[wk])
        name, rate = C.weekly_tier(orders.get((l["rep"], bonus_week(l["sold"])), 0)) if l["sold"] else ("—", 0)
        bonus = rate if (base > 0 and l["activated"]) else 0
        l["Tier"] = name.replace("—", "") if bonus else ""
        l["Est. Revenue"] = base + bonus
        for pct, col in zip(PAYOUT_PCTS, PAYOUT_COLS):
            l[col] = l["Est. Revenue"] * pct / 100.0
    return tier, why


def totals(lines: Sequence[dict]) -> Dict[str, float]:
    return {c: sum(float(l.get(c) or 0) for l in lines) for c in MONEY_COLS}


def credico_paid() -> Dict[Tuple[str, str], Tuple[float, str, bool]]:
    """{(order #, last 4 of the line): (paid $ incl. kicker, pay week,
    AutoPay paid)} off Credico's fee file, the kicker decoded per rep-week by
    order_log_tab.credico_fee_lines (110 is Tier 4 alone OR AutoPay + Tier 2;
    the rep's other lines that week say which). Empty if unreachable."""
    fee = OL.credico_fee_lines(log=print)
    return {k: (f["paid"], f["week"], bool(f["autopay"]), f.get("base", 0.0)) for k, f in fee.items()}


def mark_paid(lines: List[dict], paid: Dict[Tuple[str, str], Tuple[float, str, bool]]) -> int:
    """Fill Credico Paid (and Paid Week) on every line Credico has paid, and
    turn AutoPay on where Credico paid its kicker. -> count. Runs BEFORE
    price(), so the AutoPay $60 lands in Est. Revenue too."""
    import re
    n = 0
    for l in lines:
        hit = paid.get((l["order"], re.sub(r"\D", "", l["line"])[-4:]))
        l["Actually Paid"] = hit[0] if hit else ""
        l["Paid Week"] = hit[1] if hit else ""
        l["_paid_base"] = hit[3] if hit and len(hit) > 3 else 0.0     # ISOFee only, for comp.paid_block_tier
        if hit and hit[2]:
            l["autopay"] = True
        n += bool(hit)
        # the rep's share rides on the money that actually came in once it
        # has -- a line Credico paid and that disconnected since included
        # (Carlos 2026-12-06: the money reached Nico, so the rep's share did;
        # a chargeback shows up as a negative fee row later and nets Credico
        # Paid down then). A disconnect Credico never paid stays $0: nothing
        # came in and nothing is charged back.
        if hit:
            l["_paid_payout"] = True
    return n


# ------------------------------------------------------------ pay weeks ----

def pay_week(d: dt.date) -> Tuple[dt.date, dt.date, dt.date]:
    """(sunday, saturday, pay friday) -- Credico's Sun-Sat SALE week, paid
    two Fridays after its Saturday (the house Friday-after plus a week)."""
    from automations.shared.pay_period import week_bounds
    a, b, paid = week_bounds(d)
    return a, b, paid + dt.timedelta(days=PAY_LAG_DAYS)


def _order_key(ln: dict):
    return (ln.get("Order Date") or dt.date.max, ln.get("Customer Name") or "")


def group_weeks(lines: List[dict]):
    """-> (weeks, pdc): weeks = {(sunday, saturday, friday): [lines]} for the
    lines that show an APPROVAL date (what triggers Credico's pay), by SALE
    week; pdc = pending, activated-but-not-approved ("Active (not approved)")
    and never-activated cancels. Each list by order date, disconnects then
    cancels last."""
    last = {ACT_DISC: 1, "Disconnected": 1, "Cancelled": 2}
    weeks: dict = {}
    pdc: List[dict] = []
    for ln in lines:
        if ln["Status"] in PAID_STATUSES and ln.get("approved") and ln["Order Date"]:
            weeks.setdefault(pay_week(ln["Order Date"]), []).append(ln)
        else:
            if ln["Status"] == "Active" and not ln.get("approved"):
                ln = dict(ln, Status="Active (not approved)")
            pdc.append(ln)
    for k in weeks:
        weeks[k].sort(key=lambda x: (last.get(x["Status"], 0),) + _order_key(x))
    pdc.sort(key=lambda x: (last.get(x["Status"], 0),) + _order_key(x))
    return weeks, pdc


# ------------------------------------------------------------ the boxes ----

def total_row(lines: Sequence[dict], columns: Sequence[str] = COLUMNS) -> str:
    money = [c for c in columns if c in MONEY_COLS]
    t = totals(lines)
    first = list(columns).index(money[0])
    cells = '<td class="tot lbl" colspan="%d">Total</td>' % first
    cells += "".join('<td class="tot">%s</td>' % _fmt_cell(c, t[c]) for c in money)
    return "<tr>%s</tr>" % cells


def tier_box(n_orders: Optional[int]) -> str:
    """Credico's weekly activation bonus bands, the rep's band this sales
    week marked."""
    cur = C.weekly_tier(n_orders)[0] if n_orders is not None else None
    labels = {"T1": "4 orders", "T2": "5–6 orders", "T3": "7–8 orders", "T4": "9+ orders"}
    rows = ""
    for floor, name, rate in sorted(t for t in C.WEEKLY_TIERS if t[0] > 0):
        cls = ' class="now"' if name == cur else ""
        rows += ('<tr><td%s>Tier %s</td><td%s>%s</td><td%s>$%d</td></tr>'
                 % (cls, name[1], cls, labels[name], cls, rate))
    return ('<div><table class="cal"><tr><td class="t" colspan="3">Weekly Activation Bonus</td></tr>'
            '<tr><th>Tier</th><th>Orders in the Mon–Sun week</th><th>Per activated line</th></tr>'
            + rows + '</table></div>')


def office_box(tier: int, why: str) -> str:
    rows = ""
    for t in range(1, 9):
        cls = ' class="now"' if t == tier else ""
        band = {1: "0–4.99%", 2: "5–6.99%", 3: "7–8.99%", 4: "9–14.99%", 5: "15–19.99%",
                6: "20–26.99%", 7: "27–33.99%", 8: "34%+"}[t]
        rows += '<tr><td%s>Tier %d%s</td><td%s>%s</td><td%s>$%d</td></tr>' % (
            cls, t, " (neutral)" if t == C.NEUTRAL_TIER else "", cls, band, cls, C.PORT_TIER_PAY[t])
    return ('<div><table class="cal"><tr><td class="t" colspan="3">Office Churn Tier — new port line</td></tr>'
            '<tr><th>Tier</th><th>30-day churn</th><th>Per line</th></tr>' + rows
            + '<tr><td class="l" colspan="3">%s</td></tr></table></div>' % _html.escape(why))


def sales_box(lines: Sequence[dict], today: dt.date, orders: Dict[Tuple[str, dt.date], int], rep: str) -> str:
    """The rep's last SALES_WEEKS Sun-Sat sales weeks: orders + bonus tier,
    lines sold / activated / pending / cancelled, the rate, Est. Revenue of
    everything sold that week that is not cancelled."""
    this_sun = C.sales_week(today)[0]
    rows = ""
    for n in range(SALES_WEEKS - 1, -1, -1):
        sun = this_sun - dt.timedelta(weeks=n)
        sat = sun + dt.timedelta(days=6)
        wk = [l for l in lines if l["sold"] and sun <= l["sold"] <= sat]
        sold = len(wk)
        act = sum(1 for l in wk if l["activated"])
        canc = sum(1 for l in wk if l["Status"] in ("Cancelled", "Disconnected", ACT_DISC))
        pend = sum(1 for l in wk if l["Status"] == "Pending")
        appr = sum(1 for l in wk if l["approved"] and l["Status"] not in ("Cancelled", "Disconnected", ACT_DISC))
        n_ord = orders.get((rep, bonus_week(sun + dt.timedelta(days=1))), 0)
        cls = "now" if sun == this_sun else ("alt" if n % 2 else "")
        # Carlos 2026-12-06: "we need a lines approved column ... Get rid of
        # activation rate and change it to approved rate. Get rid of the est
        # revenue on that bottom table"
        cells = ["%d/%d" % (sat.month, sat.day), str(n_ord), C.weekly_tier(n_ord)[0].replace("T", "Tier ") if n_ord >= 4 else "-",
                 str(sold), str(act), str(appr), str(pend), str(canc),
                 ("%.0f%%" % (100.0 * appr / sold)) if sold else "-"]
        rows += "<tr>" + "".join('<td class="%s">%s</td>' % (cls, v) for v in cells) + "</tr>"
    return ('<div><table class="cal"><tr><td class="t" colspan="9">Sales by Week Ending (last %d weeks, Sun–Sat)</td></tr>'
            '<tr><th>Week Ending</th><th>Orders</th><th>Tier</th><th>Lines Sold</th><th>Activated</th><th>Approved</th><th>Pending</th>'
            '<th>Cancelled / Disc.</th><th>Approved %%</th></tr>' % SALES_WEEKS
            + rows + '</table></div>')


# ------------------------------------------------------------- the page ----

def _plan_cell(ln: dict) -> str:
    bits = [ln.get("Plan") or ""]
    if ln.get("autopay"):
        bits.append("AutoPay")
    if ln.get("protect"):
        bits.append("Protect")
    return " + ".join(b for b in bits if b)


def html_for(rep: str, lines: List[dict], today: dt.date, tier: int, why: str,
             orders: Dict[Tuple[str, dt.date], int], boxes: bool = False, table: bool = True,
             level: str = "entry") -> str:
    """`table` = the pay-week bands; `boxes` = the calendar / payout / bonus /
    office tier / sales-by-week boxes. Carlos 2026-12-06: "lets take this out
    and we'll send as a separate screenshot" -- the rep picture is the table
    alone, the boxes are their own picture."""
    from automations.uploaded.order_log import STATUS_COLORS, STATUS_TEXT_COLORS, _md
    weeks, pdc = group_weeks(lines)
    columns = tuple(c for c in COLUMNS if c not in PAYOUT_COLS or c in payout_cols_for(level))
    ncol = len(columns)
    head = "<tr>" + "".join("<th>%s</th>" % c for c in columns) + "</tr>"

    def row(ln):
        st = ln["Status"]
        bg = STATUS_COLORS.get("Active" if st == ACT_DISC else st, "FFD666")
        fg = STATUS_TEXT_COLORS.get(st, "000000")
        if st == ACT_DISC:
            bg, fg = STATUS_COLORS.get("Disconnected", "F4CCCC"), STATUS_TEXT_COLORS.get("Disconnected", "000000")

        def cell(c):
            if c == DATES_COL:
                def md(d):
                    return ("%d/%d" % (d.month, d.day)) if d else "\u2014"
                # one line, in the header's order: stacking them made every
                # row three lines tall and the page longer, not shorter
                return " \u00b7 ".join(md(ln.get(k)) for k in ("Order Date", "Activation Date", "Approval Date"))
            if c == DEVICE_COL:
                under = " · ".join(v for v in (fmt_phone(ln.get("Phone Number")), str(ln.get("Zip Code") or "")) if v)
                return (_html.escape(str(ln.get("Device") or ""))
                        + ('<br><span class="dz">%s</span>' % _html.escape(under) if under else ""))
            if c == "Plan":
                return _html.escape(_plan_cell(ln))
            if c == "Approval Date":
                return _fmt_cell("Activation Date", ln.get(c))     # same m/d shape
            if c == "Actually Paid":
                return _fmt_cell("Est. Revenue", ln.get(c)) if ln.get(c) != "" else ""
            return _fmt_cell(c, ln.get(c))
        return "<tr>" + "".join('<td style="background:#%s;color:#%s">%s</td>' % (bg, fg, cell(c)) for c in columns) + "</tr>"

    what = "Verizon Order Log &nbsp;•&nbsp; last %d days of orders" % DAYS_SHOWN if table else "Verizon %s" % CARD_NAME
    body = ('<div class="rep">%s</div><div class="sub">%s &nbsp;•&nbsp; as of %s &nbsp;•&nbsp; '
            'sale weeks Sun–Sat, paid the second Friday after once approved &nbsp;•&nbsp; office at Tier %d ($%d per new port line)</div>'
            % (_html.escape(rep.upper()), what, today.strftime("%a %m/%d/%Y"), tier, C.PORT_TIER_PAY[tier]))
    blocks = []
    for (ws_, we_, paid) in sorted(weeks):
        blocks.append('<tr><td class="band" colspan="%d">Sold Week %s to %s&nbsp;&nbsp;•&nbsp;&nbsp;Paid Friday %s</td></tr>%s'
                      % (ncol, _md(ws_), _md(we_), _md(paid), head)
                      + "".join(row(ln) for ln in weeks[(ws_, we_, paid)]) + total_row(weeks[(ws_, we_, paid)], columns))
    if pdc:
        blocks.append('<tr><td class="pdc" colspan="%d">Pending / Disconnect / Cancel</td></tr>%s' % (ncol, head)
                      + "".join(row(ln) for ln in pdc))
    if not blocks:
        blocks.append('<tr><td colspan="%d">No lines on the log for this rep.</td></tr>' % ncol)
    if table:
        body += "<table>" + ('<tr class="gap"><td colspan="%d"></td></tr>' % ncol).join(blocks) + "</table>"
    if not boxes:
        return "<html><head><meta charset='utf-8'>%s</head><body><div class=\"board\">%s</div></body></html>" % (_CSS, body)
    this_week = pay_week(today)
    cal = ('<div><table class="cal"><tr><td class="t" colspan="3">Sale/Pay Week</td></tr>'
           '<tr><th>Week Start</th><th>Week End</th><th>Pay Date</th></tr>'
           '<tr><th>Sunday</th><th>Saturday</th><th>Friday</th></tr>')
    for n in range(CAL_WEEKS - 1, -1, -1):
        week = pay_week(today - dt.timedelta(days=7 * n))
        cls = "now" if week == this_week else ("alt" if n % 2 else "")
        cal += "<tr>" + "".join('<td class="%s">%d/%d/%02d</td>' % (cls, d.month, d.day, d.year % 100) for d in week) + "</tr>"
    cal += "</table></div>"
    n_now = orders.get((rep, bonus_week(today)))
    body += ('<div class="row">' + cal + payout_box() + tier_box(n_now) + office_box(tier, why) + '</div>'
             + '<div class="row">' + sales_box(lines, today, orders, rep) + '</div>')
    return "<html><head><meta charset='utf-8'>%s</head><body><div class=\"board\">%s</div></body></html>" % (_CSS, body)


def render(rep: str, lines: List[dict], today: dt.date, tier: int, why: str, orders, out: Path,
           boxes: bool = False, table: bool = True, level: str = "entry") -> Path:
    from automations.b2b_metrics.rep_boards import _capture_board
    return _capture_board(html_for(rep, lines, today, tier, why, orders, boxes=boxes, table=table, level=level), out,
                          width=2300 if table else 1700)


CARD_NAME = "Pay Card"       # the calendar / payout / bonus / office-tier / weekly-stats picture


def build(today: Optional[dt.date] = None, only: Optional[str] = None, rows=None, log=print):
    """Every rep's order-log PNG, their Pay Card PNG, and ONE PDF of the order
    logs (a page per rep, by name). -> ({rep: png}, pdf, {rep: card png})."""
    from automations.text_bundles import pdf as PDF
    today = today or dt.date.today()
    lines = lines_of(rows if rows is not None else tab_rows())
    if not lines:
        raise RuntimeError("the '%s' tab has no lines" % OL.TAB)
    n_paid = mark_paid(lines, credico_paid())
    tier, why = price(lines, today)
    for l in lines:                        # the rep's share of what came in
        if l.get("_paid_payout"):
            for pct, col in zip(PAYOUT_PCTS, PAYOUT_COLS):
                l[col] = float(l["Actually Paid"]) * pct / 100.0
    orders = weekly_orders(lines)
    log("[verizon] rep order log: %d line(s), office %s; Credico has paid %d of them" % (len(lines), why, n_paid))
    per: Dict[str, List[dict]] = collections.defaultdict(list)
    for l in lines:
        per[l["rep"]].append(l)
    shots: Dict[str, Path] = {}
    cards: Dict[str, Path] = {}
    levels = rep_levels(log=log)
    cutoff = today - dt.timedelta(days=DAYS_SHOWN)
    for rep in sorted(per):
        if only and only.lower() not in rep.lower():
            continue
        shown = [l for l in per[rep] if l["sold"] and l["sold"] >= cutoff]
        if not shown:
            continue                       # nothing sold in the window: no page
        png = OUT_DIR / ("%s %s.png" % (rep.replace("/", "-"), today.isoformat()))
        level = levels.get(name_key(rep), "entry")
        shots[rep] = render(rep, shown, today, tier, why, orders, png, level=level)
        log("[verizon] rep order log: %s is %s" % (rep, level))
        # the Pay Card, its own picture beside it (sent with the order log every day)
        cards[rep] = render(rep, per[rep], today, tier, why, orders, png.with_name(png.stem + " pay card.png"),
                            boxes=True, table=False, level=level)
        log("[verizon] rep order log: %s -- %d line(s) -> %s" % (rep, len(per[rep]), png.name))
    # the PDF pages off half-size copies: the PNGs are 2x retina, 24 of them
    # made a 32 MB file (the first run, 2026-12-06)
    from PIL import Image
    small = {}
    for rep, png in shots.items():
        im = Image.open(png).convert("RGB")
        sp = png.with_name(png.stem + " pdf.jpg")
        im.resize((im.width // 3, im.height // 3), Image.LANCZOS).save(sp, quality=74)
        small[rep] = sp
    pages = [("Verizon Order Log — %s" % rep, "", [small[rep]]) for rep in sorted(shots)]
    pdf = PDF.build(pages, OUT_DIR / ("Verizon Rep Order Logs %s.pdf" % today.strftime("%m-%d-%Y")))
    log("[verizon] rep order log: %d page(s) -> %s (%d KB)" % (len(pages), pdf, pdf.stat().st_size // 1024))
    return shots, pdf, cards


# ------------------------------------------------------------ the sends ----

SLACK_MAP_TAB = "VZ Rep Slack IDs"           # control sheet: Key | Slack ID | Name | Note
DAILY_STATE_PATH = Path.home() / ".config" / "recruiting-report" / "verizon_rep_dm_state.json"
MON_FRI_EXTRAS = (0, 4)                      # weekday numbers: comp grid + churn tiers ride along


def slack_map(log=print) -> Tuple[List[str], Dict[str, str]]:
    """(everyone, {name key: user id}) off the control sheet's 'VZ Rep Slack
    IDs' tab. Key column = the rep's name as the Order Log spells it (ALL =
    gets the whole-office PDF); a # in front pauses a row; a blank Slack ID
    is skipped (logged) -- the reps not on Slack yet sit there with no id."""
    from automations.rc_contact_sync.status_probe import CONTROL_SHEET
    from automations.recruiting_report.fill import open_by_key
    rows = open_by_key(CONTROL_SHEET).worksheet(SLACK_MAP_TAB).get_all_values()
    everyone: List[str] = []
    reps: Dict[str, str] = {}
    for r in rows[1:]:
        key = (r[0] if r else "").strip()
        uid = (r[1] if len(r) > 1 else "").strip()
        if not key or key.startswith("#") or not uid.startswith("U"):
            continue
        if key.upper() == "ALL":
            everyone.append(uid)
        else:
            reps[name_key(key)] = uid
    log("[verizon] who gets what: '%s' tab -> %d get the office PDF, %d rep(s) get their own" % (SLACK_MAP_TAB, len(everyone), len(reps)))
    return everyone, reps


def _state() -> dict:
    import json
    try:
        st = json.loads(DAILY_STATE_PATH.read_text())
        return st if isinstance(st, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _mark(today: dt.date, key: str) -> None:
    import json
    st = _state()
    day = st.setdefault(today.isoformat(), {"sent": []})
    if key not in day["sent"]:
        day["sent"].append(key)
    DAILY_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    DAILY_STATE_PATH.write_text(json.dumps(st, indent=1))


def send_daily(shots: Dict[str, Path], cards: Dict[str, Path], pdf: Path, today: Optional[dt.date] = None,
               dry: bool = False, log=print, group_extras: Sequence[Tuple[Path, str]] = (),
               resend: bool = False) -> int:
    """The daily send, as Lucy (Carlos 2026-12-06: "starting tomorrow once you
    have update send the reps their order log. send nico and i all of them
    in a file. Every monday send an individual screenshot of the comp plan +
    the churn tiers grid to the reps with the order log. Friday send it as
    well" / "lets send this [the Pay Card] every day as a separate
    screenshot with the reps order log"):

      * each rep on the 'VZ Rep Slack IDs' tab: their order log, then their
        Pay Card; on Monday and Friday the comp grid and the churn tiers
        card too, each its own message;
      * the ALL rows (Carlos, Nico, Taylor) together in one group DM: the
        PDF, Mon / Fri the comp grid, and `group_extras` -- the thread's
        Approval Rate by Week-Ending and Churn Rates by Rep pictures (Carlos
        2026-12-06: "also send us the approved rate by WE report and the
        churn table").

    Once a day per person per picture (state file), so a retry only sends
    what is missing. `resend` ignores today's state and sends everything
    again, each comment marked "corrected" -- for the day a pricing fix
    lands after the morning send (Carlos 2026-12-10: "this fix should start
    today"). -> number of failures."""
    today = today or dt.date.today()
    everyone, reps = slack_map(log=log)
    extras: List[Tuple[Path, str]] = []
    if today.weekday() in MON_FRI_EXTRAS:
        from automations.verizon_office import payout as PO
        try:
            # the comp grid carries the office churn box top-right (Carlos
            # 2026-12-06: the two cards "actually arent that different")
            extras.append((PO.render_png(OUT_DIR / ("verizon_payout_%s.png" % today.isoformat()), today=today), ":clipboard: *Verizon Comp Grid*"))
        except Exception as e:  # noqa: BLE001
            log("[verizon] rep DMs: comp grid / churn tiers pictures skipped: %s" % str(e)[:120])
    sent = set() if resend else set((_state().get(today.isoformat()) or {}).get("sent") or [])
    fix = ":arrows_counterclockwise: *corrected* — " if resend else ""
    client = None
    if not dry:
        from automations.icd_alerts.post import assert_posting_as_lucy
        from automations.shared.slack_metrics_post import _client
        client = _client()
        assert_posting_as_lucy(log=log)
    fails = 0

    def one(channel_for: str, key: str, path: Path, comment: str) -> None:
        nonlocal fails
        if key in sent:
            return
        if dry:
            log("[verizon] rep DMs (dry): %s <- %s" % (key, path.name))
            return
        try:
            ch = client.conversations_open(users=channel_for)["channel"]["id"]
            client.files_upload_v2(channel=ch, file=str(path), filename=path.name, initial_comment=fix + comment)
            _mark(today, key)
            sent.add(key)
        except Exception as e:  # noqa: BLE001
            fails += 1
            log("[verizon] rep DMs: %s FAILED: %s" % (key, str(e)[:120]))
    day = today.strftime("%b %d")
    for rep in sorted(shots):
        uid = reps.get(name_key(rep))
        if not uid:
            log("[verizon] rep DMs: no Slack id for %s on '%s' -- skipped" % (rep, SLACK_MAP_TAB))
            continue
        one(uid, "%s|%s|log" % (uid, rep), shots[rep], ":clipboard: *%s* — your Verizon order log, %s" % (rep, day))
        if rep in cards:
            one(uid, "%s|%s|card" % (uid, rep), cards[rep], ":bar_chart: *%s* — your %s, %s" % (rep, CARD_NAME, day))
        for k, (path, comment) in enumerate(extras):
            one(uid, "%s|%s|extra%d" % (uid, rep, k), path, comment)
    if everyone:
        # the ALL people (Carlos, Nico, Taylor) in one group DM: the PDF every
        # day and, Mon / Fri, the comp grid on its own -- no Pay Cards (Carlos
        # 2026-12-06: "nico and i will receive this as well in group text but
        # without the paycards. the comp grid separetly and the reps order
        # logs all in one file. Lets actually said to taylor nico and i")
        grp = ",".join(everyone)
        gkey = ",".join(sorted(everyone))
        for k, (path, comment) in enumerate(list(extras) + list(group_extras)):
            one(grp, "group|%s|extra%d" % (gkey, k), path, comment)
        one(grp, "group|%s|pdf" % gkey, pdf,
            ":clipboard: *Verizon Rep Order Logs* — every rep, a page each, %s" % day)
    log("[verizon] rep DMs: done, %d failure(s)" % fails)
    return fails


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rep", help="only reps whose name contains this")
    ap.add_argument("--today", help="YYYY-MM-DD (default: today)")
    ap.add_argument("--dm", help="Slack user id: DM the PDF as Lucy")
    ap.add_argument("--group", help="comma-separated Slack user ids: open a group DM with them (as Lucy) and "
                                    "post every rep's picture on its own, one message per rep (Carlos "
                                    "2026-12-06: 'send nico the reps order logs but send them individually "
                                    "by rep ... a group slack. you him and i')")
    ap.add_argument("--sample", help="Slack user id: DM that person what ONE rep (--rep) would get on a Monday -- order log, "
                                     "Pay Card, comp grid, churn tiers -- and the PDF, as a preview (Carlos 2026-12-06: "
                                     "'send me only a sample of what youre going to send tomorrow using williams stuff')")
    ap.add_argument("--send-daily", action="store_true", help="the daily send (reps their pictures, Carlos + Nico the PDF)")
    ap.add_argument("--send-daily-dry", action="store_true", help="say who would get what, send nothing")
    ap.add_argument("--resend", action="store_true", help="with --send-daily: send today's pictures again even if already "
                                                          "sent, each marked 'corrected' (a fix landed after the morning send)")
    a = ap.parse_args(argv)
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    shots, pdf, cards = build(today, only=a.rep)
    if a.send_daily or a.send_daily_dry:
        return 1 if send_daily(shots, cards, pdf, today, dry=a.send_daily_dry, resend=a.resend) else 0
    if a.sample:
        from automations.icd_alerts.post import assert_posting_as_lucy
        from automations.shared.slack_metrics_post import _client
        from automations.verizon_office import payout as PO
        client = _client()
        assert_posting_as_lucy(log=print)
        ch = client.conversations_open(users=a.sample)["channel"]["id"]
        rep = sorted(shots)[0]
        day = today.strftime("%b %d")
        client.chat_postMessage(channel=ch, text=":eyes: *Sample of the daily send* — what %s gets on a Monday (order log, Pay Card, comp grid); "
                                "then what the group gets (comp grid, the PDF)." % rep)
        grid = PO.render_png(OUT_DIR / ("verizon_payout_%s.png" % today.isoformat()), today=today)
        sends = [(shots[rep], ":clipboard: *%s* — your Verizon order log, %s" % (rep, day)),
                 (cards[rep], ":bar_chart: *%s* — your %s, %s" % (rep, CARD_NAME, day)),
                 (grid, ":clipboard: *Verizon Comp Grid*"),
                 (grid, ":clipboard: *Verizon Comp Grid* (the group's copy)"),
                 (pdf, ":clipboard: *Verizon Rep Order Logs* — every rep, a page each, %s" % day)]
        for path, comment in sends:
            client.files_upload_v2(channel=ch, file=str(path), filename=Path(path).name, initial_comment=comment)
        print("sample of %d message(s) sent to %s" % (len(sends), a.sample))
        return 0
    if a.group:
        from automations.icd_alerts.post import assert_posting_as_lucy
        from automations.shared.slack_metrics_post import _client
        client = _client()
        assert_posting_as_lucy(log=print)
        users = ",".join(u.strip() for u in a.group.split(",") if u.strip())
        channel = client.conversations_open(users=users)["channel"]["id"]
        client.chat_postMessage(channel=channel, text=":clipboard: *Verizon rep order logs* — %s, one picture per rep (%d reps). "
                                "Sale weeks Sun–Sat, paid the second Friday after once Credico approves the line; "
                                "Payout columns ride on what Credico paid once a line is paid." % (today.strftime("%B %d"), len(shots)))
        for rep, png in sorted(shots.items()):
            client.files_upload_v2(channel=channel, file=str(png), filename=png.name,
                                   initial_comment="*%s*" % rep)
        print("posted %d rep picture(s) to group %s" % (len(shots), channel))
    if a.dm:
        from automations.icd_alerts.post import assert_posting_as_lucy
        from automations.shared.slack_metrics_post import _client
        client = _client()
        assert_posting_as_lucy(log=print)
        # a file upload wants the DM's channel id (D...), not the person's U...
        # id (Slack: "input must match regex pattern ^[CGDZ", 2026-12-06)
        channel = client.conversations_open(users=a.dm)["channel"]["id"] if a.dm.startswith("U") else a.dm
        client.files_upload_v2(channel=channel, file=str(pdf), filename=pdf.name,
                               initial_comment=":clipboard: *Verizon Rep Order Logs* — %d reps, %s"
                               % (len(shots), today.strftime("%B %d")))
        print("sent %s to %s" % (pdf.name, a.dm))
    return 0


if __name__ == "__main__":
    sys.exit(main())
