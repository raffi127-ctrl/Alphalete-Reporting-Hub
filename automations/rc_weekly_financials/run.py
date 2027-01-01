"""Friday R&C weekly financials — "Carlos' Finances" and "Hidalgo's finances" (Raf).

Mirrors the two Looms (2026-10-22):
  1. insert cells + shift right on the finance block only (Carlos rows 1..TOTAL $$$$$, Raf rows
     Fixed Expenses..Personal life style), copy last week into the new column, set the WE header
     (= the coming Sunday)
  2. fill every row we have a source for, by ROW LABEL (never by position)
  3. leave the rows only a person can fill blank and list them
  4. PNG of labels + the 4 newest weeks for Slack

  python -m automations.rc_weekly_financials.run pull  [--we 2026-10-25]          # all sources -> JSON
  python -m automations.rc_weekly_financials.run dup   --who raf [--we ...]        # test copy of the tab
  python -m automations.rc_weekly_financials.run fill  --who raf [--tab "..."] [--set "Indeed=-14471.90"]
                                                       [--prior "Indeed=-14454.06"] [--dry-run]
  python -m automations.rc_weekly_financials.run shot  --who raf [--tab "..."]
Bash must run `pull` outside the sandbox (Tableau browser). Outputs: output/rc_weekly_financials/ (git-ignored).
See RUNBOOK.md.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from automations.rc_bank_totals import run as bank  # noqa: E402  (sheets(), creds(), tiller(), Tiller row maps)

OUT = REPO / "output" / "rc_weekly_financials"   # git-ignored: money never goes in the repo
EPOCH = dt.date(1899, 12, 30)
BAS_ANCHOR = dt.date(2026, 8, 2)   # a week with a Bas override; they repeat every 28 days

VANTURA = "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"     # Vantura Master Sales Board, tab P&L 2026
AIO_RAF = "1Ez-mbROADd5aCWbLak6kQkNapb-BEk9W81n2ln6DVB4"     # All in One - local office Raf, tab RAF PNL (NEW)
ARS = "14yfjKXm00Lz_ewF0_hMFEo6ZVKgZOAizXl3GmwfTGHk"         # All in One - ARS, tab ARS PNL

PEOPLE = {
    "carlos": {"sheet": bank.PEOPLE["carlos"]["sheet"], "tab": "Carlos' Finances",
               "first": "Carlos' Monthly Expenses", "last": "TOTAL $$$$$",
               "slack": "Carlos + Raf"},
    "raf": {"sheet": bank.PEOPLE["raf"]["sheet"], "tab": "Hidalgo's finances",
            "first": "Fixed Expenses", "last": "Personal life style",
            "slack": "Maud first, then Raf + Megan"},
}

# Rows a person fills (no source this Mac can read). They're cleared in the new column and listed.
MANUAL = {
    "carlos": {},
    "raf": {
        "Support Staff Bonus (Maud, Twaddle)": "Slack DM Dylan ↔ Raf, 'captainship' bonus for the WE two weeks back",
        "Indeed": "every Indeed charge on Raf's cards except 1909, Mon-Sun week one back",
        "Recruiting Bonuses (Aisha)": "Apex — filled from the Raf Admin Pay workbook's Bonuses tab when it reaches the week",
    },
}
# Rows kept as copied from last week but worth a look.
CHECK = {
    "carlos": {
        "Indeed Charges … Investment into local office": "from his month tab one week back — see NOTES if it wasn't finished",
    },
    "raf": {
        "Office Space": "Loom says it changes — confirm",
        "Bas Overrides": "0, except every 4th week (8.2, 8.30, 9.27, 10.25, …) it's left blank for you",
    },
}


def _n(s) -> str:
    return " ".join(str(s or "").lower().split())


def _num(v) -> float | None:
    if isinstance(v, (int, float)):
        return float(v)
    t = str(v or "").replace("$", "").replace(",", "").strip()
    neg = t.startswith("-") or (t.startswith("(") and t.endswith(")"))
    t = t.strip("-()")
    try:
        return -float(t) if neg else float(t)
    except ValueError:
        return None


def coming_sunday(today: dt.date) -> dt.date:
    return today + dt.timedelta(days=(6 - today.weekday()) % 7)


def hdr(d: dt.date) -> str:
    return f"WE {d.month}.{d.day}"


def period_of(week: dt.date) -> int:
    """Tableau 4-week period for a processed-week Sunday (2026: P1 starts 1/4, P10 = 9/13–10/4)."""
    jan1 = dt.date(week.year, 1, 1)
    first_sun = jan1 + dt.timedelta(days=(6 - jan1.weekday()) % 7)
    return (week - first_sun).days // 28 + 1


# ---------------------------------------------------------------- sheet sources
def _serial_cols(row) -> dict:
    return {EPOCH + dt.timedelta(days=int(x)): j for j, x in enumerate(row) if isinstance(x, (int, float)) and x > 40000}


def vantura(week: dt.date) -> dict:
    """Carlos: Local Office Profits + Captainship for the week prior, from Vantura 'P&L 2026'."""
    v = bank.sheets().values().get(spreadsheetId=VANTURA, range="'P&L 2026'!A1:Z12").execute().get("values", [])
    want = f"WE {week.month}/{week.day}"
    j = next((i for i, h in enumerate(v[0]) if str(h).strip() == want), None)
    if j is None:
        print(f"  Vantura P&L 2026: no {want!r} column")
        return {}
    rows = {_n(r[0]): r for r in v if r}
    pick = lambda lbl: _num((rows.get(_n(lbl), []) + [""] * 30)[j])  # noqa: E731
    lo = next((pick(r[0]) for r in v if r and _n(r[0]).startswith("total gross profit (no captain")), None)
    cap = next((pick(r[0]) for r in v if r and _n(r[0]) == "captainship bonus"), None)
    print(f"  Vantura {want}: local office {lo}, captainship {cap}")
    return {"Local Office Profits (week prior)": lo, "Captainship (week prior)": cap}


LANDLORD = "ccinorthhwy360lp"   # Carlos's office rent payee (Online ACH Payment to CCINorthHwy360LP)
MAUD_PAYEE = "alphaletemarketinggroup"   # Online ACH Payment to Alphaletemarketinggroupinc = Maud's Bonus (Maud 2026-11-27)


def carlos_rent(lo: dt.date, hi: dt.date, payee: str = LANDLORD) -> list | None:
    """Payments [(date, amount)] to the landlord between lo..hi in Carlos's Tiller; None if Tiller can't be read.
    CCINorthHwy360LP is ALWAYS rent (Maud 2026-11-20), whatever the month tab labels it."""
    try:
        tx = bank.sheets().values().get(spreadsheetId=bank.PEOPLE["carlos"]["tiller"], range="Transactions!A1:T40000",
                                        valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
        h = tx[0]
        d_, de, am = h.index("Date"), h.index("Description"), h.index("Amount")
    except Exception as e:  # noqa: BLE001
        print(f"  Carlos rent: Tiller not readable ({str(e)[:80]}) — using the month tab")
        return None
    out = []
    for r in tx[1:]:
        r = r + [""] * len(h)
        if isinstance(r[d_], (int, float)) and payee in str(r[de]).lower().replace(" ", "") \
                and isinstance(r[am], (int, float)) and r[am] < 0 and lo <= EPOCH + dt.timedelta(days=int(r[d_])) <= hi:
            out.append((EPOCH + dt.timedelta(days=int(r[d_])), round(-r[am], 2)))
    return out


NICO_FEE = 7000   # Nico's weekly management fee, from the 12/23/2026 payment on (Maud 2027-01-01; was 6,000 from 12/4, 5,000 before)
NICO_LEDGER_FROM = dt.date(2026, 11, 23)   # Nico security transfers from this date on = his fee, not an outside deal


def carlos_red_rows(week: dt.date) -> tuple[dict, list]:
    """Carlos rows 30-36 for the column AFTER `week`, from that week in his month tab ('September 2026', …).
    Same math as output/carlos_pnl/finances.py: Investment = -(Carlos-only weekly - travel - indeed - ARS - rent).
    Rent = a Carlos-only 'Online ACH Payment' >= $5,000 dated in the week (flagged for Maud to confirm)."""
    s, sid = bank.sheets(), PEOPLE["carlos"]["sheet"]
    want, notes = hdr(week), []
    titles = [sh["properties"]["title"] for sh in s.get(spreadsheetId=sid, fields="sheets.properties.title").execute()["sheets"]]
    for tab in [t for t in titles if re.match(r"^[A-Z][a-z]+ \d{4}$", t)][:3]:   # newest month tabs first
        v = s.values().get(spreadsheetId=sid, range=f"'{tab}'!A1:L2500", valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
        v = [r + [""] * 12 for r in v]
        top = next((i for i, r in enumerate(v) if str(r[7]).startswith("WE ") and r[4] == "Profits"), None)
        if top is None or want not in [str(x).strip() for x in v[top][7:12]]:
            continue
        j = 7 + [str(x).strip() for x in v[top][7:12]].index(want)
        lab = {_n(r[2]): i for i, r in enumerate(v) if i > top and str(r[2]).strip()}
        get = lambda name, c: v[lab[_n(name)]][c] if _n(name) in lab else ""  # noqa: E731
        indeed, food, travel = get("Indeed Charges", j), get("Food/Team Nights", j), get("Travel/Entertainment", j)
        bot = next(i for i, r in enumerate(v) if i > top and str(r[5]).strip().startswith("WE ") and not str(r[4]).strip())
        bj = 5 + [str(x).strip() for x in v[bot][5:10]].index(want)
        outside, co = get("Outside Deal - Weekly", bj), get("CARLOS ONLY Total Weekly", bj)
        if not all(isinstance(x, (int, float)) for x in (indeed, food, travel, outside, co)):
            notes.append(f"Carlos red rows: {tab} {want} isn't finished yet — kept last week's placeholders")
            return {}, notes
        lo, in_tab = week - dt.timedelta(days=6), 0.0
        # the Rent row itself = every payment to the landlord in the week, straight from his Tiller
        # (Nov 2026 rent came as split $2,161.25 payments, one labelled "Maudy's Bonus" in the month tab)
        pays = carlos_rent(lo, week)
        # rent that's in his Carlos-only total (marked x) comes back out of Investment — matched by the
        # landlord's name OR by a Tiller landlord payment's date + amount (the month-tab label can be wrong)
        left = list(pays or [])
        # Maud's Bonus = payments to Alphalete Marketing Group (the month tab calls them "Maudy's Bonus" — but so
        # are the rent payments, so match the Tiller payee, not the label); also backed out of Investment
        maud = carlos_rent(lo, week, MAUD_PAYEE) or []
        mleft, in_maud = list(maud), 0.0
        sec_in = 0.0   # x-marked security transfers IN from someone other than Nico
        raf_loan = 0.0   # money IN from Raf's company ("ALPHALETE MARKET - Raf", credit) = not an expense; kept out of Investment, NOT put on Total Debt to Raf (Maud 2026-12-04)
        for r in v:
            if isinstance(r[2], (int, float)) and r[2] > 40000 and str(r[4]).strip().lower() == "x" \
                    and isinstance(r[3], (int, float)) and lo <= EPOCH + dt.timedelta(days=int(r[2])) <= week:
                d, amt = EPOCH + dt.timedelta(days=int(r[2])), round(r[3], 2)
                if r[3] < 0 and "alphalete market" in _n(r[1]) and "raf" in _n(r[1]):
                    raf_loan += r[3]
                    continue
                # money IN by security transfer from someone other than Nico:
                # not an outside deal and not counted in Investment either (Maud 2026-12-11)
                if r[3] < 0 and "security transfer from" in _n(r[1]) and not re.search(r"nicolas|murrugarra", _n(r[1])):
                    sec_in += r[3]
                    notes.append(f"Carlos: {-r[3]:,.2f} '{str(r[1]).strip()}' on {d:%m/%d} came in — kept OUT of Investment (not an outside deal)")
                    continue
                mh = next((p for p in mleft if p == (d, amt)), None)
                if mh:
                    in_maud += r[3]
                    mleft.remove(mh)
                    continue
                hit = next((p for p in left if p == (d, amt)), None)
                if hit or LANDLORD in _n(r[1]).replace(" ", ""):
                    in_tab += r[3]
                    if hit:
                        left.remove(hit)
        rent = round(sum(a for _, a in pays), 2) if pays is not None else in_tab
        # Nico's weekly management fee — High Value Acquisitions pays Carlos (started 11/3/2026). It's marked
        # Carlos-only in the month tab as a credit (negative), so it moves OUT of Investment onto its own row.
        fee = sum(r[3] for r in v if isinstance(r[2], (int, float)) and r[2] > 40000 and str(r[4]).strip().lower() == "x"
                  and isinstance(r[3], (int, float))
                  and (("high value acq" in _n(r[1]) and re.search(r"manag|mngmt", _n(r[1])))
                       # Maud 2026-12-03: Nico's ledger transfers marked x are his fee too (incl. the 11/18 one — not an outside deal)
                       or (r[3] < 0 and "security transfer" in _n(r[1]) and re.search(r"nicolas|murrugarra", _n(r[1]))))
                  and lo <= EPOCH + dt.timedelta(days=int(r[2])) <= week)
        if rent:
            notes.append(f"Carlos Rent/Utilities: {rent:,.2f} paid to the landlord in {want}")
        # Nico's fee also comes as a 'Security Transfer FROM Nicolas Murrugarra' (ledger) from the week of 11/23 on —
        # that's his management fee, not an outside deal (Maud 2026-11-27; 2026-12-03: the 11/18 $5,000 one is his fee too, marked x).
        # Credit rows only: the expense list shows it negative; the income list higher up has it positive.
        sec = [(EPOCH + dt.timedelta(days=int(r[2])), r[3]) for r in v if isinstance(r[2], (int, float)) and r[2] > 40000
               and not str(r[4]).strip() and isinstance(r[3], (int, float)) and r[3] < 0 and "security transfer" in _n(r[1])
               and re.search(r"nicolas|murrugarra", _n(r[1])) and max(lo, NICO_LEDGER_FROM) <= EPOCH + dt.timedelta(days=int(r[2])) <= week]
        for d, a in sec:
            outside -= a
            fee += a
            notes.append(f"Carlos: Nico ledger transfer {-a:,.2f} on {d:%m/%d} -> Nico's Management Fee (out of Outside Deals)"
                         f" — also fix the month tab's typed Outside Deal - Weekly for {want}")
        if week >= NICO_LEDGER_FROM + dt.timedelta(days=6) and round(-fee, 2) != NICO_FEE:
            notes.append(f"Carlos Nico's Management Fee {hdr(week + dt.timedelta(days=7))}: {-fee:,.2f}, expected {NICO_FEE:,}"
                         f" — the regular transfer may be labelled differently; check the month tab for {want}")
        # ARS - interviewers = what he really paid ARS that week ("Online ACH Payment To ARS", x-marked), 0 if nothing
        # (Maud 2027-01-01; was a fixed 850, but his last payment was 11/25/2026)
        ars_paid = sum(r[3] for r in v if isinstance(r[2], (int, float)) and r[2] > 40000 and str(r[4]).strip().lower() == "x"
                       and isinstance(r[3], (int, float)) and re.search(r"payment.* to ars\b", _n(r[1]))
                       and lo <= EPOCH + dt.timedelta(days=int(r[2])) <= week)
        out = {"Indeed Charges": round(indeed, 2), "Outside Deals": -round(outside, 2), "ARS - interviewers": -round(ars_paid, 2) if ars_paid else 0,
               "Rent/Utilities": -round(rent, 2) if rent else 0, "Food/Team Nights": round(food, 2), "Travel/Entertainment": round(travel, 2),
               "Nico's Management Fee": round(-fee, 2), "Maud's Bonus": -round(sum(a for _, a in maud), 2),
               "Investment into local office": round(-(co - fee + travel + indeed - ars_paid - in_tab - in_maud - raf_loan - sec_in), 2)}
        if raf_loan:
            notes.append(f"Carlos: {-raf_loan:,.2f} came in from Raf's company in {want} — kept OUT of Investment; "
                         f"not shown as debt (Maud 2026-12-04)")
        print(f"  {tab} {want} -> red rows {out}")
        return out, notes
    notes.append(f"Carlos red rows: no month tab has {want} yet — kept last week's placeholders")
    return {}, notes


ADMIN_ROWS = ["Taylor (Compliance)", "Val (Admin / Recruiter)", "Erika (Admin)", "Sandy's (Admin)",
              "Elena (Admin)", "Andrea (Admin)", "Maria"]   # Carlos' Finances admin rows (first word = Apex first name)
CARLOS_PNL = "1ngQtKRNeuGV_FDBp-d9boZmxp6cO3T4IKa7k2NdiLq0"   # Carlos Business & Personal P&L (carlos_payroll_pull writes Apex here Thursdays)
APEX_BONUS = {"Nico's Bonus": "nicolas murrugarra", "Sebastian's Bonus": "sebastian avellaneda", "Cinthya's Bonus": "cinthya reyes"}


def carlos_apex(we: dt.date) -> tuple[dict, list]:
    """Carlos's Apex rows from the Thursday payroll pull: the pay period ending one week before the WE.
    Personal Pay = -(owner gross x 1.12); NPA = -(owner net-pay additions); bonuses = -(that rep's net-pay addition)."""
    end = we - dt.timedelta(days=7)
    s = bank.sheets()
    v = s.values().get(spreadsheetId=CARLOS_PNL, range="'Apex Net Pay Detail'!A1:J400",
                       valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
    hdr_ = [_n(h) for h in v[0]]
    ie, isec, iname, igross, iadd = (hdr_.index(k) for k in ("period end (sun)", "section", "name", "gross pay", "net pay addition"))
    as_date = lambda x: EPOCH + dt.timedelta(days=int(x)) if isinstance(x, (int, float)) else dt.datetime.strptime(str(x).strip(), "%b %d, %Y").date()  # noqa: E731
    rows = [r for r in v[1:] if len(r) > iadd and str(r[ie]).strip() and as_date(r[ie]) == end]
    if not rows:
        summ = s.values().get(spreadsheetId=CARLOS_PNL, range="'Payroll (Apex)'!B2:B3").execute().get("values", [])
        return {}, [f"carlos Apex: no period ending {end} in 'Apex Net Pay Detail' yet (newest: {summ[0][0] if summ else '?'}) — Apex rows kept from last week"]
    out = {label: 0 for label in APEX_BONUS}
    owner = [r for r in rows if _n(r[isec]) == "owner"]
    if owner:
        out["Personal Pay"] = -round((_num(owner[0][igross]) or 0) * 1.12, 2)
        out["NPA - Owner's Draw"] = -round(sum(_num(r[iadd]) or 0 for r in owner), 2)
    for label, name in APEX_BONUS.items():
        out[label] = -round(sum(_num(r[iadd]) or 0 for r in rows if _n(r[iname]) == name), 2)
    # Office admins = -(gross x 1.12 + net pay additions) (pay + 12% for taxes; the extras count as their pay too —
    # Maud 2026-12-05); an admin row nobody was paid on = 0.
    # The detail tab only lists people who had an extra, so the period's admin gross total ('Payroll (Apex)') is the
    # check: whatever it holds beyond the people found here gets flagged instead of guessed.
    notes = []
    admins, extra = {}, {}
    for r in rows:
        if _n(r[isec]) == "office admins":
            k = _n(r[iname]).split(" ")[0]
            admins[k] = admins.get(k, 0) + (_num(r[igross]) or 0)
            extra[k] = extra.get(k, 0) + (_num(r[iadd]) or 0)
    summ = s.values().get(spreadsheetId=CARLOS_PNL, range="'Payroll (Apex)'!A1:G80", valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
    hs = [_n(h) for h in summ[0]] if summ else []
    tot = next((_num(r[hs.index("office admins gross")]) for r in summ[1:]
                if len(r) > hs.index("office admins gross") and str(r[hs.index("period end (sun)")]).strip()
                and as_date(r[hs.index("period end (sun)")]) == end), None) if "office admins gross" in hs else None
    found = 0.0
    for label in ADMIN_ROWS:
        first = _n(label).split(" ")[0].rstrip("'s")
        hit = next((k for k in admins if k.startswith(first) or first.startswith(k)), None)
        if hit:
            out[label] = -round(admins[hit] * 1.12 + extra[hit], 2)
            found += admins[hit]
    if tot is not None and round(tot - found, 2):
        notes.append(f"carlos Apex admins: period ending {end:%m/%d} admin pay totals {tot:,.0f}, but only {found:,.0f} is named "
                     f"in 'Apex Net Pay Detail' ({', '.join(admins) or 'nobody'}) — set the other admin rows by hand "
                     f"(-(pay x 1.12 + extras); 0 for anyone not paid)")
    print(f"  Apex period ending {end}: {out}")
    return out, notes


def raf_indeed(we: dt.date, back: int = 5) -> tuple[dict, dict, list]:
    """Raf Indeed = every Indeed charge on his cards (bank + Amex) EXCEPT 1909, whose Indeed is for other owners
    (Maud 2026-12-18; was Double Entry, which leaves out the Amex). Same reader as RAF PNL (NEW) and NEW Focus Report
    (raf_daily_expenses.weekly), so all three tabs match: column WE S = the Mon-Sun week ending S-7.
    Returns (new column's value, {WE date: {"Indeed": x}} for the `back` weeks before it, notes)."""
    import gspread
    from automations.raf_daily_expenses import weekly
    week = dt.timedelta(days=7)
    try:
        ind = weekly.indeed(weekly.lines(gspread.authorize(bank.creds()), we - week * (back + 1) - dt.timedelta(days=6)))
    except Exception as e:  # noqa: BLE001
        return {}, {}, [f"raf Indeed: couldn't read Daily Expenses ({str(e)[:110]}) — fill it by hand"]
    prev = {we - week * n: {"Indeed": -ind[we - week * (n + 1)]} for n in range(1, back + 1) if ind.get(we - week * (n + 1))}
    if not ind.get(we - week):
        return {}, prev, [f"raf Indeed: no Indeed charges found for the week ending {we - week:%m/%d} — fill it by hand"]
    print(f"  Indeed (all cards but 1909) WE {we - week:%m/%d}: {ind[we - week]:,.2f}")
    return {"Indeed": -ind[we - week]}, prev, []


PROFIT_SHARE = "ATT - NDS 2% Profit Share"   # Raf row (renamed from "Profit Share" by Maud 2026-11-20)


def raf_profit_share(we: dt.date) -> tuple[dict, list]:
    """Raf Profit Share: 'Running TOTALS <year>' → '<year> PERIODS' table → 'Profit Sharing' (filled once per 4-week period).
    It goes in the WE column of the week it was paid — the 'Profit Sharing Override <year>-N' row in Raf's month tab
    gives the date (P10 = 24,246 paid Mon 11/9 → WE 11.15). Returns {WE date: amount} for the 4 newest weeks.
    Reads every year the 4-week window touches (each year has its own Running TOTALS tab; a missing one is skipped)."""
    s, sid = bank.sheets(), PEOPLE["raf"]["sheet"]
    titles = [sh["properties"]["title"] for sh in s.get(spreadsheetId=sid, fields="sheets.properties.title").execute()["sheets"]]
    filled, notes = {}, []   # (year, period) -> amount
    for year in sorted({(we - dt.timedelta(days=27)).year, we.year}):
        tab = f"Running TOTALS {year}"
        if tab not in titles:
            continue
        v = s.values().get(spreadsheetId=sid, range=f"'{tab}'!A1:H60",
                           valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
        top = next((i for i, r in enumerate(v) if r and _n(r[0]) == f"{year} periods"), None)
        if top is None:
            notes.append(f"raf Profit Share: no '{year} PERIODS' table on {tab}")
            continue
        pc = [_n(x) for x in v[top]].index("profit sharing")
        filled.update({(year, int(r[0])): r[pc] for r in v[top + 1:] if r and isinstance(r[0], (int, float))
                       and len(r) > pc and isinstance(r[pc], (int, float)) and r[pc]})
    if not filled:
        return {}, notes
    paid = {}   # (year, period) -> date paid
    for tab in [t for t in titles if re.match(r"^[A-Z][a-z]+ \d{4}$", t)][:3]:
        for r in s.values().get(spreadsheetId=sid, range=f"'{tab}'!A1:L400",
                                valueRenderOption="UNFORMATTED_VALUE").execute().get("values", []):
            r = r + [""] * 4
            m = re.match(r"profit shar\w* override (\d{4})-(\d+)", _n(r[1]))
            if m and isinstance(r[2], (int, float)):
                paid.setdefault((int(m.group(1)), int(m.group(2))), EPOCH + dt.timedelta(days=int(r[2])))
    out = {}
    for (year, n), amt in filled.items():
        d = paid.get((year, n))
        if d is None:
            if (year, n) == max(filled):   # newest period's profit share is in, but the payment isn't in the month tab yet
                notes.append(f"raf Profit Share P{n} {amt:,.2f} is on Running TOTALS {year} but no 'Profit Sharing Override {year}-{n}' "
                             f"row in the month tab yet — ask Maud which week it goes in (Maud 2026-12-11)")
            continue   # older periods (already off the 4-week window) or not in the month tab yet
        wk = d + dt.timedelta(days=(6 - d.weekday()) % 7)   # the Sunday that ends the week it was paid
        if we - dt.timedelta(days=21) <= wk <= we:
            out[wk] = round(out.get(wk, 0) + amt, 2)
            print(f"  Profit Share P{n}: {amt:,.2f} paid {d} -> {hdr(wk)}")
    return out, notes


def raf_personal_pay(apex_we: dt.date) -> tuple[float | None, str]:
    """Raf's Personal Pay = −(Apex Owner salary × 1.12 + the owner's draw part of his net pay addition).
    The draw comes from the Apex note on his Owner line ('Apex Notes' column of the Raf Admin Pay workbook,
    rebuilt Thursdays); the rest of the net pay addition doesn't count (Maud 2026-12-11).
    Returns (value or None, how it was worked out / why not)."""
    import io
    import openpyxl
    from automations.raf_admin_pay import run as AP
    from automations.raf_admin_pay.build import owner_draw
    wb = openpyxl.load_workbook(io.BytesIO(AP._download(AP._drive(), AP.XLSX_ID)), data_only=True, read_only=True)
    rows = list(wb["Admin Pay by Week"].iter_rows(values_only=True))
    h = [_n(x) for x in rows[0]]
    if "apex notes" not in h:
        return None, "the Raf Admin Pay workbook has no 'Apex Notes' column yet (Thursday's run adds it)"
    iw, ia, isal, iadd, inote = (h.index(k) for k in ("week ending", "admin", "salary", "net pay addition", "apex notes"))
    hit = [r for r in rows[1:] if r[ia] == "Rafael Hidalgo (Owner)" and r[iw] and r[iw].date() == apex_we]
    if not hit:
        return None, f"no 'Rafael Hidalgo (Owner)' line for Apex WE {apex_we:%m/%d} in the Raf Admin Pay workbook yet"
    sal = sum(_num(r[isal]) or 0 for r in hit)
    add = sum(_num(r[iadd]) or 0 for r in hit)
    note = " ".join(str(r[inote] or "") for r in hit).strip()
    # same reader as the workbook (amount comes BEFORE the words: "$4,000 Owner's Draw, $1,740 Road Trip").
    # The workbook's Net Pay Addition on his line is already just the draw (Maud 2026-12-11).
    draw = owner_draw(note, add)
    if not draw:
        return None, (f"Apex WE {apex_we:%m/%d}: salary {sal:,.2f}, net pay addition {add:,.2f}, but the note doesn't say "
                      f"the owner's draw ({note or 'no note'!r}) — set Personal Pay by hand")
    val = -round(sal * 1.12 + draw, 2)
    return val, (f"Apex WE {apex_we:%m/%d}: salary {sal:,.2f} × 1.12 + owner's draw {draw:,.2f} = {-val:,.2f} "
                 f"(note: {note!r})")


def raf_local_office(week: dt.date) -> dict:
    """Raf: 'Raf's Gross Profit from Local Office' (was '… Net Profit …', renamed 12/2026) for the week prior, RAF PNL (NEW)."""
    v = bank.sheets().values().get(spreadsheetId=AIO_RAF, range="'RAF PNL (NEW)'!A1:FZ60",
                                   valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
    j = _serial_cols(v[0]).get(week)
    r = next((r for r in v if r and re.match(r"raf's (net|gross) profit from local office", _n(r[0]))), None)
    if j is None or r is None or j >= len(r) or not isinstance(r[j], (int, float)):
        print(f"  RAF PNL (NEW): nothing for {week}")
        return {}
    print(f"  RAF PNL WE {week:%m/%d}: local office {r[j]:,.2f}")
    return {"Local Office Gross Profits": round(r[j], 2)}


def ars(week: dt.date) -> dict:
    """Raf: ARS PNL Gross Profit + 'Raf covers' for the SAME week."""
    v = bank.sheets().values().get(spreadsheetId=ARS, range="'ARS PNL'!A1:ZZ340",
                                   valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
    j = _serial_cols(v[0]).get(week)
    if j is None:
        print(f"  ARS PNL: no WE {week} block")
        return {}
    got = {}
    for r in v[290:]:
        lbl = _n(r[j + 1]) if len(r) > j + 1 else ""
        val = r[j + 2] if len(r) > j + 2 else ""
        if lbl == "gross profit" and isinstance(val, (int, float)):
            got["ARS (PNL Shows)"] = round(val, 2)
        elif lbl == "raf covers" and isinstance(val, (int, float)):
            got["Money Given for Interviewers"] = -round(abs(val), 2)
    print(f"  ARS PNL WE {week:%m/%d}: {got}")
    return got


LOAN_BANKS = {"Kia": "kia", "Lambo": "mobility"}   # Tiller institution name contains … (Raf's Tiller, linked 2026-12-02)


def loans() -> tuple[dict, list]:
    """Raf: Kia + Lambo = the lender's balance in Raf's Tiller (Balance History, latest row per loan account).
    Same number as the lender sites (Kia principal balance / Mobility CU current balance incl. fees) — Maud's Loom
    2026-12-02. NOT the Running TOTALS loan tables, which leave out interest + fees."""
    v = bank.sheets().values().get(spreadsheetId=bank.PEOPLE["raf"]["tiller"], range="Balance History!A1:P40000",
                                   valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
    h = v[0]
    d_, ac, inst, bal = h.index("Date"), h.index("Account"), h.index("Institution"), h.index("Balance")
    cl = h.index("Class")   # loans only: Mobility CU also has a $5 'Main Savings' share account (Asset)
    latest = {}
    for r in v[1:]:
        r = r + [""] * len(h)
        for label, key in LOAN_BANKS.items():
            if key in str(r[inst]).lower() and str(r[cl]).strip().lower() == "liability" and isinstance(r[bal], (int, float)) and isinstance(r[d_], (int, float)):
                if label not in latest or r[d_] >= latest[label][0]:
                    latest[label] = (r[d_], r[bal], r[ac])
    out, notes = {}, []
    for label in LOAN_BANKS:
        if label in latest:
            d, b, name = latest[label]
            out[label] = -round(abs(b), 2)
            age = (dt.date.today() - (EPOCH + dt.timedelta(days=int(d)))).days
            if age > 7:
                notes.append(f"raf {label}: Tiller balance for '{name}' is {age} days old — check the lender site")
        else:
            notes.append(f"raf {label}: not in Raf's Tiller yet — kept last week's; read it off the lender site")
    print(f"  loans (Tiller): {out}")
    return out, notes


def carlos_capital(b: dict) -> dict:
    """Carlos's Capital card isn't updating in Tiller. While Tiller's balance is more than 2 days old, use the number Maud
    types on Mondays in 'Weekly Totals 24-27' (newest column, row 'Capital') instead (Maud 2026-12-11)."""
    p = bank.PEOPLE["carlos"]
    s = bank.sheets()
    acc = s.values().get(spreadsheetId=p["tiller"], range="Accounts!A1:R100", valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
    h = acc[0]
    ia, iu = h.index("Account #"), (h.index("Last Update") if "Last Update" in h else None)
    row = next((r for r in acc[1:] if len(r) > ia and str(r[ia]).strip().split(".")[0].zfill(4) == "2242"), None)
    upd = row[iu] if row and iu is not None and iu < len(row) else None
    if isinstance(upd, (int, float)) and EPOCH + dt.timedelta(days=int(upd)) >= dt.date.today() - dt.timedelta(days=2):
        return b   # Tiller is current again
    wt = s.values().get(spreadsheetId=p["sheet"], range=f"'{bank.TAB}'!A1:B{p['last_row']}", valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
    cap = next((r[1] for r in wt if r and str(r[0]).strip() == "Capital" and len(r) > 1), None)
    if isinstance(cap, (int, float)):
        print(f"  carlos Capital: Tiller is stale — using {wt[0][1]} on {bank.TAB}: {abs(cap):,.2f} (Tiller had {b.get('Capital', 0):,.2f})")
        b = dict(b, Capital=round(abs(cap), 2))
    else:
        print("  carlos Capital: Tiller is stale and no Capital number on Weekly Totals — kept Tiller's")
    return b


def banks(who: str) -> dict:
    """Tiller balances (via rc_bank_totals) -> Total CC Debt (negative) + Money in the Bank."""
    path = bank.tiller(who)
    b = json.loads(path.read_text())
    accts = bank.PEOPLE[who]["tiller_rows"]
    labels = list(accts.values())
    cards = [l for l in labels if "CC" in l or l.startswith(("Amex", "AMEX", "BOFA", "Capital"))]
    cash = [l for l in labels if l not in cards and l != "ARS"]   # Raf: Chase total minus ARS
    miss = [l for l in labels if l not in b and l != "ARS"]
    if miss:
        print(f"  {who}: MISSING balances {miss} — totals left blank")
        return {}
    if who == "carlos":
        b = carlos_capital(b)
    print(f"  {who}: cards {cards}\n  {who}: cash  {cash}")
    return {"Total CC Debt": -round(sum(b[l] for l in cards), 2),
            "Money in the Bank": round(sum(b[l] for l in cash), 2)}


# ---------------------------------------------------------------- Tableau
def tableau(weeks: list[dt.date]) -> dict:
    """One Tableau session: SFDC security (both), ORG override summary (both), Raf ATT override, Raf captain."""
    os.environ["ALPHALETE_SKIP_FRESHNESS"] = "1"
    from automations.shared.tableau_patchright import tableau_session, download_crosstab_patchright
    from automations.override_bulletin import pulls as P
    OUT.mkdir(parents=True, exist_ok=True)
    res = {"security": {}, "org": {"carlos": {}, "raf": {}}, "att": {}, "captain": {}}
    # late adjustments for a week can land in the NEIGHBOURING period too, so pull one period either side
    periods = sorted({period_of(w) + d for w in weeks for d in (-1, 0, 1)} - {0})
    with tableau_session(headless=True, verbose=False) as page:
        f = OUT / "_sfdc_balance.csv"
        try:
            download_crosstab_patchright(bank.LEDGER_VIEW, "SFDC Total Balance", f, page=page, verbose=False)
            for who, owner in bank.OWNERS.items():
                amt = next((_num(r[2]) for r in P.read_crosstab(f)[1:] if len(r) > 2 and owner in _n(r[1])), None)
                if amt is not None:
                    res["security"][who] = amt
        except Exception as e:  # noqa: BLE001
            print(f"  SFDC balance: {str(e)[:120]}")
        for n in periods:
            lab = f"Period {weeks[0].year}-{n}"
            f = OUT / f"_org_P{n}.csv"
            try:
                download_crosstab_patchright(P._with_filter(P.ORG_SUMMARY_VIEW, "Period", lab), P.ORG_SUMMARY_SHEET,
                                             f, page=page, verbose=False)
                rows = P.read_crosstab(f)
                for w in P.summary_weeks(rows):
                    m, d, y = w.split(".")
                    wk = dt.date(2000 + int(y), int(m), int(d))
                    o = P.parse_override_summary(rows, f"{m}/{d}/20{y}")
                    for who, owner in bank.OWNERS.items():
                        if owner in o:   # a week on a period edge shows in BOTH periods — the real number is the sum
                            k = wk.isoformat()
                            res["org"][who][k] = round(res["org"][who].get(k, 0) + o[owner], 2)
            except Exception as e:  # noqa: BLE001
                print(f"  ORG override summary {lab}: {str(e)[:120]}")
            f = OUT / f"_raf_bonus_P{n}.csv"
            for cand in P.period_candidates(lab):
                try:
                    download_crosstab_patchright(P._with_filter(P.RAF_BONUS_VIEW, "Period", cand), P.RAF_BONUS_SHEET,
                                                 f, page=page, verbose=False)
                except Exception as e:  # noqa: BLE001
                    print(f"  Raf override bonus {cand}: {str(e)[:100]}")
                    continue
                res["att"].update(raf_bonus_weeks(P.read_crosstab(f)))
                break
        try:
            cap = P.dd_captain_overrides(["rafael hidalgo"], OUT / "_dd_org.csv", page=page, verbose=False)
            for k, amt in cap.get("rafael hidalgo", {}).items():
                m, d, y = k.split(".")
                res["captain"][dt.date(2000 + int(y), int(m), int(d)).isoformat()] = amt
        except Exception as e:  # noqa: BLE001
            print(f"  DD captain: {str(e)[:120]}")
    print(f"  tableau: {json.dumps(res, indent=1)}")
    return res


def raf_bonus_weeks(rows) -> dict:
    """{week iso: Raf Payout Total} from the 'Payout- Raf wow' crosstab (week columns are dates)."""
    from automations.override_bulletin.pulls import _WK_HDR
    cols = {}
    for r in rows[:8]:
        for i, c in enumerate(r):
            m = _WK_HDR.match(str(c).strip())
            if m:
                y = int(m.group(3)); y += 2000 if y < 100 else 0
                cols[i] = dt.date(y, int(m.group(1)), int(m.group(2))).isoformat()
        if cols:
            break
    tot = next((r for r in rows if any("raf payout total" in _n(c) for c in r[:3])), None)
    if not tot:
        return {}
    return {wk: _num(tot[i]) for i, wk in cols.items() if i < len(tot) and _num(tot[i]) is not None}


# ---------------------------------------------------------------- pull
def pull(we: dt.date) -> Path:
    prior, before = we - dt.timedelta(days=7), we - dt.timedelta(days=14)
    print(f"WE {we} (week prior {prior}, update {before})")
    nc_weeks = [we - dt.timedelta(days=7 * k) for k in range(1, 5)]   # NC overrides: re-check the 4 prior weeks
    tab = tableau(nc_weeks)
    data = {"we": we.isoformat(), "carlos": {}, "raf": {}, "prior": {"carlos": {}, "raf": {}}}
    c, r = data["carlos"], data["raf"]
    c["Maud"] = 0
    c.update(vantura(prior))
    c["Overrides"] = 0
    c.update(banks("carlos"))
    red, notes = carlos_red_rows(prior)
    c.update(red)
    apex, n1 = carlos_apex(we)
    c.update(apex)
    notes += n1
    r.update(ars(we))
    r.update(raf_local_office(prior))
    try:   # Personal Pay = Apex Owner salary × 1.12 + owner's draw from the Apex note, last week's payroll
        pp, why = raf_personal_pay(prior)
        if pp is not None:
            r["Personal Pay"] = pp
            print(f"  raf Personal Pay: {why}")
        else:
            notes.append(f"raf Personal Pay: {why} — kept last week's")
    except Exception as e:  # noqa: BLE001
        notes.append(f"raf Personal Pay: couldn't read the Raf Admin Pay workbook ({str(e)[:80]}) — kept last week's")
    try:   # Kia / Lambo from Raf's Tiller (not the Running TOTALS loan tables — no interest/fees there)
        ln, n3 = loans()
        r.update(ln)
        notes += n3
    except Exception as e:  # noqa: BLE001
        notes.append(f"raf Kia/Lambo: couldn't read Tiller ({str(e)[:80]}) — kept last week's")
    r.update(banks("raf"))
    ind_new, ind_prev, n2 = raf_indeed(we)
    r.update(ind_new)
    notes += n2
    for wk, got in ind_prev.items():
        data["prior"]["raf"].setdefault(hdr(wk), {}).update(got)
    ps, n3 = raf_profit_share(we)
    notes += n3
    # row 'ATT - NDS 2% Profit Share': 0 every week except the week a period's profit share is paid (~every 4 weeks)
    r[PROFIT_SHARE] = ps.get(we, 0)
    for wk, amt in ps.items():
        if wk != we:
            data["prior"]["raf"].setdefault(hdr(wk), {})[PROFIT_SHARE] = amt
    try:   # Aptel - Call Center = what was actually paid to Aptel the week prior (Maud 2026-11-27), not a flat 1,800
        r["Aptel - Call Center"] = raf_aptel_paid(we)[0]
    except Exception as e:  # noqa: BLE001
        notes.append(f"raf Aptel: couldn't read Tiller ({str(e)[:80]}) — kept last week's")
    try:   # Aisha's Apex bonus for the week prior (Maud's Loom 2026-12-07), via Thursday's Raf Admin Pay workbook
        from automations.raf_admin_pay import bonus_push
        got = bonus_push.from_workbook(prior)
        if got and got[1] is not None:
            r[got[0]] = got[1]
        elif got:
            notes.append(f"raf {got[0]}: Raf Admin Pay workbook doesn't reach Apex WE {prior} yet — "
                         "left for you (Thursday's run fills it next week)")
    except Exception as e:  # noqa: BLE001
        notes.append(f"raf Aisha bonus: couldn't read the Raf Admin Pay workbook ({str(e)[:80]})")
    r["NC over rides"] = 0
    r["ATT Program over ride"] = 0
    # a Bas override lands every 4 weeks (8.2, 8.30, 9.27, 10.25 …): leave that week blank for Maud, else 0
    r["Bas Overrides"] = "" if (we - BAS_ANCHOR).days % 28 == 0 else 0
    # Captainship = DD Detail Captain Bonus for the DD week ending the Saturday 8 days before the WE
    # (Maud 2026-10-23: WE 10.25 = DD week 10/17 = 18,806.50)
    dd_week = (we - dt.timedelta(days=8)).isoformat()
    if dd_week in tab["captain"]:
        r["Captainship"] = tab["captain"][dd_week]
    else:
        r["Captainship"] = ""
        notes.append(f"raf Captainship: DD Detail has no DD week {dd_week} (has {sorted(tab['captain'])}) — left blank")
    if tab["security"].get("carlos") is not None:
        c["Money in Security"] = tab["security"]["carlos"]
    if tab["security"].get("raf") is not None:
        r["Money in Security"] = tab["security"]["raf"]
    for back in range(1, 6):   # ARS PNL gets corrected after the fact — refresh the 5 prior weeks too
        wk = we - dt.timedelta(days=7 * back)
        got = ars(wk)
        if got:
            data["prior"]["raf"].setdefault(hdr(wk), {}).update(got)
    for back in range(1, 5):   # RAF PNL (NEW) local office profit changes after the fact too — refresh 4 prior weeks (Maud 2026-12-11)
        wk = we - dt.timedelta(days=7 * back)
        got = raf_local_office(wk - dt.timedelta(days=7))
        if got:
            data["prior"]["raf"].setdefault(hdr(wk), {}).update(got)
    for wk in nc_weeks:
        k = wk.isoformat()
        if k in tab["org"]["raf"]:
            data["prior"]["raf"].setdefault(hdr(wk), {})["NC over rides"] = tab["org"]["raf"][k]
        if k in tab["org"]["carlos"]:
            data["prior"]["carlos"].setdefault(hdr(wk), {})["Overrides"] = tab["org"]["carlos"][k]
    for wk in (prior, before):
        k = wk.isoformat()
        if k in tab["att"]:
            data["prior"]["raf"].setdefault(hdr(wk), {})["ATT Program over ride"] = tab["att"][k]
    data["tableau_raw"] = tab
    data["notes"] = notes
    for n in notes:
        print(f"  NOTE {n}")
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / f"values_{we.isoformat()}.json"
    out.write_text(json.dumps(data, indent=2))
    print(f"saved {out}")
    return out


# ---------------------------------------------------------------- sheet ops
def _meta(s, sid: str, title: str) -> dict:
    for sh in s.get(spreadsheetId=sid, fields="sheets.properties").execute()["sheets"]:
        if sh["properties"]["title"] == title:
            return sh["properties"]
    sys.exit(f"tab {title!r} not found")


def _block(s, p: dict, tab: str):
    """(rows, first_row, last_row, newest_col_idx) of the finance block — found by label, not position."""
    v = s.values().get(spreadsheetId=p["sheet"], range=f"'{tab}'!A1:Z400", valueRenderOption="FORMULA").execute()["values"]
    first = next(i for i, r in enumerate(v, 1) if r and _n(r[0]) == _n(p["first"]))
    last = next(i for i, r in enumerate(v, 1) if i > first and r and _n(r[0]).startswith(_n(p["last"])))
    head = v[first - 1]
    col = next(j for j, x in enumerate(head) if re.match(r"^WE \d+\.\d+$", str(x).strip()))
    return v, first, last, col


def dup(who: str, we: dt.date) -> str:
    s, p = bank.sheets(), PEOPLE[who]
    src = _meta(s, p["sheet"], p["tab"])
    name = f"{p['tab']} (TEST {hdr(we)})"
    s.batchUpdate(spreadsheetId=p["sheet"], body={"requests": [{"duplicateSheet": {
        "sourceSheetId": src["sheetId"], "insertSheetIndex": src["index"] + 1, "newSheetName": name}}]}).execute()
    print(f"  {who}: made test tab {name!r}")
    return name


def _col(j: int) -> str:
    out = ""
    j += 1
    while j:
        j, r = divmod(j - 1, 26)
        out = chr(65 + r) + out
    return out


def fill(who: str, we: dt.date, tab: str | None, values: dict, prior: dict, dry: bool) -> None:
    s, p = bank.sheets(), PEOPLE[who]
    tab = tab or p["tab"]
    gid = _meta(s, p["sheet"], tab)["sheetId"]
    v, first, last, col = _block(s, p, tab)
    newest = str(v[first - 1][col]).strip()
    label_row = {_n(r[0]): i for i, r in enumerate(v, 1) if first < i <= last and r and str(r[0]).strip()}
    print(f"{who} / {tab!r}: block rows {first}-{last}, newest column {_col(col)} = {newest!r}")
    fresh = newest != hdr(we)   # only a brand-new column gets its manual rows cleared
    if not fresh:
        print(f"  {hdr(we)} is already there — refreshing it in place (no new column, hand-filled rows left alone)")
    elif dry:
        print(f"  would insert cells at {_col(col)}{first}:{_col(col)}{last} (shift right) and copy {newest!r} into it")
    else:
        reqs = [
            {"insertRange": {"range": {"sheetId": gid, "startRowIndex": first - 1, "endRowIndex": last,
                                       "startColumnIndex": col, "endColumnIndex": col + 1}, "shiftDimension": "COLUMNS"}},
            {"copyPaste": {"source": {"sheetId": gid, "startRowIndex": first - 1, "endRowIndex": last,
                                      "startColumnIndex": col + 1, "endColumnIndex": col + 2},
                           "destination": {"sheetId": gid, "startRowIndex": first - 1, "endRowIndex": last,
                                           "startColumnIndex": col, "endColumnIndex": col + 1},
                           "pasteType": "PASTE_NORMAL"}},
        ]
        s.batchUpdate(spreadsheetId=p["sheet"], body={"requests": reqs}).execute()
        print(f"  inserted new column {_col(col)} (copy of {newest!r})")
        v, first, last, col = _block(s, p, tab)
    L = _col(col)
    data = [{"range": f"'{tab}'!{L}{first}", "values": [[hdr(we)]]}]
    todo = []
    for label in MANUAL[who]:   # exact label, or a row that starts with it (labels like "… - 24/24" change)
        i = label_row.get(_n(label)) or next((r for k, r in label_row.items() if k.startswith(_n(label))), None)
        if i and _n(label) not in {_n(k) for k in values}:
            if fresh:
                data.append({"range": f"'{tab}'!{L}{i}", "values": [[""]]})
            todo.append(f"{label} — {MANUAL[who][label]}")
    for label, val in values.items():
        i = label_row.get(_n(label))
        if i is None:
            print(f"  NO ROW for {label!r}")
            continue
        if val is None:
            todo.append(f"{label} — source had no number")
            continue
        if val == "":   # deliberately blank this week (shows turquoise)
            data.append({"range": f"'{tab}'!{L}{i}", "values": [[""]]})
            todo.append(f"{label} — left blank this week")
            continue
        cur = (v[i - 1] + [""] * (col + 1))[col]
        if str(cur).startswith("="):
            print(f"  skip {label!r} (formula row)")
            continue
        data.append({"range": f"'{tab}'!{L}{i}", "values": [[val]]})
        print(f"  {L}{i:<4} {label:<40} {val:>14,.2f}")
    head = v[first - 1]
    for wk_hdr, vals in prior.items():
        j = next((k for k, x in enumerate(head) if k != col and str(x).strip() == wk_hdr), None)
        if j is None:
            print(f"  no {wk_hdr!r} column for the prior-week update")
            continue
        for label, val in vals.items():
            i = label_row.get(_n(label))
            if i is None:
                continue
            old = (v[i - 1] + [""] * (j + 1))[j]
            if _num(old) is not None and val is not None and abs(_num(old) - val) < 0.005:
                continue   # unchanged
            data.append({"range": f"'{tab}'!{_col(j)}{i}", "values": [[val]]})
            print(f"  {_col(j)}{i:<4} {label} ({wk_hdr}): {old} -> {val:,.2f}")
    if not dry:
        s.values().batchUpdate(spreadsheetId=p["sheet"], body={"valueInputOption": "USER_ENTERED", "data": data}).execute()
        print(f"  wrote {len(data)} cells")
        if who == "raf":
            highlight_empty(s, p, tab)
    print("  FOR YOU TO FILL:" if todo else "  nothing left blank")
    for t in todo:
        print(f"    - {t}")
    print("  CHECK (kept from last week):")
    for k, why in CHECK[who].items():
        print(f"    - {k} — {why}")
    if who == "raf" and not dry:
        print("  RAF CHECKS (Maud's Loom 2026-11-27):")
        for line in raf_checks(s, p, tab, we):
            print(f"    {line}")


def raf_aptel_paid(we: dt.date, s=None) -> tuple[float, float, dt.date, dt.date]:
    """Everything Raf's Tiller shows paid to Aptel in the week ending the Sunday before the WE (main weekly payment
    + small fees), as a negative total; also the main payment(s) alone. Maud 2026-11-27: Aptel row = full amount."""
    s = s or bank.sheets()
    hi = we - dt.timedelta(days=7)
    lo = hi - dt.timedelta(days=6)
    tx = s.values().get(spreadsheetId=bank.PEOPLE["raf"]["tiller"], range="Transactions!A1:T40000",
                        valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
    h = tx[0]
    d_, de, am = h.index("Date"), h.index("Description"), h.index("Amount")
    paid = [r[am] for r in (x + [""] * len(h) for x in tx[1:]) if isinstance(r[d_], (int, float))
            and "aptel" in str(r[de]).lower() and isinstance(r[am], (int, float))
            and lo <= EPOCH + dt.timedelta(days=int(r[d_])) <= hi]
    return round(sum(paid), 2), round(sum(a for a in paid if a <= -1000), 2), lo, hi




def raf_checks(s, p: dict, tab: str, we: dt.date) -> list[str]:
    """Friday checks on Raf's new column (Loom 2026-11-27). Reports only — never changes the sheet.
      1. Personal Pay = −(Apex Owner salary × 1.12 + owner's draw from the Apex note); other extras don't count.
      2. Aptel - Call Center = what was actually paid to Aptel the week prior (Raf's Tiller), not a flat 1,800.
      3. Interviewer #1–#5 = Raf's number in ARS 'Check Payments' (row Raf Hidalgo, same WE) − Aisha's pay."""
    v, first, last, col = _block(s, p, tab)
    rows = {_n(r[0]): r for i, r in enumerate(v, 1) if first < i <= last and r and str(r[0]).strip()}
    def cell(label):
        r = rows.get(_n(label)) or next((x for k, x in rows.items() if k.startswith(_n(label))), None)
        return _num((r + [""] * (col + 1))[col]) if r else None
    out = []
    # 1. Personal Pay
    pp = cell("Personal Pay")
    try:
        want, why = raf_personal_pay(we - dt.timedelta(days=7))
    except Exception as e:  # noqa: BLE001
        want, why = None, f"couldn't read the Raf Admin Pay workbook ({str(e)[:80]})"
    if want is None:
        out.append(f"FLAG Personal Pay {pp or 0:,.2f} — {why}")
    else:
        out.append(f"{'OK ' if pp is not None and abs(pp - want) < 0.01 else 'FLAG'} Personal Pay {pp or 0:,.2f} "
                   f"(expected {want:,.2f}) — {why}")
    # 2. Aptel — Raf's Tiller, week ending the Sunday before the WE
    try:
        actual, main, lo, hi = raf_aptel_paid(we, s)
        ap = cell("Aptel")
        ok = ap is not None and abs(ap - actual) < 0.01
        out.append(f"{'OK ' if ok else 'FLAG'} Aptel {ap:,.2f} vs paid {lo:%m/%d}–{hi:%m/%d}: {actual:,.2f} "
                   f"(main payment {main:,.2f} + fees {actual - main:,.2f}) — if changed, also update Recruiter Spend "
                   "on RAF PNL (NEW)")
    except Exception as e:  # noqa: BLE001
        out.append(f"FLAG Aptel: couldn't read Raf's Tiller ({str(e)[:80]})")
    # 3. Interviewers vs ARS Check Payments
    try:
        cp = s.values().get(spreadsheetId=ARS, range="'Check Payments'!A1:CZ120",
                            valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
        key = f"{we.month}.{we.day}"
        j = next(j for j, c in enumerate(cp[0]) if re.sub(r"^we\s*", "", _n(c)).split(" ")[0] == key)
        raf_row = next(r for r in cp if r and _n(r[0]) == "raf hidalgo")
        sent = _num((raf_row + [""] * (j + 1))[j])
        aisha = abs(cell("Aisha") or 0)
        ints = sum(abs(cell(f"Interviewer #{k}") or 0) for k in range(1, 6))
        if sent is None:
            out.append(f"FLAG Interviewers: no number for {key} in ARS Check Payments (Raf Hidalgo row)")
        else:
            ok = abs(ints - (sent - aisha)) < 0.01
            out.append(f"{'OK ' if ok else 'FLAG'} Interviewers #1–#5 {ints:,.2f} vs Check Payments {sent:,.2f} − Aisha "
                       f"{aisha:,.2f} = {sent - aisha:,.2f}")
    except Exception as e:  # noqa: BLE001
        out.append(f"FLAG Interviewers: couldn't match ARS Check Payments ({str(e)[:80]})")
    return out


TURQUOISE = {"red": 0.50, "green": 0.86, "blue": 0.90}   # light blue-turquoise


def highlight_empty(s, p: dict, tab: str) -> None:
    """Conditional format on the 4 newest weeks: an empty cell on a labelled row turns turquoise and goes back
    to normal as soon as something is typed. Re-applied every run (the column insert shifts the old rule)."""
    meta = s.get(spreadsheetId=p["sheet"], fields="sheets(properties(sheetId,title),conditionalFormats)").execute()
    sh = next(x for x in meta["sheets"] if x["properties"]["title"] == tab)
    gid = sh["properties"]["sheetId"]
    _, first, last, col = _block(s, p, tab)
    def _ours(rule) -> bool:   # identified by our formula, not the colour (the API rounds colours)
        vals = rule.get("booleanRule", {}).get("condition", {}).get("values", [])
        f = vals[0].get("userEnteredValue", "") if vals else ""
        return f.startswith("=AND($A") and "<>\"\",LEN(" in f
    mine = [i for i, r in enumerate(sh.get("conditionalFormats", [])) if _ours(r)]
    reqs = [{"deleteConditionalFormatRule": {"sheetId": gid, "index": i}} for i in sorted(mine, reverse=True)]
    top = first + 1
    reqs.append({"addConditionalFormatRule": {"index": 0, "rule": {
        "ranges": [{"sheetId": gid, "startRowIndex": top - 1, "endRowIndex": last,
                    "startColumnIndex": col, "endColumnIndex": col + 4}],
        "booleanRule": {"condition": {"type": "CUSTOM_FORMULA",
                                      "values": [{"userEnteredValue": f'=AND($A{top}<>"",LEN({_col(col)}{top})=0)'}]},
                        "format": {"backgroundColor": TURQUOISE}}}}})
    s.batchUpdate(spreadsheetId=p["sheet"], body={"requests": reqs}).execute()
    print(f"  turquoise-when-empty on {_col(col)}{top}:{_col(col + 3)}{last}")


def shot(who: str, tab: str | None) -> Path:
    import fitz  # PyMuPDF
    from google.auth.transport.requests import AuthorizedSession
    s, p = bank.sheets(), PEOPLE[who]
    tab = tab or p["tab"]
    gid = _meta(s, p["sheet"], tab)["sheetId"]
    _, first, last, col = _block(s, p, tab)
    rng = f"A{first}:{_col(col + 3)}{last}"
    url = (f"https://docs.google.com/spreadsheets/d/{p['sheet']}/export?format=pdf&gid={gid}&range={rng}"
           f"&portrait=true&fitw=true&gridlines=true&printtitle=false&sheetnames=false&pagenum=UNDEFINED"
           f"&top_margin=0.2&bottom_margin=0.2&left_margin=0.2&right_margin=0.2")
    r = AuthorizedSession(bank.creds()).get(url)
    r.raise_for_status()
    page = fitz.open(stream=r.content, filetype="pdf")[0]
    clip = fitz.Rect(page.rect)
    blocks = page.get_text("blocks")
    if blocks:
        clip.y1 = min(page.rect.y1, max(b[3] for b in blocks) + 12)
        clip.x1 = min(page.rect.x1, max(b[2] for b in blocks) + 12)
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / f"{who}_finances_{dt.date.today().isoformat()}.png"
    page.get_pixmap(dpi=200, clip=clip).save(out)
    print(f"  saved {out}  (send to {p['slack']})")
    return out


def _kv(items) -> dict:
    out = {}
    for it in items or []:
        k, _, val = it.partition("=")
        out[k.strip()] = _num(val)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["pull", "dup", "fill", "shot"])
    ap.add_argument("--who", choices=list(PEOPLE))
    ap.add_argument("--we", help="week-ending Sunday YYYY-MM-DD (default: the coming Sunday)")
    ap.add_argument("--tab", help="fill/shot this tab instead of the live one (e.g. the test copy)")
    ap.add_argument("--values", help="JSON from pull (default: values_<we>.json)")
    ap.add_argument("--set", action="append", help='extra/override row for the new week: "Label=amount"')
    ap.add_argument("--prior", action="append", help='last week\'s column: "Label=amount"')
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    we = dt.date.fromisoformat(a.we) if a.we else coming_sunday(dt.date.today())
    if a.cmd != "pull" and not a.who:
        ap.error("--who is required")
    if a.cmd == "pull":
        pull(we)
    elif a.cmd == "dup":
        dup(a.who, we)
    elif a.cmd == "fill":
        path = Path(a.values) if a.values else OUT / f"values_{we.isoformat()}.json"
        d = json.loads(path.read_text())
        vals = {**d[a.who], **_kv(a.set)}
        prior = d["prior"][a.who]
        if a.prior:
            prior.setdefault(hdr(we - dt.timedelta(days=7)), {}).update(_kv(a.prior))
        fill(a.who, we, a.tab, vals, prior, a.dry_run)
        for n in d.get("notes", []):
            if n.lower().startswith(a.who):
                print(f"  NOTE {n}")
    else:
        shot(a.who, a.tab)


if __name__ == "__main__":
    main()
