"""Credico (Spectrum / Charter) Commissions file -> the %-payout workbook.

Maud's Loom 2026-12-02: the ATT DD comes from Tableau (Tuesday night); the
Spectrum side comes from Credico ARC (arc.credico.com -> Sales Management ->
Fee Reports -> <Saturday> -> Alphalete Marketing -> "<Saturday>~Alphalete
Marketing~Commissions.xlsx"), posted Wednesday 1-4pm CT. The report whose
Saturday is the RH sheet's Sunday + 6 days goes on that sheet (RH 11.29.26 <-
2026-12-05). Its "CommissionDetail" tab is what we use: kept untouched on the
"Raw Spectrum" tab, and turned into Edited lines with the SAME rules as ATT.

Edited columns from CommissionDetail:
  Rep Full Name   AgentName ("Brogdon, Lance" -> "Lance Brogdon", then matched
                  to the board / ATT spelling)
  Sale Date       SignedDate          Activation Date  ApprDate
  Product         "Spectrum <ProductName>" for the base ISOFee line
                  ("Spectrum 1 Gig", "Spectrum Mobile Unlimited Plan ..."),
                  "Spectrum <CommissionItem>" for bonus lines ("Spectrum PIA
                  Bonus", "Spectrum Kicker Incentive") and office lines
  Description     CommissionItem      Tier             Factor1 (PIA value)
  Description Detail  Detail          Order Type       ProductCategory
  Customer Name   CustomerName        Total $ to ICD   TransAmt
Lines with no agent (wire fee, tablet installments, shipping) are no-rep
lines, like ATT's. Only the base internet line (ISOFee, Internet) counts as
new internet for the Sunday 85% rule — the bonus lines don't, same as ATT's
Kickstart Bonus.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Dict, List, Tuple

DETAIL_TAB = "CommissionDetail"
PRODUCT_PREFIX = "Spectrum "
SOURCE = "Spectrum"
BASE_ITEM = "ISOFee"


def _md(v) -> str:
    if isinstance(v, (dt.datetime, dt.date)):
        return f"{v.month}/{v.day}/{v.year}"
    return "" if v is None else str(v)


def flip(name) -> str:
    """'Brogdon, Lance' -> 'Lance Brogdon'."""
    s = str(name or "").strip()
    if "," in s:
        last, first = s.split(",", 1)
        s = f"{first.strip()} {last.strip()}"
    return " ".join(s.split())


def read(path) -> Tuple[List[str], List[list]]:
    """(header, rows) of the CommissionDetail tab — dates as m/d/yyyy text,
    blanks as ''. The tab's title row ('Commission Details') is skipped."""
    from openpyxl import load_workbook
    wb = load_workbook(Path(path), read_only=True, data_only=True)
    if DETAIL_TAB not in wb.sheetnames:
        raise RuntimeError(f"{Path(path).name}: no {DETAIL_TAB!r} tab")
    rows = list(wb[DETAIL_TAB].iter_rows(values_only=True))
    hi = next(i for i, r in enumerate(rows) if r and "AgentName" in r)
    head = [str(h).strip() for h in rows[hi] if h is not None]
    out = []
    for r in rows[hi + 1:]:
        if not r or not any(v not in (None, "") for v in r):
            continue
        out.append([_md(v) if not isinstance(v, (int, float)) else v
                    for v in list(r)[:len(head)]])
    return head, out


def week_saturday(rows, head) -> dt.date:
    """The report's Saturday from CommissionWeek ('840: Nov 29 - Dec 5 2026')."""
    ix = head.index("CommissionWeek")
    for r in rows:
        m = re.search(r"-\s*([A-Za-z]{3})\s+(\d+)\s+(\d{4})", str(r[ix]))
        if m:
            return dt.datetime.strptime(" ".join(m.groups()), "%b %d %Y").date()
    raise RuntimeError("no CommissionWeek in the Credico file")


def _account(ext) -> str:
    """ExternalID '8260130043175747M~2026~1116' -> '8260130043175747': a
    mobile line's account is the internet sale's with an M on the end."""
    return str(ext or "").split("~", 1)[0].strip().rstrip("Mm")


def customer_names(path) -> Dict[str, str]:
    """{account: customer name} from every tab of the file that has
    ExternalID + CustomerName (or CustomerFirstName/LastName)."""
    from openpyxl import load_workbook
    wb = load_workbook(Path(path), read_only=True, data_only=True)
    out = {}
    for ws in wb.worksheets:
        rows = list(ws.iter_rows(values_only=True))
        hi = next((i for i, r in enumerate(rows[:5]) if r and "ExternalID" in r), None)
        if hi is None:
            continue
        ix = {str(h).strip(): i for i, h in enumerate(rows[hi]) if h is not None}
        for r in rows[hi + 1:]:
            r = list(r) + [None] * len(ix)
            name = str(r[ix["CustomerName"]] or "").strip() if "CustomerName" in ix else " ".join(
                str(r[ix[k]] or "").strip() for k in ("CustomerFirstName", "CustomerLastName")
                if k in ix).strip()
            acct = _account(r[ix["ExternalID"]])
            if acct and name:
                out.setdefault(acct, name)
    return out


def records(head, rows, names=None) -> List[dict]:
    """Edited records (same keys as the ATT ones) for every CommissionDetail row.
    `names` (customer_names) fills a blank CustomerName — Spectrum Mobile
    lines come with none (Maud 2026-12-02: show the cx name)."""
    ix = {h: i for i, h in enumerate(head)}
    names = names or {}

    def g(r, k):
        v = r[ix[k]] if k in ix and ix[k] < len(r) else ""
        return "" if v is None else v

    out = []
    for r in rows:
        item = str(g(r, "CommissionItem")).strip()
        cat = str(g(r, "ProductCategory")).strip()
        prod = str(g(r, "ProductName")).strip()
        base = item == BASE_ITEM and bool(prod)
        try:
            amt = round(float(g(r, "TransAmt") or 0), 2)
        except (TypeError, ValueError):
            amt = 0.0
        out.append({
            "Rep Full Name": flip(g(r, "AgentName")),
            "Sale Date": str(g(r, "SignedDate")),
            "Activation Date": str(g(r, "ApprDate")),
            "Product": PRODUCT_PREFIX + (prod if base else item),
            "Description": item,
            "Tier": str(g(r, "Factor1")).strip(),
            "Description Detail": str(g(r, "Detail")).strip(),
            "Order Type": cat,
            "Customer Name": (str(g(r, "CustomerName")).strip()
                              or names.get(_account(g(r, "ExternalID")), "")),
            "Total $ to ICD": amt,
            # one per line (like ATT's SPE number): app + line
            "_spe": f"{g(r, 'AppID')}-{g(r, 'AppItemNum')}" if g(r, "AppID") != "" else "",
            "_ctype": "Base" if base else "Bonus",
            "_src": SOURCE,
            "_new_internet": base and cat.lower() == "internet",
            "_acct": _account(g(r, "ExternalID")),
        })
    return out
