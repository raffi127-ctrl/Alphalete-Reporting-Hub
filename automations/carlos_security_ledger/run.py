"""Carlos Business Security ledger — Tableau (NetSuite Security Ledger SFDC) → 'Security Ledger'
tab of Carlos's Business & Personal P&L sheet.  Runs DAILY (the ledger itself updates weekly).

HOW
  * Real Chrome over CDP with a COPY of Carlos's everyday Chrome profile (logged into
    Tableau Cloud as him).  Profile dir /tmp/carlos_tableau_cdp_profile, port 9249 —
    separate from vantura_churn (9246) / resume_pushing (9245) / apex (9247 / 9248).
    Read-only on the source profile; nothing is typed into any login.
  * View: OverridesICDView / NETSUITE SECURITY LEDGER SFDC.  Download → Crosstab of
    'Transaction Details' (all ICDs; we keep Carlos's rows) and 'SFDC Total Balance'.
  * Rows are classified (override credits by campaign, payouts to bank, transfers to
    other ICDs, fees, bonuses) and the whole tab is rewritten newest-first.

  python -m automations.carlos_security_ledger.run            # live
  python -m automations.carlos_security_ledger.run --dry-run  # download + classify, no write
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

CDP_PROFILE = "/tmp/carlos_tableau_cdp_profile"
CDP_PORT = "9249"
VIEW = "https://us-east-1.online.tableau.com/#/site/sci/views/OverridesICDView/NETSUITESECURITYLEDGERSFDC"
PNL_SHEET_ID = os.environ.get("CARLOS_PNL_SHEET_ID", "1ngQtKRNeuGV_FDBp-d9boZmxp6cO3T4IKa7k2NdiLq0")
TAB = "Security Ledger"
CAP_TAB = "Captain Bonus (Tableau)"
OVR_TAB = "Override Weekly (Tableau)"
DATES_TAB = "Override Dates (Tableau)"
ICD_TAB = "Override by ICD (Tableau)"
ICD_HEADER = ["Week (Sun)", "P&L week ending (Sat)", "Period", "ICD owner", "ICD office", "Override", "Pulled"]
ICD_VIEW = VIEW.rsplit("/", 1)[0] + "/MYOVERRIDESUMMARY"


def dates_views(year: int) -> list[str]:
    """Guessed view URLs for the 'Dates to Remember <year>' sheet (Tableau names it per year)."""
    base = VIEW.rsplit("/", 1)[0] + "/"
    return [base + v for v in (f"DATESTOREMEMBER-{year}", f"DATESTOREMEMBER{year}", f"DatestoRemember{year}")]


def year_may_exist(year: int, names) -> bool:
    """False when Tableau's own list of the workbook names a dates page for
    other years and none for this one. Each guess at a missing page waits 2
    minutes. No list, or a list naming no year: guess as before."""
    years = {int(y) for n in names if "date" in n.lower() for y in re.findall(r"20\d\d", n)}
    return not years or year in years


def dates_years(today: dt.date | None = None) -> list[int]:
    """Years to pull, newest first. Jan-Feb also pull last year: December closes in January
    (WE 1/3/2027 still counts as 2026, Maud 2026-12-16), and the new year's view may not exist yet."""
    today = today or dt.date.today()
    return [today.year] + ([today.year - 1] if today.month <= 2 else [])
OVR_HEADER = ["Week (Sun)", "P&L week ending (Sat)", "Period", "Standard override", "Pulled", "Source"]
OVR_SOURCE = "Tableau → Overrides ICD View → ORG Override Summary (Carlos Hidalgo, all campaign rows)"
TILLER_ID = "1D2mjKSRNCM3fleq8e7uJyRuIotVqMfEW6baC7DV9fAE"
BAL_TAB = "Balances"
HUB_WB = "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E"   # Alphalete Org/Captainship Reports (override_bulletin fills it weekly from Tableau)
HUB_OVR_TAB = "Org Overrides Ongoing Report"
HUB_DD_TAB = "Org DDs Ongoing Report"
CAP_HEADER = ["DD week (Sun)", "Lands in P&L week ending (Sat)", "Captain's Bonus", "DD total to ICD (Tableau)", "Live Tableau check (current week)", "Source", "Pulled"]
DD_VIEW = "https://us-east-1.online.tableau.com/#/site/sci/views/DirectDepositICDVIEWVersion2_0/DDDETAIL"
DD_ORG_VIEW = "https://us-east-1.online.tableau.com/#/site/sci/views/DirectDepositICDVIEWVersion2_0/DDDETAILORG"
CAP_RE = re.compile(r"captain'?s?\s*bonus", re.I)
OUT_DIR = Path.home() / "Library/Application Support/carlos_security_ledger"
TOKEN = Path.home() / ".config/recruiting-report/oauth-token.json"
OWNER = "carlos hidalgo"
EPOCH = dt.date(1899, 12, 30)

# SCI's retail year is 13 periods ('Period 2026-13' is followed by
# 'Period 2027-1'). The runs below guess "this month's period ± 1"; before
# 2027 they used TODAY's year and dropped anything below 1, so on 1/4/27 the
# still-settling December periods (2026-12 / 2026-13) were never pulled again.
# A period is (year, number); a bare number still means this year (CLI flags).
PERIODS_PER_YEAR = 13


def periods_around(today: dt.date, offsets) -> list:
    """[(year, n)] for today's month + each offset, wrapping across years.
    January also reaches one period further back: December's money lands
    in P12 or P13 depending on the week."""
    offsets = list(offsets)
    if today.month == 1 and min(offsets) > -2:
        offsets.append(min(offsets) - 1)
    out = []
    for off in offsets:
        y, n = today.year, today.month + off
        if n < 1:
            y, n = y - 1, n + PERIODS_PER_YEAR
        elif n > PERIODS_PER_YEAR:
            y, n = y + 1, n - PERIODS_PER_YEAR
        if (y, n) not in out:
            out.append((y, n))
    return out


def period_label(p) -> str:
    """(2026, 13) -> 'Period 2026-13'; a bare 7 -> 'Period <this year>-7'."""
    y, n = p if isinstance(p, (tuple, list)) else (dt.date.today().year, p)
    return f"Period {int(y)}-{int(n)}"


def _period_file(p) -> str:
    """File-name tag: (2026, 13) -> '2026-13', 7 -> '7' (as before)."""
    return "%d-%d" % tuple(p) if isinstance(p, (tuple, list)) else str(p)
HEADER = ["Date", "Explanation", "Kind", "Campaign", "Amount", "Running balance", "Document", "Week ending (Sat)", "Month", "Pulled"]


# A PERIOD SCI HAS NOT OPENED YET shows an empty dashboard, and each ask waits
# about 8 minutes for it. 1/1/2027 asked for 2027-1 and 2027-2, twice each, and
# the run was cut off at its limit three times over. Once one is seen empty it
# and everything after it are skipped for the rest of the run. Never a period
# already on the tab: that one exists, so an empty page is Tableau's hiccup.
_EMPTY: set = set()


def _period_key(p) -> tuple:
    return tuple(p) if isinstance(p, (tuple, list)) else (dt.date.today().year, p)


def note_if_empty(p, err) -> None:
    if "saw 0 thumb" in str(err):
        _EMPTY.add(_period_key(p))


def not_open_yet(p, on_tab) -> bool:
    return period_label(p) not in on_tab and any(_period_key(p) >= e for e in _EMPTY)


def log(msg: str) -> None:
    print(f"[{dt.datetime.now().replace(microsecond=0).isoformat()}] {msg}", flush=True)


def money(s) -> float:
    s = str(s).replace("$", "").replace(",", "").strip()
    neg = s.startswith("-") or s.startswith("(")
    v = float(re.sub(r"[^\d.]", "", s) or 0)
    return -v if neg else v


def classify(expl: str, amt: float) -> tuple[str, str]:
    e = re.sub(r"\s+", " ", expl.lower()).strip()   # Tableau text carries double spaces ("Wire security  payment")
    camp = ""
    m = re.search(r"override[s]?\s*-\s*(.+)$", expl, re.I) or re.search(r"overrides\s{2,}(.+)$", expl, re.I)
    if m:
        camp = m.group(1).strip()
    if "credico" in e:
        return "Override - Credico", "Credico"
    if "special override" in e:
        return "Override - Special", camp or "Special"
    if "standard override" in e or "std or" in e:
        return "Override - Standard", camp
    if "wire fee" in e or "ach fee" in e or e.endswith(" fee") or " fee " in e:
        return "Fee", ""
    if "security payment" in e or "sec draw" in e or ("wire" in e and "payment" in e):
        return "Payout to bank", ""
    if "security transfer" in e or "autho " in e or "sec dep" in e or "balance transfe" in e:
        return ("Transfer out (to other ICD / account)" if amt < 0 else "Transfer in"), ""
    if "bonus" in e or "r&r" in e:
        return "Bonus", camp
    if "burn" in e or "chargeback" in e or "deduct" in e:
        return "Deduction", ""
    return ("Other credit" if amt > 0 else "Other debit"), ""


def pull_hub() -> tuple[list[list], float]:
    """Lucy path: the Hub's shared Tableau session (ownerville SSO), no Chrome profile copy.
    Uses the ORG DD Detail view (that login sees every captain) and keeps Carlos's rows."""
    from automations.shared.tableau_patchright import download_crosstab_patchright
    from automations.override_bulletin.pulls import read_crosstab
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    det = OUT_DIR / "Transaction_Details.csv"
    bal = OUT_DIR / "SFDC_Total_Balance.csv"
    # Lucy 2's Tableau login is Carlos's, so this export is HIS slice, not all ICDs: its newest
    # date is his last transaction (8-16 day gaps), not the feed's. 10/11 + 10/12 both alerted
    # "newest 10/08" while the all-ICD view already had Fri 10/09 (7 other offices). Skip the
    # date judge for this one sheet only; override_bulletin's all-ICD pull still owes it.
    os.environ["ALPHALETE_SKIP_FRESHNESS"] = "1"
    try:
        download_crosstab_patchright(VIEW, "Transaction Details", det, verbose=False)
    finally:
        os.environ.pop("ALPHALETE_SKIP_FRESHNESS", None)
    download_crosstab_patchright(VIEW, "SFDC Total Balance", bal, verbose=False)
    try:
        download_crosstab_patchright(DD_ORG_VIEW, "ORG DD Detail", OUT_DIR / "DD_Detail.csv", verbose=False)
    except Exception as e:  # noqa: BLE001
        log(f"ORG DD Detail download failed (captain bonus not updated this run): {str(e)[:120]}")
    rows = read_crosstab(det)
    hdr = rows[0]
    ix = {h: i for i, h in enumerate(hdr)}
    out = [r for r in rows[1:] if OWNER in str(r[ix["ICD Owner Name and OFFICE NAME"]]).lower() and r[ix["Date"]] != "Total"]
    balance = None
    for r in read_crosstab(bal)[1:]:
        if len(r) > 2 and OWNER in str(r[1]).lower():
            balance = money(r[2])
    return [hdr] + out, balance


def pull() -> tuple[list[list], float]:
    from patchright.sync_api import sync_playwright
    from automations.vantura_churn import cdp_pull as cp
    from automations.recruiting_report.opt_phase import drive_crosstab_dialog
    from automations.override_bulletin.pulls import read_crosstab

    cp.CDP_PROFILE = CDP_PROFILE
    cp.CDP_PORT = CDP_PORT
    subprocess.run(["pkill", "-f", "carlos_tableau_cdp_profile"], capture_output=True)
    time.sleep(1)
    cp._copy_default_profile()
    proc = cp._launch(VIEW)
    log(f"launched real Chrome pid={proc.pid}")
    time.sleep(25)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    det = OUT_DIR / "Transaction_Details.csv"
    bal = OUT_DIR / "SFDC_Total_Balance.csv"
    try:
        with sync_playwright() as p:
            b = p.chromium.connect_over_cdp(f"http://127.0.0.1:{CDP_PORT}")
            page = b.contexts[0].pages[0]
            for _ in range(30):
                if "tableau.com/#/site" in page.url and "signin" not in page.url.lower():
                    break
                time.sleep(2)
            try:
                log(f"landed on: {page.url[:110]} | title: {page.title()[:70]}")
            except Exception:  # noqa: BLE001
                pass
            if "signin" in page.url.lower() or "login" in page.url.lower() or "sso." in page.url.lower() or "idp" in page.url.lower():
                raise SystemExit("TABLEAU SESSION MISSING — Carlos's everyday Chrome is no longer signed into "
                                 "Tableau Cloud. He must sign in there once; nothing is typed by this job.")
            drive_crosstab_dialog(page, VIEW, "Transaction Details", det, verbose=False)
            drive_crosstab_dialog(page, VIEW, "SFDC Total Balance", bal, verbose=False)
            try:
                drive_crosstab_dialog(page, DD_VIEW, "ICD dd Detail", OUT_DIR / "DD_Detail.csv", verbose=False)
            except Exception as e:  # noqa: BLE001
                log(f"DD Detail download failed (captain bonus not updated this run): {str(e)[:120]}")
    finally:
        subprocess.run(["pkill", "-f", "carlos_tableau_cdp_profile"], capture_output=True)
    rows = read_crosstab(det)
    hdr = rows[0]
    ix = {h: i for i, h in enumerate(hdr)}
    out = []
    for r in rows[1:]:
        if OWNER not in str(r[ix["ICD Owner Name and OFFICE NAME"]]).lower() or r[ix["Date"]] == "Total":
            continue
        out.append(r)
    balance = None
    for r in read_crosstab(bal)[1:]:
        if len(r) > 2 and OWNER in str(r[1]).lower():
            balance = money(r[2])
    return [hdr] + out, balance


def to_rows(raw: list[list]) -> list[list]:
    hdr = raw[0]
    ix = {h: i for i, h in enumerate(hdr)}
    today = dt.date.today()
    recs = []
    for r in raw[1:]:
        d = dt.datetime.strptime(r[ix["Date"]], "%m/%d/%Y").date()
        amt = money(r[ix["Transaction Amount"]])
        expl = str(r[ix["NS_Explanation__c"]]).strip()
        kind, camp = classify(expl, amt)
        we = d + dt.timedelta(days=(5 - d.weekday()) % 7)          # Saturday
        recs.append(((d - EPOCH).days, expl, kind, camp, amt, money(r[ix["NS Running Balance"]]),
                     str(r[ix["NS_Document_Number__c"]]), (we - EPOCH).days, d.strftime("%Y-%m"), today.isoformat(),
                     int(str(r[ix["Row no"]]) or 0)))
    recs.sort(key=lambda x: (x[0], x[10]), reverse=True)
    return [list(x[:10]) for x in recs]


def captain_rows(path: Path) -> list[list]:
    """[[dd_week_serial, captain_bonus, grand_total_to_icd, landing_week_serial, pulled]] from an ICD dd Detail crosstab."""
    from automations.override_bulletin.pulls import read_crosstab, _num_locale
    if not path.exists():
        return []
    rows = read_crosstab(path)
    hdr = rows[0]
    ix = {h: i for i, h in enumerate(hdr)}
    wk = next((i for h, i in ix.items() if "DD Week" in h), None)
    tc = next((i for h, i in ix.items() if "Total $ to ICD" in h), None)
    if wk is None or tc is None:
        return []
    by_week: dict = {}
    grand = None
    for r in rows[1:]:
        if len(r) <= max(wk, tc):
            continue
        amt = _num_locale(r[tc]) or 0.0
        if "grand total" in str(r[0]).lower():          # its DD Week cell reads "Total"
            grand = amt
            continue
        try:
            d = dt.datetime.strptime(r[wk], "%m/%d/%Y").date()
        except ValueError:
            continue
        if OWNER not in str(r[1]).lower():
            continue
        e = by_week.setdefault(d, {"cap": 0.0, "gt": 0.0})
        e["gt"] += amt                                        # Carlos's total to ICD that DD week (= the Thursday deposit)
        if any(CAP_RE.search(str(c)) for c in r):
            e["cap"] += amt
    out = []
    for d, e in sorted(by_week.items(), reverse=True):
        land = d + dt.timedelta(days=7)          # DD week (Sat) → paid the next Thursday → P&L week ending the following Sat
        out.append([(d - EPOCH).days, round(e["cap"], 2), round(e["gt"], 2), (land - EPOCH).days, dt.date.today().isoformat()])
    return out


def _label_date(lbl: str):
    m = re.match(r"\s*(\d{1,2})\.(\d{1,2})\.(\d{2,4})\s*$", str(lbl))
    if not m:
        return None
    y = int(m.group(3)); y = y + 2000 if y < 100 else y
    try:
        return dt.date(y, int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None


def hub_captain_history(svc) -> dict:
    """{dd_week_sunday: {'cap': x, 'dd': y}} from the Hub workbook, which override_bulletin fills every week
    straight from Tableau (DD DETAIL ORG → Captain's Bonus row; Org DDs → Grand Total to ICD)."""
    ov = svc.values().get(spreadsheetId=HUB_WB, range=f"'{HUB_OVR_TAB}'!A1:DZ200", valueRenderOption="FORMATTED_VALUE").execute().get("values", [])
    out: dict = {}
    hdr = None
    in_cap = False
    for i, r in enumerate(ov):
        a = str(r[0]).strip().lower() if r else ""
        if "captain/special overrides only" in a:
            in_cap = True; hdr = r; continue
        if in_cap and a == "carlos hidalgo":
            nxt = ov[i + 1] if i + 1 < len(ov) else []
            if nxt and "captain override" in str(nxt[0]).lower():
                for j, lbl in enumerate(hdr):
                    d = _label_date(lbl)
                    if d and j < len(nxt) and str(nxt[j]).strip():
                        out.setdefault(d, {})["cap"] = money(nxt[j])
            break
    dd = svc.values().get(spreadsheetId=HUB_WB, range=f"'{HUB_DD_TAB}'!A1:DZ200", valueRenderOption="FORMATTED_VALUE").execute().get("values", [])
    if dd:
        hdr = dd[0]
        for r in dd[1:]:
            if r and str(r[0]).strip().lower().startswith("carlos hidalgo"):
                for j, lbl in enumerate(hdr):
                    d = _label_date(lbl)
                    if d and j < len(r) and str(r[j]).strip():
                        out.setdefault(d, {})["dd"] = money(r[j])
                break
    return out


def write_captain_table(svc, live_rows: list[list]) -> str:
    """Rewrite the Captain Bonus tab: every week the Hub captured from Tableau, plus the live DD Detail
    figure for the current week as a cross-check."""
    hist = hub_captain_history(svc)
    live = {dt.date.fromordinal(EPOCH.toordinal() + r[0]) + dt.timedelta(days=1): r[1] for r in live_rows}  # DD week Sat → Sun label
    rows = []
    for d in sorted(set(hist) | set(live), reverse=True):
        h = hist.get(d, {})
        cap = h.get("cap")
        lv = live.get(d)
        if cap is None and lv is not None:
            cap = lv
        src = "Tableau DD Detail (Hub weekly capture)" if "cap" in h else "Tableau DD Detail (live pull)"
        rows.append([(d - EPOCH).days, (d + dt.timedelta(days=6) - EPOCH).days, cap if cap is not None else 0,
                     h.get("dd", ""), lv if lv is not None else "", src, dt.date.today().isoformat()])
    svc.values().clear(spreadsheetId=PNL_SHEET_ID, range=f"'{CAP_TAB}'!A1:G400").execute()
    svc.values().update(spreadsheetId=PNL_SHEET_ID, range=f"'{CAP_TAB}'!A1:G{len(rows) + 1}", valueInputOption="RAW",
                        body={"values": [CAP_HEADER] + rows}).execute()
    mism = [r for r in rows if r[4] != "" and abs(float(r[4]) - float(r[2])) > 0.01]
    return f"captain table: {len(rows)} weeks; live-vs-Hub mismatches: {len(mism)}" + (f" {mism[0][:5]}" if mism else "")


def upsert_captain(svc, rows: list[list]) -> str:
    if not rows:
        return "no captain rows"
    vals = svc.values().get(spreadsheetId=PNL_SHEET_ID, range=f"'{CAP_TAB}'!A1:E400", valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
    have = {r[0]: i + 1 for i, r in enumerate(vals) if i > 0 and r and isinstance(r[0], (int, float))}
    msgs = []
    for row in rows:
        if row[0] in have:
            svc.values().update(spreadsheetId=PNL_SHEET_ID, range=f"'{CAP_TAB}'!A{have[row[0]]}:E{have[row[0]]}", valueInputOption="RAW", body={"values": [row]}).execute()
            msgs.append(f"updated DD week {dt.date.fromordinal(EPOCH.toordinal() + row[0])}: captain {row[1]:,.2f}")
        else:
            svc.values().append(spreadsheetId=PNL_SHEET_ID, range=f"'{CAP_TAB}'!A1:E1", valueInputOption="RAW", insertDataOption="INSERT_ROWS", body={"values": [row]}).execute()
            msgs.append(f"added DD week {dt.date.fromordinal(EPOCH.toordinal() + row[0])}: captain {row[1]:,.2f}")
    return "; ".join(msgs)


def update_balances(svc) -> str:
    """Copy each account's Last Balance from the Tiller Accounts tab into Balances!C (rows keyed by account # in col E)."""
    acc = svc.values().get(spreadsheetId=TILLER_ID, range="Accounts!A1:R100", valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
    if not acc:
        return "tiller accounts: nothing read"
    hdr = acc[0]
    ib = hdr.index("Last Balance"); ia = hdr.index("Account #"); iu = hdr.index("Last Update") if "Last Update" in hdr else None
    def _k(v):   # account numbers with a leading zero (0573, 0021, 0253) come back as 573 / 21 / 253 from one side or the other
        t = str(v).strip().split(".")[0]
        return t.zfill(4) if t.isdigit() else t
    tb = {_k(r[ia]): (r[ib], r[iu] if iu is not None and iu < len(r) else "") for r in acc[1:] if len(r) > max(ib, ia) and str(r[ia]).strip()}
    rows = svc.values().get(spreadsheetId=PNL_SHEET_ID, range=f"'{BAL_TAB}'!A1:E60", valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
    data = []
    n = 0
    for i, r in enumerate(rows, start=1):
        key = _k(r[4]) if len(r) > 4 and str(r[4]).strip() else ""
        if key in tb:
            data.append({"range": f"'{BAL_TAB}'!C{i}", "values": [[tb[key][0]]]}); n += 1
    if data:
        data.append({"range": f"'{BAL_TAB}'!H1", "values": [[f"Tiller balances as of {dt.date.today().isoformat()}"]]})
        svc.values().batchUpdate(spreadsheetId=PNL_SHEET_ID, body={"valueInputOption": "RAW", "data": data}).execute()
    expected = sum(1 for r in rows[1:] if len(r) > 4 and str(r[4]).strip())
    if n < expected:
        log(f"WARNING balances: only {n} of {expected} account rows matched Tiller — check account numbers on the Balances tab")
    return f"balances: {n} of {expected} accounts updated from Tiller"


def override_weeks(rows: list[list]) -> dict:
    """{week serial: amount} for Carlos from one ORG Override Summary crosstab (all his campaign rows summed per week column)."""
    from automations.override_bulletin.pulls import _WK_HDR, _num_locale
    cols = {}
    hdr_row = None
    for ri, r in enumerate(rows[:6]):
        for ci, c in enumerate(r):
            m = _WK_HDR.match(str(c).strip())
            if m:
                y = int(m.group(3)); y += 2000 if y < 100 else 0
                cols[ci] = dt.date(y, int(m.group(1)), int(m.group(2))).toordinal() - EPOCH.toordinal()
                hdr_row = ri
        if cols:
            break
    out, mine, seen = {}, False, False
    for r in rows[(hdr_row or 0) + 1:]:
        name = str(r[0]).strip() if r else ""
        if name:
            mine = name.lower().split("[")[0].split("(")[0].strip() == OWNER
        if not mine:
            continue
        seen = True
        for ci, wk in cols.items():
            v = _num_locale(r[ci]) if ci < len(r) else None
            if v is not None:
                out[wk] = round(out.get(wk, 0.0) + v, 2)
    return out if seen else {}


def pull_overrides_hub(periods: list, page=None) -> list[list]:
    """[week serial, period label, amount] per (week, period) from Tableau. A week near a month edge sits in two periods; both count."""
    from automations.shared.tableau_patchright import download_crosstab_patchright
    from automations.override_bulletin.pulls import read_crosstab, _with_filter, ORG_SUMMARY_VIEW, ORG_SUMMARY_SHEET
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = []
    for n in periods:
        label = period_label(n)
        path = OUT_DIR / f"Override_Summary_P{_period_file(n)}.csv"
        try:
            download_crosstab_patchright(_with_filter(ORG_SUMMARY_VIEW, "Period", label), ORG_SUMMARY_SHEET, path, verbose=False, page=page)
            got = override_weeks(read_crosstab(path))
        except Exception as e:  # noqa: BLE001
            log(f"override summary {label}: no crosstab ({str(e)[:90]})")
            note_if_empty(n, e)
            continue
        log(f"override summary {label}: {len(got)} weeks" + (f", newest {dt.date.fromordinal(EPOCH.toordinal() + max(got))} = {got[max(got)]:,.2f}" if got else ""))
        out += [[wk, label, amt] for wk, amt in got.items()]
    return out


def write_overrides(svc, via_hub: bool, only_periods=None) -> str:
    """Upsert the weekly standard override by (week, period). First run backfills every period of the year."""
    have = svc.values().get(spreadsheetId=PNL_SHEET_ID, range=f"'{OVR_TAB}'!A2:F", valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
    have = [r for r in have if len(r) >= 4 and isinstance(r[0], (int, float))]
    if not via_hub:
        return f"override weekly: skipped (Lucy pulls it); {len(have)} rows on the tab"
    # newest first; each period is its own Tableau session (~1-4 min), so save after every one — a timeout keeps what it got
    periods = periods_around(dt.date.today(), (0, -1, 1) if have else (0, -1, -2, 1))
    if only_periods:
        periods = list(only_periods)
    today = dt.date.today().isoformat()
    keep = {(r[0], r[2]): r for r in have}
    got = 0
    def _run(page=None):
        nonlocal got
        for n in periods:
            if not_open_yet(n, {k[1] for k in keep}):
                log(f"override summary {period_label(n)}: not open yet -- skipped")
                continue
            fresh = pull_overrides_hub([n], page=page)
            if not fresh:
                continue
            got += len(fresh)
            for k in [k for k in keep if k[1] == fresh[0][1]]:   # a re-pulled period replaces its old rows — SCI moves weeks between periods
                del keep[k]
            for wk, label, amt in fresh:
                keep[(wk, label)] = [wk, wk + 6, label, amt, today, OVR_SOURCE]
            rows = sorted(keep.values(), key=lambda r: (-r[0], str(r[2])))
            svc.values().clear(spreadsheetId=PNL_SHEET_ID, range=f"'{OVR_TAB}'!A2:F2000").execute()
            svc.values().update(spreadsheetId=PNL_SHEET_ID, range=f"'{OVR_TAB}'!A1:F{len(rows) + 1}", valueInputOption="RAW",
                                body={"values": [OVR_HEADER] + rows}).execute()
    try:   # one Tableau sign-in for every period; fall back to a sign-in per period if the shared session won't open
        from automations.shared.tableau_patchright import tableau_session
        with tableau_session(headless=True, verbose=False) as pg:
            _run(pg)
    except Exception as e:  # noqa: BLE001
        log(f"shared Tableau session failed ({str(e)[:90]}); pulling period by period")
        _run(None)
    if not got:
        return "override weekly: Tableau returned nothing this run — tab left as is"
    return f"override weekly: {got} week-rows refreshed from periods {periods}; {len(keep)} on the tab"


def pull_dates_hub() -> tuple[str, str, list]:
    """Find the 'Dates to Remember <year>' sheet(s) in the Overrides ICD View workbook and return (views, sheets, blocks).
    Current year first (plus last year in Jan-Feb, see dates_years); each year tries the views Tableau lists, then
    guessed URLs. Only if no year is found at all, falls back to the security-ledger dashboard itself."""
    from automations.shared.tableau_patchright import download_crosstab_patchright, tableau_session
    from automations.recruiting_report.opt_phase import list_crosstab_sheets
    from automations.override_bulletin.pulls import read_crosstab
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / "Dates_to_Remember.csv"
    with tableau_session(headless=True, verbose=False) as pg:
        # 1) walk the workbook's own "Views" page (plain links, no API): view page -> workbook link -> /views list
        found, names = [], []
        try:
            pg.goto(VIEW, wait_until="domcontentloaded")
            pg.wait_for_timeout(12_000)
            wb_links = pg.evaluate("""() => Array.from(document.querySelectorAll('a[href*="/workbooks/"]')).map(a => a.href)""") or []
            log(f"dates: workbook links {wb_links[:5]}")
            wb = next((h for h in wb_links if "/workbooks/" in h), None)
            if wb:
                wb = wb.split("?")[0].rstrip("/")
                wb = wb[: wb.index("/workbooks/") + len("/workbooks/")] + wb[wb.index("/workbooks/") + len("/workbooks/"):].split("/")[0]
                pg.goto(wb + "/views", wait_until="domcontentloaded")
                pg.wait_for_timeout(12_000)
                for _ in range(6):   # the card list fills in progressively
                    pg.mouse.wheel(0, 2000); pg.wait_for_timeout(1500)
                links = pg.evaluate("""() => Array.from(document.querySelectorAll('a[href*="/views/"]')).map(a => [a.textContent.trim(), a.href])""") or []
                if not links:   # cards are not plain links: ask vizportal for the workbook's views, and keep the page text as a clue
                    wbid = wb.rsplit("/", 1)[1]
                    raw = pg.evaluate("""async (wbid) => {
                        const xsrf = (document.cookie.match(/XSRF-TOKEN=([^;]+)/) || [])[1] || '';
                        const body = {method: 'getViews', params: {filter: {operator: 'and', clauses: [{operator: 'eq', field: 'workbookId', value: wbid}]},
                                      order: [{field: 'name', ascending: true}], page: {startIndex: 0, maxItems: 200}}};
                        const r = await fetch('/vizportal/api/web/v1/getViews', {method: 'POST', credentials: 'include',
                                      headers: {'Content-Type': 'application/json', 'X-XSRF-TOKEN': xsrf}, body: JSON.stringify(body)});
                        return await r.text();
                    }""", wbid)
                    try:
                        _vs = json.loads(raw).get("result", {}).get("views") or []
                        log("dates: workbook views: " + " ; ".join(f"{v.get('name')}={v.get('repositoryUrl') or v.get('sheetId') or '?'}" for v in _vs))
                    except Exception:  # noqa: BLE001
                        log(f"dates: vizportal views for workbook {wbid} -> {str(raw)[:600]}")
                    try:
                        base = VIEW.split("#")[0] + "#/site/sci/views/"
                        for v in json.loads(raw).get("result", {}).get("views") or []:
                            slug = (v.get("repositoryUrl") or "").replace("/sheets/", "/")
                            links.append([v.get("name", ""), base + slug if slug else ""])
                    except Exception as e:  # noqa: BLE001
                        log(f"dates: vizportal parse failed ({str(e)[:80]})")
                    txt = pg.evaluate("() => document.body.innerText") or ""
                    log(f"dates: views page text: {' | '.join(t.strip() for t in txt.splitlines() if t.strip())[:1500]}")
                names = sorted({n for n, _ in links if n})
                log(f"dates: workbook views ({len(names)}): {names[:60]}")
                found = [(n, h.split("?")[0]) for n, h in links if n and h and "date" in n.lower()]
                log(f"dates: candidate views {found[:10]}")
        except Exception as e:  # noqa: BLE001
            log(f"dates: workbook walk failed ({str(e)[:120]})")
        def try_view(view, tag):
            try:
                sheets = list_crosstab_sheets(view, page=pg, verbose=False)
            except Exception as e:  # noqa: BLE001
                log(f"dates: {view.rsplit('/', 1)[1][:40]} -> no crosstab dialog ({str(e)[:60]})")
                return []
            log(f"dates: {view.rsplit('/', 1)[1][:40]} offers sheets {sheets}")
            blocks = []
            for sh in sheets or []:   # every sheet on the dates dashboard: 'Available for Payments', 'Credico Dates', 'Period Dates', …
                out = OUT_DIR / f"Dates_{tag}_{re.sub(r'[^A-Za-z0-9]+', '_', sh)}.csv"
                try:
                    download_crosstab_patchright(view, sh, out, verbose=False, page=pg)
                    blocks.append((f"{tag} · {sh}" if tag else sh, read_crosstab(out)))
                except Exception as e:  # noqa: BLE001
                    log(f"dates: sheet {sh!r} failed ({str(e)[:80]})")
            return blocks

        seen, views, all_blocks = set(), [], []
        for year in dates_years():
            # Tableau-listed views naming this year first, then year-less 'dates' views, then guessed URLs
            named = [h for n, h in found if str(year) in n or str(year) in h]
            plain = [h for n, h in found if not re.search(r"20\d\d", n + h)] if year == dt.date.today().year else []
            guesses = dates_views(year)
            if not year_may_exist(year, names):
                log(f"dates: Tableau has no {year} dates page yet -- not guessing at one")
                guesses = []
            for view in named + plain + guesses:
                if not view or view in seen:
                    continue
                seen.add(view)
                blocks = try_view(view, str(year))
                if blocks:
                    views.append(view); all_blocks += blocks
                    break
        if not all_blocks and VIEW not in seen:   # last resort: the sheet as a crosstab of the ledger dashboard
            all_blocks = try_view(VIEW, "")
            views = [VIEW] if all_blocks else []
        if all_blocks:
            return " + ".join(v.rsplit("/", 1)[1] for v in views), " + ".join(sh for sh, _ in all_blocks), all_blocks
    return "", "", []


def write_dates(svc) -> str:
    """One tab, one block per Tableau sheet: a title row, the crosstab rows, a blank row."""
    view, label, blocks = pull_dates_hub()
    if not blocks:
        return "dates: nothing found in Tableau — tab left as is"
    body = [["Pulled", dt.date.today().isoformat(), "View", view, "Sheets", label], []]
    for sh, rows in blocks:
        rows = [list(r) for r in rows if any(str(c).strip() for c in r)]
        body += [[f"## {sh}"]] + rows + [[]]
    svc.values().clear(spreadsheetId=PNL_SHEET_ID, range=f"'{DATES_TAB}'!A1:Z2000").execute()
    svc.values().update(spreadsheetId=PNL_SHEET_ID, range=f"'{DATES_TAB}'!A1", valueInputOption="RAW", body={"values": body}).execute()
    return f"dates: {', '.join(f'{sh} {len(r)} rows' for sh, r in blocks)} -> '{DATES_TAB}'"


def write(rows: list[list], balance: float | None, via_hub: bool = False):
    from automations.carlos_finance.tiller_sync import _svc   # Sheets client that retries 429/5xx
    svc = _svc()
    svc.values().clear(spreadsheetId=PNL_SHEET_ID, range=f"'{TAB}'!A1:J3000").execute()
    svc.values().update(spreadsheetId=PNL_SHEET_ID, range=f"'{TAB}'!A1:J{len(rows) + 1}", valueInputOption="RAW",
                        body={"values": [HEADER] + rows}).execute()
    note = [["Security balance (SFDC Total Balance)", balance if balance is not None else "", "as of", dt.date.today().isoformat()]]
    svc.values().update(spreadsheetId=PNL_SHEET_ID, range=f"'{TAB}'!L1:O1", valueInputOption="RAW", body={"values": note}).execute()
    log(write_captain_table(svc, captain_rows(OUT_DIR / "DD_Detail.csv")))
    try:
        log(update_balances(svc))
    except Exception as e:  # noqa: BLE001
        log(f"balances refresh failed (rest of the run is fine): {str(e)[:160]}")
    try:
        log(write_overrides(svc, via_hub))
    except Exception as e:  # noqa: BLE001
        log(f"override weekly failed (rest of the run is fine): {str(e)[:160]}")
    if via_hub:
        try:
            log(write_override_by_icd(svc, periods_around(dt.date.today(), (1, 0, -1))))
        except Exception as e:  # noqa: BLE001
            log(f"override by icd failed (rest of the run is fine): {str(e)[:160]}")
        try:
            log(write_dates(svc))
        except Exception as e:  # noqa: BLE001
            log(f"dates refresh failed (rest of the run is fine): {str(e)[:160]}")
        try:   # the two newest Credico months the view offers (on 11/29 it listed Jun–Oct)
            t = dt.date.today().replace(day=1)
            prev = [(t - dt.timedelta(days=1)), (t - dt.timedelta(days=1)).replace(day=1) - dt.timedelta(days=1)]
            log(write_credico(svc, [d.strftime("%b") for d in prev]))
        except Exception as e:  # noqa: BLE001
            log(f"credico refresh failed (rest of the run is fine): {str(e)[:160]}")
    return svc


def record_delivery(svc, rows: list[list]) -> int:
    """Proof for the orchestrator that the ledger landed: read the tab back and check it holds every row we
    wrote, then write today's run manifest. Without one a clean exit can't close the day's incident
    (delivery_check: 'verify is not wired, no manifest')."""
    from automations.shared.run_manifest import mark_clean, write_manifest
    on_sheet = svc.values().get(spreadsheetId=PNL_SHEET_ID, range=f"'{TAB}'!A2:J3000").execute().get("values", [])
    n = sum(1 for r in on_sheet if r and r[0] != "")
    if not rows or n != len(rows):
        note = f"'{TAB}' read-back has {n} rows (wrote {len(rows)})"
        log("NOT DELIVERED: " + note)
        write_manifest("carlos_security_ledger", failed=[TAB], kind="step", note=note)
        return 1
    mark_clean("carlos_security_ledger", kind="step")
    log(f"Delivered: '{TAB}' read-back {n} rows")
    return 0


def icd_weeks(rows: list[list]) -> list[list]:
    """[week serial, owner, office, amount] from one 'My Override Summary' crosstab (one row per downline ICD, one column per week)."""
    from automations.override_bulletin.pulls import _WK_HDR, _num_locale
    cols, hdr_row = {}, None
    for ri, r in enumerate(rows[:6]):
        for ci, c in enumerate(r):
            m = _WK_HDR.match(str(c).strip())
            if m:
                y = int(m.group(3)); y += 2000 if y < 100 else 0
                cols[ci] = dt.date(y, int(m.group(1)), int(m.group(2))).toordinal() - EPOCH.toordinal()
                hdr_row = ri
        if cols:
            break
    out = []
    for r in rows[(hdr_row or 0) + 1:]:
        name = re.sub(r"\s+", " ", str(r[0])).strip() if r else ""
        if not name or name.lower().startswith(("override grand total", "grand total", "total")):
            continue
        m = re.match(r"^(.*?)\s*\[(.*)\]\s*$", name)
        owner, office = (m.group(1), m.group(2)) if m else (name, "")
        for ci, wk in cols.items():
            v = _num_locale(r[ci]) if ci < len(r) else None
            if v:
                out.append([wk, owner.title(), office.title(), round(v, 2)])
    return out


def write_override_by_icd(svc, periods: list, sheet_id: str = PNL_SHEET_ID, out_dir: Path = OUT_DIR) -> str:
    """Upsert the signed-in owner's weekly override per downline ICD (Tableau 'MY OVERRIDE SUMMARY') keyed by (week, period, owner, office).
    sheet_id/out_dir default to Carlos (Lucy 2 = his login); raf_override_by_icd passes Raf's sheet on a Raf-login box."""
    from automations.shared.tableau_patchright import download_crosstab_patchright, tableau_session
    from automations.override_bulletin.pulls import read_crosstab, _with_filter
    out_dir.mkdir(parents=True, exist_ok=True)
    tabs = {x["properties"]["title"] for x in svc.get(spreadsheetId=sheet_id, fields="sheets.properties").execute()["sheets"]}
    if ICD_TAB not in tabs:
        svc.batchUpdate(spreadsheetId=sheet_id, body={"requests": [{"addSheet": {"properties": {"title": ICD_TAB, "gridProperties": {"rowCount": 3000, "columnCount": 30, "frozenRowCount": 1}}}}]}).execute()
    have = svc.values().get(spreadsheetId=sheet_id, range=f"'{ICD_TAB}'!A2:G", valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
    keep = {(r[0], r[2], r[3], r[4]): r for r in have if len(r) >= 6 and isinstance(r[0], (int, float))}
    today, got = dt.date.today().isoformat(), 0
    with tableau_session(headless=True, verbose=False) as pg:
        for n in periods:
            label = period_label(n)
            if not_open_yet(n, {k[1] for k in keep}):
                log(f"override by icd {label}: not open yet -- skipped")
                continue
            path = out_dir / f"Override_by_ICD_P{_period_file(n)}.csv"
            try:
                download_crosstab_patchright(_with_filter(ICD_VIEW, "Period", label), "My Override Summary", path, verbose=False, page=pg)
                rows = icd_weeks(read_crosstab(path))
            except Exception as e:  # noqa: BLE001
                log(f"override by icd {label}: no crosstab ({str(e)[:80]})")
                note_if_empty(n, e)
                continue
            for k in [k for k in keep if k[1] == label]:   # a re-pulled period replaces its old rows (SCI adjusts prior weeks)
                del keep[k]
            for wk, owner, office, amt in rows:
                keep[(wk, label, owner, office)] = [wk, wk + 6, label, owner, office, amt, today]
            got += len(rows)
            log(f"override by icd {label}: {len(rows)} rows, total {sum(r[3] for r in rows):,.2f}")
            out = sorted(keep.values(), key=lambda r: (-r[0], -r[5]))
            svc.values().clear(spreadsheetId=sheet_id, range=f"'{ICD_TAB}'!A2:G5000").execute()
            svc.values().update(spreadsheetId=sheet_id, range=f"'{ICD_TAB}'!A1:G{len(out) + 1}", valueInputOption="RAW", body={"values": [ICD_HEADER] + out}).execute()
    return f"override by icd: {got} rows refreshed from periods {periods}; {len(keep)} on the tab"


CREDICO_TAB = "Credico Overrides (Tableau)"
CREDICO_HEADER = ["Month", "ICD owner", "ICD office", "Column", "Override", "Pulled", "Source"]
CREDICO_SOURCE = "Tableau → Overrides ICD View → MY OVERRIDE SUMMARY, Select Overrides = Credico, Period = month (per Kirsten James, SCI, 11/23)"


def credico_rows(rows: list[list]) -> list[list]:
    """[owner, office, column header, amount] from a Credico 'My Override Summary' crosstab: one row per downline ICD,
    one numeric column per week/month/campaign (layout not assumed — every numeric cell is kept with its header)."""
    from automations.override_bulletin.pulls import _num_locale
    rows = [list(r) for r in rows if any(str(c).strip() for c in r)]
    # 3 header rows on the live view (11/29): 'Period / cl.Processed Week', the month, then
    # 'Period Total' + processed-week dates. The header is the last row before the first money row.
    first_data = next((i for i, r in enumerate(rows) if any(_num_locale(c) is not None for c in r[1:])), len(rows))
    hdr_i = max(0, first_data - 1)
    hdr = [str(c).strip() for c in rows[hdr_i]] if rows else []
    out = []
    for r in rows[hdr_i + 1:]:
        name = re.sub(r"\s+", " ", str(r[0])).strip() if r else ""
        if not name:
            continue
        m = re.match(r"^(.*?)\s*\[(.*)\]\s*$", name)
        owner, office = (m.group(1), m.group(2)) if m else (name, "")
        for ci in range(1, len(r)):
            v = _num_locale(r[ci])
            if v:
                out.append([owner.title(), office.title(), hdr[ci] if ci < len(hdr) else f"col{ci}", round(v, 2)])
    return out


def _pick_combo(page, want: str, tag: str) -> bool:
    """Open each dropdown on the viz until one offers `want`, then click it. URL params don't reach
    'Select Overrides' (11/29: every month came back empty), so this clicks it like a person would."""
    fr = page.frame_locator('iframe[title="Data Visualization"]')
    boxes = fr.locator(".tabComboBox")
    n = min(boxes.count(), 12)
    item_sels = (".tabMenuItemName", "[role='option']", "[role='menuitem']", ".tabComboBoxMenuItem", ".tabMenuItem")
    for i in range(n):
        try:
            cur = " ".join((boxes.nth(i).inner_text(timeout=8_000) or "").split())
        except Exception:  # noqa: BLE001
            cur = "?"
        if cur.lower() == want.lower():
            log(f"credico[{tag}] box {i} already on {want}")
            return True
        try:
            boxes.nth(i).click(timeout=15_000)
        except Exception:  # noqa: BLE001
            continue
        page.wait_for_timeout(2_500)
        for sel in item_sels:
            loc = fr.locator(sel)
            k = min(loc.count(), 200)
            if not k:
                continue
            texts = [" ".join((loc.nth(j).inner_text(timeout=3_000) or "").split()) for j in range(k)]
            log(f"credico[{tag}] box {i} ({cur!r}) {sel}: {' | '.join(t for t in texts[:25] if t)}"[:400])
            hit = [j for j, t in enumerate(texts) if t.lower() == want.lower()]
            if hit:
                loc.nth(hit[0]).click(timeout=15_000)
                page.wait_for_timeout(12_000)
                log(f"credico[{tag}] picked {want} in box {i}")
                return True
            break
        page.keyboard.press("Escape")
        page.wait_for_timeout(800)
    log(f"credico[{tag}] no dropdown offers {want!r}")
    return False


def write_credico(svc, months: list[str], sheet_id: str = PNL_SHEET_ID, out_dir: Path = OUT_DIR) -> str:
    """The signed-in owner's Credico overrides (Carlos by default; raf_override_by_icd passes Raf's sheet) per downline ICD and month → tab 'Credico Overrides (Tableau)', keyed by (month, owner, office, column)."""
    from automations.shared.tableau_patchright import download_crosstab_patchright, tableau_session
    from automations.override_bulletin.pulls import read_crosstab, _with_filter
    out_dir.mkdir(parents=True, exist_ok=True)
    tabs = {x["properties"]["title"] for x in svc.get(spreadsheetId=sheet_id, fields="sheets.properties").execute()["sheets"]}
    if CREDICO_TAB not in tabs:
        svc.batchUpdate(spreadsheetId=sheet_id, body={"requests": [{"addSheet": {"properties": {"title": CREDICO_TAB, "gridProperties": {"rowCount": 2000, "columnCount": 12, "frozenRowCount": 1}}}}]}).execute()
    have = svc.values().get(spreadsheetId=sheet_id, range=f"'{CREDICO_TAB}'!A2:G", valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
    keep = {(r[0], r[1], r[2], r[3]): r for r in have if len(r) >= 5}
    today, got = dt.date.today().isoformat(), 0
    with tableau_session(headless=True, verbose=False) as pg:
        for mon in months:
            path = out_dir / f"Credico_{mon}.csv"
            def hook(page, _viz=None, mon=mon):
                if not _pick_combo(page, "Credico", mon):
                    raise RuntimeError("no 'Credico' choice on the view")
                if not _pick_combo(page, mon, mon):
                    raise RuntimeError(f"no '{mon}' period after picking Credico")
            try:
                download_crosstab_patchright(ICD_VIEW, "My Override Summary", path, verbose=False, page=pg, pre_export=hook)
                raw = read_crosstab(path)
            except Exception as e:  # noqa: BLE001
                log(f"credico {mon}: no crosstab ({str(e)[:80]}) — an empty month looks like this too")
                continue
            for r in raw[:5]:
                log(f"credico {mon} raw: {[str(c)[:30] for c in r[:10]]}")
            rows = credico_rows(raw)
            for k in [k for k in keep if k[0] == mon]:
                del keep[k]
            for owner, office, colname, amt in rows:
                keep[(mon, owner, office, colname)] = [mon, owner, office, colname, amt, today, CREDICO_SOURCE]
            got += len(rows)
            log(f"credico {mon}: {len(rows)} cells; " + "; ".join(f"{o} {c} {a:,.2f}" for o, _, c, a in rows[:12]))
            out = sorted(keep.values(), key=lambda r: (str(r[0]), str(r[1]), str(r[3])))
            svc.values().clear(spreadsheetId=sheet_id, range=f"'{CREDICO_TAB}'!A2:G2000").execute()
            svc.values().update(spreadsheetId=sheet_id, range=f"'{CREDICO_TAB}'!A1:G{len(out) + 1}", valueInputOption="RAW", body={"values": [CREDICO_HEADER] + out}).execute()
    return f"credico: {got} cells from months {months}; {len(keep)} on the tab"


def probe_override_detail(svc, period: int) -> str:
    """Discovery pull: every 'OVERRIDE' view of the Overrides ICD View workbook for one period, each crosstab sheet
    dumped raw (capped) onto tab 'Override Detail (probe)' so the per-ICD layout can be read before building on it."""
    from automations.shared.tableau_patchright import download_crosstab_patchright, tableau_session
    from automations.recruiting_report.opt_phase import list_crosstab_sheets
    from automations.override_bulletin.pulls import read_crosstab, _with_filter
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tab = "Override Detail (probe)"
    label = f"Period {dt.date.today().year}-{period}"
    base = VIEW.rsplit("/", 1)[0] + "/"
    body = [["Pulled", dt.date.today().isoformat(), "Period filter", label], []]
    with tableau_session(headless=True, verbose=False) as pg:
        names = []
        try:
            pg.goto(VIEW, wait_until="domcontentloaded")
            pg.wait_for_timeout(10_000)
            raw = pg.evaluate("""async (wbid) => {
                const xsrf = (document.cookie.match(/XSRF-TOKEN=([^;]+)/) || [])[1] || '';
                const body = {method: 'getViews', params: {filter: {operator: 'and', clauses: [{operator: 'eq', field: 'workbookId', value: wbid}]},
                              order: [{field: 'name', ascending: true}], page: {startIndex: 0, maxItems: 200}}};
                const r = await fetch('/vizportal/api/web/v1/getViews', {method: 'POST', credentials: 'include',
                              headers: {'Content-Type': 'application/json', 'X-XSRF-TOKEN': xsrf}, body: JSON.stringify(body)});
                return await r.text();
            }""", "936712")
            names = [v.get("name", "") for v in (json.loads(raw).get("result", {}).get("views") or [])]
        except Exception as e:  # noqa: BLE001
            log(f"detail: view list failed ({str(e)[:100]})")
        body += [["## workbook views"]] + [[n] for n in names] + [[]]
        for i in range(0, len(names), 3):
            log("detail: views " + " | ".join(names[i:i + 3]))
        targets = [n for n in names if "OVERRIDE" in n.upper()] or ["MY OVERRIDE DETAILED SUMMARY", "ORG OVERRIDE SUMMARY"]
        for name in targets:
            slug = re.sub(r"\s+", "", name)
            view = _with_filter(base + slug, "Period", label)
            try:
                sheets = list_crosstab_sheets(view, page=pg, verbose=False)
            except Exception as e:  # noqa: BLE001
                log(f"detail: {slug[:34]} no crosstab ({str(e)[:50]})")
                body += [[f"## {name}", "no crosstab dialog"], []]
                continue
            log(f"detail: {slug[:34]} sheets {sheets}"[:190])
            for sh in sheets[:6]:
                out = OUT_DIR / f"Detail_{re.sub(r'[^A-Za-z0-9]+', '_', slug + '_' + sh)}.csv"
                try:
                    download_crosstab_patchright(view, sh, out, verbose=False, page=pg)
                    rows = [list(r) for r in read_crosstab(out) if any(str(c).strip() for c in r)]
                except Exception as e:  # noqa: BLE001
                    log(f"detail: {slug[:24]}/{sh[:24]} failed ({str(e)[:50]})")
                    body += [[f"## {name} / {sh}", "download failed"], []]
                    continue
                mine = sum(1 for r in rows if OWNER in " ".join(map(str, r)).lower())
                log(f"detail: {slug[:24]}/{sh[:24]} {len(rows)} rows, {mine} mention owner")
                body += [[f"## {name} / {sh}", f"{len(rows)} rows", f"{mine} rows mention owner"]] + [r[:40] for r in rows[:4000]] + [[]]
    tabs = {x["properties"]["title"] for x in svc.get(spreadsheetId=PNL_SHEET_ID, fields="sheets.properties").execute()["sheets"]}
    if tab not in tabs:
        svc.batchUpdate(spreadsheetId=PNL_SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": tab, "gridProperties": {"rowCount": max(1000, len(body) + 50), "columnCount": 42}}}}]}).execute()
    else:
        sid = next(x["properties"] for x in svc.get(spreadsheetId=PNL_SHEET_ID, fields="sheets.properties").execute()["sheets"] if x["properties"]["title"] == tab)
        if sid["gridProperties"]["rowCount"] < len(body) + 10:
            svc.batchUpdate(spreadsheetId=PNL_SHEET_ID, body={"requests": [{"appendDimension": {"sheetId": sid["sheetId"], "dimension": "ROWS", "length": len(body) + 50 - sid["gridProperties"]["rowCount"]}}]}).execute()
        svc.values().clear(spreadsheetId=PNL_SHEET_ID, range=f"'{tab}'!A1:AP60000").execute()
    for i in range(0, len(body), 2000):
        svc.values().update(spreadsheetId=PNL_SHEET_ID, range=f"'{tab}'!A{i + 1}", valueInputOption="RAW", body={"values": body[i:i + 2000]}).execute()
    return f"detail: {len(body)} lines written to '{tab}'"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--from-files", action="store_true", help="skip Tableau; reuse the last downloaded CSVs")
    import getpass
    default_via = os.environ.get("CARLOS_TABLEAU_VIA") or ("hub" if getpass.getuser().lower().startswith("lucy") else "chrome")
    ap.add_argument("--dates-only", action="store_true", help="only refresh the Dates to Remember tab (Lucy / hub session)")
    ap.add_argument("--weekly-periods", default="", metavar="1,2,…", help="only refresh the Override Weekly tab for these periods (hub session)")
    ap.add_argument("--icd-periods", default="", metavar="1,2,…", help="only refresh the Override by ICD tab for these periods (hub session)")
    ap.add_argument("--detail-probe", type=int, default=0, metavar="PERIOD", help="dump every OVERRIDE view of the workbook for one period onto a probe tab")
    ap.add_argument("--via", choices=["chrome", "hub"], default=default_via, help="chrome = copy Carlos's Chrome Tableau session (his Mac); hub = the Hub's shared Tableau session (Lucy)")
    ap.add_argument("--credico-months", default="", metavar="Jul,Aug,…", help="pull Credico overrides per ICD for these months (hub session)")
    args = ap.parse_args(argv)
    log(f"tableau via: {args.via}")
    if args.credico_months:
        from automations.carlos_finance.tiller_sync import _svc
        log(write_credico(_svc(), [x.strip() for x in args.credico_months.split(",") if x.strip()]))
        return 0
    if args.weekly_periods:
        from automations.carlos_finance.tiller_sync import _svc
        log(write_overrides(_svc(), True, [int(x) for x in args.weekly_periods.split(",") if x.strip()]))
        return 0
    if args.icd_periods:
        from automations.carlos_finance.tiller_sync import _svc
        log(write_override_by_icd(_svc(), [int(x) for x in args.icd_periods.split(",") if x.strip()]))
        return 0
    if args.detail_probe:
        from automations.carlos_finance.tiller_sync import _svc
        log(probe_override_detail(_svc(), args.detail_probe))
        return 0
    if args.dates_only:
        from automations.carlos_finance.tiller_sync import _svc
        svc = _svc()
        tabs = {sh["properties"]["title"] for sh in svc.get(spreadsheetId=PNL_SHEET_ID, fields="sheets.properties").execute()["sheets"]}
        if DATES_TAB not in tabs:
            svc.batchUpdate(spreadsheetId=PNL_SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": DATES_TAB}}}]}).execute()
        log(write_dates(svc))
        return 0
    if args.from_files:
        from automations.override_bulletin.pulls import read_crosstab
        rows = read_crosstab(OUT_DIR / "Transaction_Details.csv")
        hdr = rows[0]; ix = {h: i for i, h in enumerate(hdr)}
        raw = [hdr] + [r for r in rows[1:] if OWNER in str(r[ix["ICD Owner Name and OFFICE NAME"]]).lower() and r[ix["Date"]] != "Total"]
        balance = None
        for r in read_crosstab(OUT_DIR / "SFDC_Total_Balance.csv")[1:]:
            if len(r) > 2 and OWNER in str(r[1]).lower():
                balance = money(r[2])
    else:
        raw, balance = pull_hub() if args.via == "hub" else pull()
    rows = to_rows(raw)
    log(f"{len(rows)} Carlos ledger rows; newest {rows[0][1][:50] if rows else '-'}; balance {balance}")
    if args.dry_run:
        for c in captain_rows(OUT_DIR / "DD_Detail.csv"): log(f"  captain: DD week {dt.date.fromordinal(EPOCH.toordinal()+c[0])} bonus {c[1]:,.2f} grand {c[2]:,.2f}")
        for r in rows[:5]:
            log(f"  {r[1][:50]:50s} {r[2]:22s} {r[4]:>12,.2f}")
        return 0
    if not rows:
        # Never clear the tab for an empty pull — Carlos always has ledger history, so 0 rows is a failed pull.
        log("NOT DELIVERED: Tableau returned 0 Carlos rows — tab left as is")
        from automations.shared.run_manifest import write_manifest
        write_manifest("carlos_security_ledger", failed=[TAB], kind="step", note="Tableau returned 0 Carlos ledger rows; tab left as is")
        return 1
    svc = write(rows, balance, via_hub=(args.via == "hub" and not args.from_files))
    log(f"wrote '{TAB}' ({len(rows)} rows) + balance")
    return record_delivery(svc, rows)


if __name__ == "__main__":
    sys.exit(main())
