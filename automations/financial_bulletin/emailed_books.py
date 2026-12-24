"""The financial books Jordan Sanchez Masters emails (one xlsx per owner, every
Tuesday), read straight from the mail in the bulletin's shape.

Starr's org is only there: Double Entry doesn't have it, and the Financial
Report skips her tabs on purpose (financial_report.fill._SKIP_FINANCIAL). This
writes to no sheet.

Each file restates every month so far, one sheet per month, and pre-fills the
weeks still to come (balances carried forward, zeros elsewhere), so nothing
after the last Saturday before the mail is read.

  Money saved          = NET CASH POSITION (bank + head office - credit cards),
                         which is what Double Entry's Total Funds counts. The
                         bank balance alone read $16.9k for an office at $416k
  Owners pay           = OWNER PAYROLL
  Withdrawal/dividend  = OWNER'S DRAW/ATM + DISTRIBUTIONS
  Operating %          = GROSS MARGIN %
  Indeed spend         = ADS (the books have no line for Indeed alone)
"""
from __future__ import annotations

import datetime as dt
import re
import tempfile
from typing import Dict, List

from automations.financial_bulletin import run as FB

SENDER = "jsanchezmasters@gmail.com"
_FIRST = {"Total Funds Available": ["NET CASH POSITION"],
          "Owners Payroll": ["OWNER PAYROLL"],
          "Operating %": ["GROSS MARGIN %"],
          "Indeed": ["ADS"]}
_DRAW = ["OWNER'S DRAW/ATM", "DISTRIBUTIONS"]


def _label(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).replace("’", "'").strip().upper()


def last_closed(sent: dt.date) -> dt.date:
    """The Saturday before the day the book was mailed."""
    return sent - dt.timedelta(days=(sent.weekday() - 5) % 7 or 7)


def read_book(wb, closed: dt.date):
    """(owner name, {metric label: {tab week: value}}) of one workbook."""
    owner, out = "", {}
    for ws in wb.worksheets:
        if "TEMPLATE" in ws.title.upper():
            continue
        rows, weeks = {}, {}
        for row in ws.iter_rows(values_only=True):
            lab = _label(row[0] if row else "")
            if lab == "OWNER NAME:" and not owner:
                owner = next((str(c).strip() for c in row[1:] if c), "")
            elif lab in ("WEEK ENDING", "DATE") and not weeks:
                weeks = {i: c.date() for i, c in enumerate(row)
                         if isinstance(c, dt.datetime) and c.date() <= closed}
            elif lab:
                rows.setdefault(lab, row)
        for i, end in weeks.items():
            wk = end + FB._BOOK_TO_COLUMN

            def num(lab):
                r = rows.get(lab)
                v = r[i] if r is not None and i < len(r) else None
                return float(v) if isinstance(v, (int, float)) else None

            for metric, labs in _FIRST.items():
                v = next((x for x in map(num, labs) if x is not None), None)
                if metric == "Operating %":
                    v = v * 100 if v else None   # a 0 is a week with no revenue
                if v is not None:
                    out.setdefault(metric, {})[wk] = v
            draw = [x for x in map(num, _DRAW) if x is not None]
            if draw:
                out.setdefault("Owners Withdrawal", {})[wk] = sum(draw)
    return owner, out


def read_owners(names: List[str], since_days: int = 60) -> Dict[str, dict]:
    """{owner: series} for `names`, each from their newest emailed book. A name
    with no book in the window is left out."""
    import openpyxl
    from automations.shared import email_ingest
    got: Dict[str, dict] = {}
    with tempfile.TemporaryDirectory() as tmp:
        files = email_ingest.fetch_all(SENDER, ["*financial report*.xlsx"], tmp,
                                       since_days=since_days, verbose=False,
                                       unique_by_message=True)
        for path in sorted(files, key=lambda p: p.name, reverse=True):   # newest first
            m = re.match(r"(\d{4})-(\d\d)-(\d\d)", path.name)
            if not m:
                continue
            wb = openpyxl.load_workbook(path, data_only=True)
            owner, series = read_book(wb, last_closed(dt.date(*map(int, m.groups()))))
            wb.close()
            name = next((n for n in names if n.lower() == owner.lower()), None)
            if name and name not in got and series:
                got[name] = series
    return got
