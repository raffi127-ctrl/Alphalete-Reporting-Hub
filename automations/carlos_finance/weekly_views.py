"""Two weekly summary tabs on Carlos's Business & Personal P&L (Carlos 2026-12-06).

    "create your own version that wouldn't match mauds but is essentially the same thing just
     showing it your way. then also create one that matches mauds"

Maud fills "Carlos' Finances" in his old Monthly PNL by hand-ish on Fridays
(automations/rc_weekly_financials). These two tabs give him the same picture, rebuilt daily on
Lucy 2 from data this P&L already has — Maud's sheet is only READ (for the comparison row).

1. "Weekly Summary"            — my way: Sun–Sat weeks (same as Business Weekly), actual bank +
                                 card charges, overrides by the week they were earned.
2. "Weekly Summary (Maud's way)" — Maud's rows, her "WE <Sunday>" columns and her rules
                                 (rc_weekly_financials/RUNBOOK.md): spending from the Mon–Sun week
                                 one back, Apex pay period ending a week before the WE, ARS = −850,
                                 Local Office Profits from the Vantura P&L 2026 board, overrides by
                                 Tableau week. Fixed staff pay comes from a small box on the tab that
                                 Carlos can edit. Bottom rows compare with Maud's own sheet.

Python 3.9-safe. Run:  python -m automations.carlos_finance.weekly_views [--dry-run]
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
from collections import defaultdict

from automations.carlos_finance.tiller_sync import PNL, _svc, log

TAB_MINE = "Weekly Summary"
TAB_MAUD = "Weekly Summary (Maud's way)"
WEEKS = 8
EPOCH = dt.date(1899, 12, 30)
VANTURA = "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"   # Vantura Master Sales Board, tab P&L 2026 (read only)
MAUD_SHEET = "1HYnmAVCZn6LaWgXEPZItCB9E2bMdXFBxBwbXorkScm8"  # Carlos's old Monthly PNL — READ ONLY, never write
MAUD_TAB = "Carlos' Finances"

NICO_ACH = re.compile(r"HIGH VALUE ACQU", re.I)              # Nico's office paying Carlos (management fee)
NICO_SEC = re.compile(r"Nicolas Murrugarra", re.I)          # 'Security Transfer From Nicolas Murrugarra …'
RAF_OFFICE = re.compile(r"ALPHALETE MARKET", re.I)          # Raf's office paying Carlos for his reps' sales (income)
RENT_PAYEE = re.compile(r"CCINORTHHWY360LP", re.I)          # office landlord (Maud: always rent)
MAUD_PAYEE = re.compile(r"ALPHALETEMARKETINGGROUP", re.I)   # Maud's bonus (Maud 2026-11-27: go by payee)
TIA = re.compile(r"ZELLE PAYMENT TO ELVIA", re.I)           # Tia (aunt), $200/week by Zelle
ADP_PAYROLL = {"Commissions & Wages (ADP)", "Payroll Taxes (ADP)"}   # rep + staff pay: in gross profit / staff rows
FIXED_DEFAULT = [("Taylor (Compliance)", 1120), ("Val (Admin / Recruiter) base", 1120),
                 ("Sandy's (Admin) base", 1120)]   # Maud's sheet as of WE 12.6 (Erika was $0 — not shown, Carlos 12/6)
FIXED_APEX = {"val": "valeria rodea", "sandy": "sandy samaniego"}   # "base" people also get their Apex net-pay additions
SKIP_IF_ZERO = ("in", "out", "draw", "memo")   # Carlos 12/6: "someone getting zero doesn't need to be shown"

COLORS = {"head": (0.07, 0.13, 0.24), "in": (0.90, 0.96, 0.89), "out": (0.99, 0.92, 0.90),
          "net": (0.13, 0.13, 0.13), "bal": (0.93, 0.93, 0.93), "debt": (0.99, 0.91, 0.80), "cmp": (0.95, 0.95, 1.0),
          "draw": (0.96, 0.92, 0.99), "memo": (0.97, 0.97, 0.90)}


# ------------------------------------------------------------------ helpers
def money(x) -> float:
    if isinstance(x, (int, float)):
        return float(x)
    t = str(x or "").replace("$", "").replace(",", "").strip()
    neg = t.startswith("(") or t.startswith("-")
    t = t.strip("()-").strip()
    try:
        return -float(t) if neg else float(t)
    except ValueError:
        return 0.0


def pdate(x):
    if isinstance(x, (int, float)):
        return EPOCH + dt.timedelta(days=int(x))
    for f in ("%b %d, %Y", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            return dt.datetime.strptime(str(x).strip(), f).date()
        except ValueError:
            pass
    return None


def rgb(t):
    return {"red": t[0], "green": t[1], "blue": t[2]}


class Data:
    """Everything both tabs need, read once."""

    def __init__(self, s):
        self.s = s
        g = lambda rng, opt="FORMATTED_VALUE": s.values().get(spreadsheetId=PNL, range=rng, valueRenderOption=opt).execute().get("values", [])  # noqa: E731
        lv = g("Ledger!A1:L20000")
        h = lv[0]
        ix = {k: h.index(k) for k in ("Date", "Week Ending", "Account", "Side", "Description", "Amount", "Category", "Full Description")}
        self.ledger = []
        for r in lv[1:]:
            r = r + [""] * len(h)
            d = pdate(r[ix["Date"]])
            if d:
                self.ledger.append({"date": d, "we": pdate(r[ix["Week Ending"]]), "acct": r[ix["Account"]], "side": r[ix["Side"]], "short": r[ix["Description"]],
                                    "amt": money(r[ix["Amount"]]), "cat": r[ix["Category"]], "desc": str(r[ix["Full Description"]]).upper()})
        self.sec = [{"date": pdate(r[0]), "expl": r[1], "kind": r[2], "amt": money(r[4])}
                    for r in g("'Security Ledger'!A2:E5000") if len(r) >= 5 and pdate(r[0])]
        self.icd = [(pdate(r[0]), pdate(r[1]), money(r[5])) for r in g("'Override by ICD (Tableau)'!A2:F5000") if len(r) >= 6 and pdate(r[0])]
        # Credico overrides (Nico, Jahvid, Abel…) live on their own tab and post ~2 weeks late. Week (Sun) -> P&L Sat.
        self.credico = defaultdict(float)
        for r in g("'Credico Overrides (Tableau)'!A2:E2000", "UNFORMATTED_VALUE"):
            wk = pdate(r[3]) if len(r) >= 5 and str(r[1]).startswith("Override Grand Total") else None   # "Period Total" rows -> None
            if wk:
                self.credico[wk + dt.timedelta(days=6)] += money(r[4])
        ap = g("'Apex Net Pay Detail'!A1:J2000")
        ah = ap[0]
        self.apex = [dict(zip(ah, r + [""] * len(ah))) for r in ap[1:] if r]
        pv = g("'Payroll (Apex)'!A1:N400")
        ph = [str(x).strip() for x in pv[0]] if pv else []
        self.payroll = {}   # paid-in week (Sat) -> {column: amount}
        skip_cols = ("Period start", "Period end (Sun)", "Paid in week ending (Sat)", "Source file", "Rep share")
        for r in pv[1:]:
            r = r + [""] * len(ph)
            wk = pdate(r[ph.index("Paid in week ending (Sat)")]) if "Paid in week ending (Sat)" in ph else None
            if wk:
                self.payroll[wk] = {k: money(r[i]) for i, k in enumerate(ph) if k not in skip_cols}
        bw = g("'Business Weekly'!A1:AAJ300", "UNFORMATTED_VALUE")
        self.bw_cols = {EPOCH + dt.timedelta(days=int(x)): j for j, x in enumerate(bw[3]) if isinstance(x, (int, float)) and x > 40000}
        self.bw_rows = {}
        for i, r in enumerate(bw):
            if r and str(r[0]).strip() and str(r[0]).strip() not in self.bw_rows:
                self.bw_rows[str(r[0]).strip()] = i
        self.bw = bw
        self.current_week = pdate(bw[3][2]) if len(bw) > 3 and len(bw[3]) > 2 else None   # C4 = in-progress week (Sat)

    def bwv(self, label: str, week: dt.date) -> float:
        i, j = self.bw_rows.get(label), self.bw_cols.get(week)
        if i is None or j is None or j >= len(self.bw[i]):
            return 0.0
        return money(self.bw[i][j])

    def waiting_on_deposit(self, week) -> bool:
        """Carlos 12/11: until the week's SCI deposit is in the bank feed, rep pay (Apex) is already counted, so
        gross profit / net look like a loss that isn't real. Same rule as the Dashboard tiles (C4+4 >= TODAY())."""
        return self.bwv("SCI deposits (gross)", week) == 0 and (dt.date.today() - week).days <= 4

    def has_bw(self, week):
        return week in self.bw_cols

    # sums over a date window (inclusive)
    def led(self, lo, hi, pred) -> float:
        return round(sum(t["amt"] for t in self.ledger if lo <= t["date"] <= hi and pred(t)), 2)

    def nico_fee(self, lo, hi) -> float:
        ach = self.led(lo, hi, lambda t: t["amt"] > 0 and NICO_ACH.search(t["desc"]))
        sec = sum(x["amt"] for x in self.sec if lo <= x["date"] <= hi and x["amt"] > 0 and NICO_SEC.search(x["expl"]) and "transfer" in x["expl"].lower())
        return round(ach + sec, 2)

    def outside_deals(self, lo, hi) -> float:
        """Security burns/deductions + transfers to/from other ICDs (not Nico's fee, not payouts to the bank)."""
        return round(sum(x["amt"] for x in self.sec if lo <= x["date"] <= hi and (
            x["kind"] == "Deduction" or (x["kind"].startswith("Transfer") and not NICO_SEC.search(x["expl"])))), 2)

    def apex_rows(self, period_end):
        return [r for r in self.apex if pdate(r.get("Period end (Sun)")) == period_end]


# ------------------------------------------------------------------ tab 1: my way
def mine(d: Data):
    weeks = [w for w in sorted(d.bw_cols, reverse=True) if d.current_week and w <= d.current_week][:WEEKS]
    hdr = ["Week (Sun–Sat)"] + ["%s – %s" % ((w - dt.timedelta(days=6)).strftime("%b %-d"), w.strftime("%b %-d")) for w in weeks]
    rows, kinds = [], []

    def add(label, vals, kind):
        if kind in SKIP_IF_ZERO and all(isinstance(v, (int, float)) and abs(v) < 0.005 for v in vals):
            return
        rows.append([label] + [round(v, 2) + 0.0 if isinstance(v, (int, float)) else v for v in vals])
        kinds.append(kind)

    def per(fn):
        return [fn(w, w - dt.timedelta(days=6)) for w in weeks]

    nico = per(lambda w, lo: d.nico_fee(lo, w))
    ovr = per(lambda w, lo: sum(a for _, pw, a in d.icd if pw == w))   # by the week earned (Carlos 12/6: keep it this way)
    raf = per(lambda w, lo: d.led(lo, w, lambda t: t["amt"] > 0 and t["cat"] == "Other Business Income" and RAF_OFFICE.search(t["desc"])))
    raf_loan = per(lambda w, lo: d.led(lo, w, lambda t: t["cat"] == "Loan from Raf (received)"))
    icd_in = per(lambda w, lo: round(sum(x["amt"] for x in d.sec if lo <= x["date"] <= w and x["amt"] > 0
                                         and x["kind"].startswith("Transfer") and not NICO_SEC.search(x["expl"])), 2))
    other_in = per(lambda w, lo: d.led(lo, w, lambda t: t["side"] == "Business" and t["amt"] > 0 and t["cat"] in (
        "Profit Sharing & JV Income", "Rent Reimbursement", "Cash & Check Deposits", "Other Business Income")
        and not NICO_ACH.search(t["desc"]) and not RAF_OFFICE.search(t["desc"])))
    wait = [d.waiting_on_deposit(w) for w in weeks]
    gp = ["waiting on deposit" if x else d.bwv("GROSS PROFIT", w) for w, x in zip(weeks, wait)]
    # Credico on its own row (Carlos 12/11). Weeks newer than the last Credico week aren't $0, they just haven't posted.
    last_cred = max(d.credico, default=None)
    cred = ["not in yet" if last_cred is None or w > last_cred else round(d.credico.get(w, 0.0), 2) for w in weeks]
    num = lambda v: v if isinstance(v, (int, float)) else 0.0  # noqa: E731  text cells count as 0 in totals
    cap = per(lambda w, lo: d.bwv("Captainship Bonus", w))
    add("MONEY IN", [""] * len(weeks), "sec_in")
    add("Local office gross profit (SCI deposits − rep pay)", gp, "in")
    add("Overrides earned (Tableau, by week earned)", ovr, "in")
    add("Credico overrides earned (Nico, Jahvid, Abel)", cred, "in")
    add("Nico's management fee", nico, "in")
    add("Raf's office (pay for your reps' sales)", raf, "in")
    add("Transfers in from other ICDs (Lamine…)", icd_in, "in")
    add("Loans from Raf (to pay back)", raf_loan, "in")
    add("Captainship bonus", cap, "in")
    add("Other business income", other_in, "in")
    tin = [sum(num(v) for v in x) for x in zip(gp, ovr, cred, nico, raf, icd_in, raf_loan, cap, other_in)]
    add("TOTAL MONEY IN", tin, "tot_in")

    pr = lambda w, k: d.payroll.get(w, {}).get(k, 0.0)  # noqa: E731  Payroll (Apex), by the week it was paid
    out_lines = [("Owner pay (salary, Apex)", lambda w: -pr(w, "Owner gross")),
                 # Carlos 12/6: owner draws go in Money Out, right under owner pay (not their own section)
                 ("Owner draws through payroll (NPAs to you)", lambda w: -(pr(w, "Owner net-pay additions: DRAWS") + pr(w, "Owner net-pay additions: other"))),
                 ("Owner draws straight from the bank", lambda w: d.bwv("Owner Draw / Withdrawal", w)),
                 ("Admin pay (Apex)", lambda w: -pr(w, "Office Admins gross")),
                 ("Admin & rep bonuses (NPAs)", lambda w: -(pr(w, "Admin net-pay additions") + pr(w, "Rep net-pay additions")) + pr(w, "Net pay deductions")),
                 ("Payroll taxes & fees", lambda w: d.bwv("Payroll taxes / fees", w)),
                 ("Burns & transfers to other ICDs", lambda w: round(sum(x["amt"] for x in d.sec if w - dt.timedelta(days=6) <= x["date"] <= w and x["amt"] < 0
                                                                         and (x["kind"] == "Deduction" or x["kind"].startswith("Transfer"))), 2)),
                 ("Zelle & checks to people", lambda w: d.bwv("Zelle & checks to people", w)),
                 ("Indeed", lambda w: d.bwv("Recruiting - Indeed", w)),
                 ("ARS interviewers", lambda w: d.bwv("Recruiting - ARS", w)),
                 ("Other recruiting (Jobs2Me, Rubix…)", lambda w: d.bwv("Recruiting - Other", w)),
                 ("Rent & facilities", lambda w: d.bwv("Rent & Facilities", w)),
                 ("Food & team events", lambda w: d.bwv("Meals & Team Events", w)),
                 ("Travel", lambda w: d.bwv("Travel", w)),
                 ("Phone, software & office", lambda w: d.bwv("Office subtotal", w) - d.bwv("Rent & Facilities", w)),
                 ("Bank fees, taxes & insurance", lambda w: d.bwv("Financial subtotal", w)),
                 ("Other business spending", lambda w: d.bwv("Other Business Expense", w))]
    add("MONEY OUT", [""] * len(weeks), "sec_out")
    tout = [0.0] * len(weeks)
    for label, fn in out_lines:
        vals = [fn(w) for w in weeks]
        if label == "Payroll taxes & fees":   # = ADP bank withdrawals − Apex pay, so it goes positive until ADP posts
            vals = ["waiting on ADP" if v > 0 and (dt.date.today() - w).days <= 4 else v for v, w in zip(vals, weeks)]
        tout = [a + num(b) for a, b in zip(tout, vals)]
        add(label, vals, "out")
    add("TOTAL MONEY OUT", tout, "tot_out")
    net = ["waiting on deposit" if x else a + b for a, b, x in zip(tin, tout, wait)]
    add("NET (money in − money out)", net, "net")
    add("BALANCES (end of week)", [""] * len(weeks), "sec_bal")
    bank = [d.bwv("TOTAL CASH", w) - d.bwv("Business Security (SCI)", w) for w in weeks]
    sec = [d.bwv("Business Security (SCI)", w) for w in weeks]
    cards = [d.bwv("TOTAL CARDS OWED", w) for w in weeks]
    add("Money in the bank", bank, "bal")
    add("Money in Security", sec, "bal")
    add("TOTAL CASH", [a + b for a, b in zip(bank, sec)], "tot_bal")
    add("Credit card debt", cards, "debt")
    add("AFTER CARD DEBT", [a + b + c for a, b, c in zip(bank, sec, cards)], "tot_debt")
    note = ("My version · Sun–Sat weeks like Business Weekly · every bank + card charge, by the day it hit · "
            "overrides by the week they were earned · rebuilt daily on Lucy 2")
    return "Carlos — Weekly Summary", note, hdr, rows, kinds, None


# ------------------------------------------------------------------ tab 2: Maud's way
def fixed_box(s) -> dict:
    """Fixed weekly pay Carlos can edit (box at L4 on Maud's-way tab): any name + $ per week becomes a row.
    Seeded with Maud's numbers. Applies to the NEWEST WE only — older WE columns keep what they showed."""
    try:
        v = s.values().get(spreadsheetId=PNL, range="'%s'!L5:M30" % TAB_MAUD, valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
    except Exception:  # noqa: BLE001
        v = []
    got = {str(r[0]).strip(): money(r[1]) for r in v if len(r) >= 2 and str(r[0]).strip()}
    return got or dict(FIXED_DEFAULT)


def shown_before(s) -> dict:
    """What the Maud's-way tab shows now: {row label: {"WE 12.6": value}} — older WEs keep their fixed pay."""
    try:
        v = s.values().get(spreadsheetId=PNL, range="'%s'!A4:J80" % TAB_MAUD, valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
    except Exception:  # noqa: BLE001
        return {}
    if not v:
        return {}
    hd = [str(x).strip() for x in v[0]]
    return {str(r[0]).strip(): {hd[j]: r[j] for j in range(1, min(len(r), len(hd))) if isinstance(r[j], (int, float))} for r in v[1:] if r}


def vantura(s) -> dict:
    try:
        v = s.values().get(spreadsheetId=VANTURA, range="'P&L 2026'!A1:BZ15").execute().get("values", [])
    except Exception as e:  # noqa: BLE001
        log("vantura board not readable: %s" % str(e)[:80])
        return {}
    row = next((r for r in v if r and str(r[0]).lower().startswith("total gross profit (no captain")), None)
    if not row:
        return {}
    out = {}
    for j, hd in enumerate(v[0]):
        m = re.match(r"WE (\d+)/(\d+)$", str(hd).strip())
        if m and j < len(row) and str(row[j]).strip():
            mo, dy = int(m.group(1)), int(m.group(2))
            today = dt.date.today()
            yr = today.year if mo <= today.month + 1 else today.year - 1
            out[dt.date(yr, mo, dy)] = money(row[j])
    return out


def maud_sheet(s) -> dict:
    """Maud's own Est Net Profit / TOTAL by WE (her sheet, read only) — for the comparison rows."""
    try:
        v = s.values().get(spreadsheetId=MAUD_SHEET, range="'%s'!A1:Z60" % MAUD_TAB.replace("'", "''")).execute().get("values", [])
    except Exception as e:  # noqa: BLE001
        log("Maud's sheet not readable: %s" % str(e)[:80])
        return {}
    cols = {}
    for j, hd in enumerate(v[0] if v else []):
        m = re.match(r"WE (\d+)\.(\d+)$", str(hd).strip())
        if m:
            cols[j] = (int(m.group(1)), int(m.group(2)))
    out = defaultdict(dict)
    for r in v:
        if r and str(r[0]).strip() in ("Est Net Profit", "TOTAL Expenses", "TOTAL $$$$$"):
            for j, (mo, dy) in cols.items():
                if j < len(r) and str(r[j]).strip():
                    today = dt.date.today()
                    yr = today.year if mo <= today.month + 1 else today.year - 1
                    out[str(r[0]).strip()][dt.date(yr, mo, dy)] = money(r[j])
    return out


def maud(d: Data):
    today = dt.date.today()
    newest = today + dt.timedelta(days=(6 - today.weekday()) % 7)     # coming Sunday (today if Sunday) = Maud's newest WE
    wes = [newest - dt.timedelta(days=7 * k) for k in range(WEEKS)]
    fixed = fixed_box(d.s)
    vant = vantura(d.s)
    theirs = maud_sheet(d.s)
    hdr = ["Override Week"] + ["WE %d.%d" % (w.month, w.day) for w in wes]
    rows, kinds = [], []

    def add(label, vals, kind):
        if kind in SKIP_IF_ZERO and all(isinstance(v, (int, float)) and abs(v) < 0.005 for v in vals):
            return
        rows.append([label] + [round(v, 2) + 0.0 if isinstance(v, (int, float)) else v for v in vals])
        kinds.append(kind)

    def win(we):          # the Mon–Sun week one back
        hi = we - dt.timedelta(days=7)
        return hi - dt.timedelta(days=6), hi

    def apex(we, section=None, name=None, field="Net pay addition"):
        rows_ = d.apex_rows(we - dt.timedelta(days=7))
        return round(sum(money(r.get(field)) for r in rows_ if (section is None or r.get("Section") == section)
                         and (name is None or str(r.get("Name", "")).lower() == name)), 2)

    lines = []
    lines.append(("Personal Pay", [-round(apex(w, "Owner", field="Gross pay") * 1.12, 2) for w in wes]))
    lines.append(("NPA - Owner's Draw", [-apex(w, "Owner") for w in wes]))
    before = shown_before(d.s)
    for name, amt in fixed.items():          # fixed pay: the box sets the newest WE; older WEs keep what they showed
        label = re.sub(r"\s+base$", "", name).strip()
        key = next((k for k in FIXED_APEX if label.lower().startswith(k)), None)
        vals = []
        for i, w in enumerate(wes):
            h = "WE %d.%d" % (w.month, w.day)
            if i > 0 and h in before.get(label, {}):
                vals.append(money(before[label][h]))
            else:
                vals.append(-(amt + (apex(w, name=FIXED_APEX[key]) if key else 0.0)) if amt else 0.0)
        lines.append((label, vals))
    # Maud's order: Taylor, then Tia (aunt), then the rest of the fixed pay
    lines.insert(min(3, len(lines)), ("Tia (aunt)", [d.led(*win(w), lambda t: TIA.search(t["desc"]) is not None) for w in wes]))
    lines.append(("Sebastian's Bonus", [-apex(w, name="sebastian avellaneda") for w in wes]))
    lines.append(("Cinthya's Bonus", [-apex(w, name="cinthya reyes") for w in wes]))
    maud_b = [d.led(*win(w), lambda t: t["amt"] < 0 and MAUD_PAYEE.search(t["desc"]) is not None) for w in wes]
    lines.append(("Maud's Bonus", maud_b))
    lines.append(("Nico's Management Fee", [d.nico_fee(*win(w)) for w in wes]))
    indeed = [d.led(*win(w), lambda t: t["cat"] == "Recruiting - Indeed") for w in wes]
    lines.append(("Indeed Charges", indeed))
    lines.append(("Outside Deals", [d.outside_deals(*win(w)) for w in wes]))
    lines.append(("ARS - interviewers", [-850.0] * len(wes)))
    rent = [d.led(*win(w), lambda t: t["amt"] < 0 and RENT_PAYEE.search(t["desc"]) is not None) for w in wes]
    lines.append(("Rent/Utilities", rent))
    food = [d.led(*win(w), lambda t: t["side"] == "Business" and t["cat"] == "Meals & Team Events") for w in wes]
    travel = [d.led(*win(w), lambda t: t["side"] == "Business" and t["cat"] == "Travel") for w in wes]
    lines.append(("Food/Team Nights", food))
    lines.append(("Travel/Entertainment", travel))
    skip = ADP_PAYROLL | {"Recruiting - Indeed", "Meals & Team Events", "Travel"}

    def invest(we):
        lo, hi = win(we)
        spend = d.led(lo, hi, lambda t: t["side"] == "Business" and t["amt"] < 0 and t["cat"] not in skip
                      and t["cat"] not in ("Transfer / Card Payment",) and not RENT_PAYEE.search(t["desc"]) and not MAUD_PAYEE.search(t["desc"]))
        return round(spend + 850, 2)   # actual ARS sits in here; Maud's flat −850 row already counts it
    lines.append(("Investment into local office", [invest(w) for w in wes]))

    add("Carlos' Monthly Expenses", [""] * len(wes), "sec_out")
    tot = [0.0] * len(wes)
    for label, vals in lines:
        tot = [a + b for a, b in zip(tot, vals)]
        add(label, vals, "out" if label != "Nico's Management Fee" else "in")
    add("TOTAL Expenses", tot, "tot_out")
    lo_prof = [vant.get(w - dt.timedelta(days=7), 0.0) for w in wes]
    ovr = [0.0 if i == 0 else round(sum(a for wk, _, a in d.icd if wk == w), 2) for i, w in enumerate(wes)]
    add("Local Office Profits (week prior)", lo_prof, "in")
    add("Overrides", ovr, "in")
    gross = [a + b for a, b in zip(lo_prof, ovr)]
    add("Est Gross Prof", gross, "tot_in")
    add("Est Net Profit", [a + b for a, b in zip(gross, tot)], "net")

    def bal(we, label):
        sat = we - dt.timedelta(days=1)
        if not d.has_bw(sat):
            sat = max((w for w in d.bw_cols if w <= sat), default=None)
        return d.bwv(label, sat) if sat else 0.0
    cards = [bal(w, "TOTAL CARDS OWED") for w in wes]
    sec = [bal(w, "Business Security (SCI)") for w in wes]
    bank = [bal(w, "TOTAL CASH") - s_ for w, s_ in zip(wes, sec)]
    add("Total CC Debt", cards, "debt")
    add("Total Debt", cards, "tot_debt")
    add("Money in the Bank", bank, "bal")
    add("Money in Security", sec, "bal")
    add("TOTAL $$$$$", [a + b for a, b in zip(bank, sec)], "tot_bal")
    add("COMPARE WITH MAUD'S SHEET", [""] * len(wes), "sec_cmp")
    mn = [theirs.get("Est Net Profit", {}).get(w, "") for w in wes]
    add("Maud's Est Net Profit", mn, "cmp")
    mine_net = [a + b for a, b in zip(gross, tot)]
    add("Difference (this tab − Maud's)", [round(a - b, 2) if isinstance(b, float) else "" for a, b in zip(mine_net, mn)], "cmp")
    note = ("Maud's rows + rules · column WE <Sunday> uses spending from the Mon–Sun week one back · Apex period ending a week "
            "before · ARS flat −850 · Local Office Profits from the Vantura P&L 2026 board · fixed pay from the box on the right (edit it)")
    return "Carlos' Monthly Expenses — Maud's way", note, hdr, rows, kinds, fixed


# ------------------------------------------------------------------ write
def write(s, tab, title, note, hdr, rows, kinds, fixed, dry):
    if dry:
        print("\n== %s\n%s" % (tab, " | ".join(hdr)))
        for r in rows:
            print("  " + " | ".join(("%.0f" % x) if isinstance(x, float) else str(x) for x in r))
        return
    meta = {x["properties"]["title"]: x["properties"]["sheetId"] for x in s.get(spreadsheetId=PNL, fields="sheets.properties").execute()["sheets"]}
    if tab not in meta:
        r = s.batchUpdate(spreadsheetId=PNL, body={"requests": [{"addSheet": {"properties": {"title": tab, "gridProperties": {
            "rowCount": 80, "columnCount": 16, "frozenRowCount": 4, "frozenColumnCount": 1, "hideGridlines": True}}}}]}).execute()
        meta[tab] = r["replies"][0]["addSheet"]["properties"]["sheetId"]
    gid = meta[tab]
    ncol = len(hdr)
    s.values().clear(spreadsheetId=PNL, range="'%s'!A1:J80" % tab).execute()
    stamp = "Updated %s" % dt.datetime.now().strftime("%a %b %-d, %-I:%M %p")
    body = [[title], [note], [stamp], hdr] + rows
    s.values().update(spreadsheetId=PNL, range="'%s'!A1" % tab, valueInputOption="RAW", body={"values": body}).execute()
    if fixed is not None:
        fixed = {k: v for k, v in fixed.items() if v}
        s.values().clear(spreadsheetId=PNL, range="'%s'!L4:M30" % tab).execute()
        s.values().update(spreadsheetId=PNL, range="'%s'!L4" % tab, valueInputOption="RAW",
                          body={"values": [["Fixed weekly pay (edit me)", hdr[1] + " (newest)"]] + [[k, v] for k, v in fixed.items()]}).execute()
        s.batchUpdate(spreadsheetId=PNL, body={"requests": [{"repeatCell": {"range": {"sheetId": gid, "startRowIndex": 3, "endRowIndex": 30, "startColumnIndex": 11, "endColumnIndex": 13},
                                                                             "cell": {"userEnteredFormat": {}}, "fields": "userEnteredFormat"}}]}).execute()
    reqs = [{"unmergeCells": {"range": {"sheetId": gid, "startRowIndex": 0, "endRowIndex": 80, "startColumnIndex": 0, "endColumnIndex": 10}}},
            {"repeatCell": {"range": {"sheetId": gid, "startRowIndex": 0, "endRowIndex": 80, "startColumnIndex": 0, "endColumnIndex": 10},
                            "cell": {"userEnteredFormat": {}}, "fields": "userEnteredFormat"}},
            {"updateDimensionProperties": {"range": {"sheetId": gid, "dimension": "COLUMNS", "startIndex": 0, "endIndex": 1}, "properties": {"pixelSize": 330}, "fields": "pixelSize"}},
            {"updateDimensionProperties": {"range": {"sheetId": gid, "dimension": "COLUMNS", "startIndex": 1, "endIndex": ncol}, "properties": {"pixelSize": 118}, "fields": "pixelSize"}}]
    # title/notes sit in col A and spill right (col A is frozen, so no merges)
    fmt = lambda r0, r1, c0, c1, f, fields: reqs.append({"repeatCell": {"range": {"sheetId": gid, "startRowIndex": r0, "endRowIndex": r1, "startColumnIndex": c0, "endColumnIndex": c1}, "cell": {"userEnteredFormat": f}, "fields": "userEnteredFormat(%s)" % fields}})  # noqa: E731
    fmt(0, 1, 0, ncol, {"textFormat": {"bold": True, "fontSize": 15}}, "textFormat")
    fmt(1, 3, 0, ncol, {"textFormat": {"italic": True, "fontSize": 9, "foregroundColor": rgb((0.4, 0.4, 0.4))}, "wrapStrategy": "OVERFLOW_CELL"}, "textFormat,wrapStrategy")
    fmt(3, 4, 0, ncol, {"backgroundColor": rgb(COLORS["head"]), "horizontalAlignment": "CENTER", "textFormat": {"bold": True, "foregroundColor": rgb((1, 1, 1))}}, "backgroundColor,horizontalAlignment,textFormat")
    fmt(4, 4 + len(rows), 1, ncol, {"numberFormat": {"type": "CURRENCY", "pattern": "$#,##0;-$#,##0;$0"}, "horizontalAlignment": "CENTER"}, "numberFormat,horizontalAlignment")
    border = {"style": "SOLID", "color": rgb((0.75, 0.75, 0.75))}
    for i, k in enumerate(kinds):
        r0 = 4 + i
        base = k.replace("sec_", "").replace("tot_", "")
        bg = COLORS.get(base, (1, 1, 1))
        bold = k.startswith(("sec_", "tot_")) or k == "net"
        white = k in ("net",) or k.startswith("sec_")
        f = {"backgroundColor": rgb(COLORS["head"] if k.startswith("sec_") else bg), "textFormat": {"bold": bold, "foregroundColor": rgb((1, 1, 1) if white else (0.1, 0.1, 0.1))},
             "borders": {"bottom": border}}
        fmt(r0, r0 + 1, 0, ncol, f, "backgroundColor,textFormat,borders")
    # Carlos 12/6: "some centering and line bordering is needed" — every cell centered, full grid lines
    fmt(3, 4 + len(rows), 0, ncol, {"horizontalAlignment": "CENTER", "verticalAlignment": "MIDDLE"}, "horizontalAlignment,verticalAlignment")
    grid = {"style": "SOLID", "color": rgb((0.55, 0.55, 0.55))}
    outer = {"style": "SOLID_MEDIUM", "color": rgb((0.1, 0.1, 0.1))}

    def box(r0, r1, c0, c1):
        reqs.append({"updateBorders": {"range": {"sheetId": gid, "startRowIndex": r0, "endRowIndex": r1, "startColumnIndex": c0, "endColumnIndex": c1},
                                       "top": outer, "bottom": outer, "left": outer, "right": outer, "innerHorizontal": grid, "innerVertical": grid}})
    box(3, 4 + len(rows), 0, ncol)
    for i, k in enumerate(kinds):                       # heavier line above each section + under each total
        if k.startswith(("sec_", "tot_")) or k == "net":
            reqs.append({"updateBorders": {"range": {"sheetId": gid, "startRowIndex": 4 + i, "endRowIndex": 5 + i, "startColumnIndex": 0, "endColumnIndex": ncol},
                                           "top": outer, "bottom": outer}})
    if fixed is not None:
        box(3, 4 + len(fixed), 11, 13)
    # net row: green when positive, red when negative
    rng = {"sheetId": gid, "startRowIndex": 4, "endRowIndex": 4 + len(rows), "startColumnIndex": 1, "endColumnIndex": ncol}
    reqs += [{"deleteConditionalFormatRule": {"sheetId": gid, "index": 0}} for _ in range(_n_cf(s, gid))]
    for cond, col_ in (("<0", (0.85, 0.15, 0.15)), (">0", (0.10, 0.55, 0.20))):
        reqs.append({"addConditionalFormatRule": {"index": 0, "rule": {"ranges": [rng], "booleanRule": {
            "condition": {"type": "CUSTOM_FORMULA", "values": [{"userEnteredValue": '=AND(REGEXMATCH($A5,"^(NET|Est Net Profit|LEFT AFTER)"),ISNUMBER(B5),B5%s)' % cond}]},
            "format": {"backgroundColor": rgb(col_), "textFormat": {"bold": True, "foregroundColor": rgb((1, 1, 1))}}}}}})
    if fixed is not None:
        fmt(3, 4, 11, 13, {"backgroundColor": rgb(COLORS["head"]), "textFormat": {"bold": True, "foregroundColor": rgb((1, 1, 1))}}, "backgroundColor,textFormat")
        fmt(4, 4 + len(fixed), 11, 13, {"backgroundColor": rgb((1.0, 0.98, 0.85))}, "backgroundColor")
        fmt(4, 4 + len(fixed), 12, 13, {"numberFormat": {"type": "CURRENCY", "pattern": "$#,##0"}}, "numberFormat")
        reqs.append({"updateDimensionProperties": {"range": {"sheetId": gid, "dimension": "COLUMNS", "startIndex": 11, "endIndex": 12}, "properties": {"pixelSize": 220}, "fields": "pixelSize"}})
        reqs.append({"updateDimensionProperties": {"range": {"sheetId": gid, "dimension": "COLUMNS", "startIndex": 12, "endIndex": 13}, "properties": {"pixelSize": 150}, "fields": "pixelSize"}})
    s.batchUpdate(spreadsheetId=PNL, body={"requests": reqs}).execute()
    log("%s: %d rows × %d weeks written" % (tab, len(rows), ncol - 1))


def _n_cf(s, gid) -> int:
    for sh in s.get(spreadsheetId=PNL, fields="sheets(properties.sheetId,conditionalFormats)").execute()["sheets"]:
        if sh["properties"]["sheetId"] == gid:
            return len(sh.get("conditionalFormats", []))
    return 0


# ------------------------------------------------------------------ side boxes on my tab (Carlos 12/6)
def mine_boxes(s, d: Data, dry: bool) -> None:
    """Right of the Weekly Summary table:
    1. the same fixed weekly pay box as Maud's-way tab (mirrored by formula — edit it there, one place);
    2. Food & team nights, line by line, for the newest week that has any (this week once charges
       show up, else last week)."""
    weeks = [w for w in sorted(d.bw_cols, reverse=True) if d.current_week and w <= d.current_week][:2]
    food = []
    wk = None
    for w in weeks:
        lo = w - dt.timedelta(days=6)
        food = sorted((t for t in d.ledger if lo <= t["date"] <= w and t["side"] == "Business" and t["cat"] == "Meals & Team Events"),
                      key=lambda t: t["amt"])   # biggest first
        if food:
            wk = w
            break
    label = "%s – %s" % ((wk - dt.timedelta(days=6)).strftime("%b %-d"), wk.strftime("%b %-d")) if wk else "no charges yet"
    food_rows = [[str(t["short"]).strip()[:34], t["amt"]] for t in food]   # Carlos 12/6: just where + amount
    total = round(sum(t["amt"] for t in food), 2)
    if dry:
        print("\n== food box (%s): %d charges, total %.2f" % (label, len(food), total))
        for r in food_rows:
            print("  ", r)
        return
    meta = {x["properties"]["title"]: x["properties"]["sheetId"] for x in s.get(spreadsheetId=PNL, fields="sheets.properties").execute()["sheets"]}
    gid = meta[TAB_MINE]
    C0 = 10   # column K
    s.values().clear(spreadsheetId=PNL, range="'%s'!K1:P80" % TAB_MINE).execute()
    # unmerge + wipe formats BEFORE writing (a value written into a merged cell from the last run gets dropped)
    s.batchUpdate(spreadsheetId=PNL, body={"requests": [
        {"unmergeCells": {"range": {"sheetId": gid, "startRowIndex": 0, "endRowIndex": 80, "startColumnIndex": C0, "endColumnIndex": C0 + 6}}},
        {"repeatCell": {"range": {"sheetId": gid, "startRowIndex": 0, "endRowIndex": 80, "startColumnIndex": C0, "endColumnIndex": C0 + 6},
                        "cell": {"userEnteredFormat": {}}, "fields": "userEnteredFormat"}}]}).execute()
    maud_ref = "'%s'" % TAB_MAUD.replace("'", "''")
    n_people = max(1, len([v for v in fixed_box(s).values() if v]))   # box size = people on Maud's-way box
    pay = [["Fixed weekly pay", "=%s!M4" % maud_ref, "", ""]] + \
          [["=IF(%s!L%d=\"\",\"\",%s!L%d)" % (maud_ref, r, maud_ref, r), "=IF(%s!M%d=\"\",\"\",%s!M%d)" % (maud_ref, r, maud_ref, r), "", ""] for r in range(5, 5 + n_people)] + \
          [["edit on the Maud's-way tab", "", "", ""]]
    f0 = 4 + len(pay) + 1          # food box starts after a blank row
    foodv = [["Food & team nights · " + label, ""], ["Where", "Amount"]] + food_rows + [["TOTAL", total]]
    s.values().update(spreadsheetId=PNL, range="'%s'!K4" % TAB_MINE, valueInputOption="USER_ENTERED", body={"values": pay}).execute()
    s.values().update(spreadsheetId=PNL, range="'%s'!K%d" % (TAB_MINE, f0 + 1), valueInputOption="RAW", body={"values": foodv}).execute()
    head = {"backgroundColor": rgb(COLORS["head"]), "textFormat": {"bold": True, "foregroundColor": rgb((1, 1, 1))}, "horizontalAlignment": "CENTER"}
    grid = {"style": "SOLID", "color": rgb((0.55, 0.55, 0.55))}
    outer = {"style": "SOLID_MEDIUM", "color": rgb((0.1, 0.1, 0.1))}

    def rng(r0, r1, c0, c1):
        return {"sheetId": gid, "startRowIndex": r0, "endRowIndex": r1, "startColumnIndex": c0, "endColumnIndex": c1}

    def cell(r0, r1, c0, c1, f, fields):
        return {"repeatCell": {"range": rng(r0, r1, c0, c1), "cell": {"userEnteredFormat": f}, "fields": "userEnteredFormat(%s)" % fields}}

    def box(r0, r1, c0, c1):
        return {"updateBorders": {"range": rng(r0, r1, c0, c1), "top": outer, "bottom": outer, "left": outer, "right": outer,
                                  "innerHorizontal": grid, "innerVertical": grid}}
    n_pay = 1 + n_people
    fr0, fr1 = f0, f0 + len(foodv)
    reqs = [
        cell(3, 4, C0, C0 + 2, head, "backgroundColor,textFormat,horizontalAlignment"),
        cell(4, 3 + n_pay, C0, C0 + 2, {"backgroundColor": rgb((1.0, 0.98, 0.85)), "horizontalAlignment": "CENTER"}, "backgroundColor,horizontalAlignment"),
        cell(4, 3 + n_pay, C0 + 1, C0 + 2, {"numberFormat": {"type": "CURRENCY", "pattern": "$#,##0"}}, "numberFormat"),
        cell(3 + n_pay, 4 + n_pay, C0, C0 + 2, {"textFormat": {"italic": True, "fontSize": 9, "foregroundColor": rgb((0.4, 0.4, 0.4))}}, "textFormat"),
        box(3, 3 + n_pay, C0, C0 + 2),
        {"mergeCells": {"range": rng(fr0, fr0 + 1, C0, C0 + 2), "mergeType": "MERGE_ALL"}},
        cell(fr0, fr0 + 2, C0, C0 + 2, head, "backgroundColor,textFormat,horizontalAlignment"),
        cell(fr0 + 2, fr1, C0, C0 + 2, {"backgroundColor": rgb(COLORS["out"]), "horizontalAlignment": "CENTER"}, "backgroundColor,horizontalAlignment"),
        cell(fr0 + 2, fr1, C0 + 1, C0 + 2, {"numberFormat": {"type": "CURRENCY", "pattern": "$#,##0.00;-$#,##0.00"}}, "numberFormat"),
        cell(fr1 - 1, fr1, C0, C0 + 2, {"textFormat": {"bold": True}}, "textFormat"),
        box(fr0, fr1, C0, C0 + 2),
        {"updateBorders": {"range": rng(fr1 - 1, fr1, C0, C0 + 2), "top": outer}},
        {"updateDimensionProperties": {"range": {"sheetId": gid, "dimension": "COLUMNS", "startIndex": C0 - 1, "endIndex": C0}, "properties": {"pixelSize": 30}, "fields": "pixelSize"}},
        {"updateDimensionProperties": {"range": {"sheetId": gid, "dimension": "COLUMNS", "startIndex": C0, "endIndex": C0 + 1}, "properties": {"pixelSize": 260}, "fields": "pixelSize"}},
        {"updateDimensionProperties": {"range": {"sheetId": gid, "dimension": "COLUMNS", "startIndex": C0 + 1, "endIndex": C0 + 2}, "properties": {"pixelSize": 150}, "fields": "pixelSize"}},
    ]
    s.batchUpdate(spreadsheetId=PNL, body={"requests": reqs}).execute()
    log("%s side boxes: fixed pay (mirrored) + food & team nights %s (%d charges, %.2f)" % (TAB_MINE, label, len(food), total))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="print both tables, write nothing")
    a = ap.parse_args(argv)
    s = _svc()
    d = Data(s)
    for build, tab in ((mine, TAB_MINE), (maud, TAB_MAUD)):
        write(s, tab, *build(d), dry=a.dry_run)
    mine_boxes(s, d, dry=a.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
