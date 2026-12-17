"""One office's cancelled + disconnected orders, one row each, on a sheet that
other people can be given access to — with a Feedback column for the team.

WHY (Raf, Slack 2026-12-17, Megan said yes): "can we add all the cancelled
orders to this spreadsheet please? Maria is helping with metrics and she needs
the orders in a spreadsheet and we need to track the feedback", then "can we
get disconnects on the new spreadsheet as well". Sahil's office only.

HOW
  * Daily: the office's own metrics run (canceled_orders / disconnects,
    single-owner mode) already pulls these orders for its Slack board. Right
    before posting it calls write(), which adds every order of the 30-day
    window that isn't on the tab yet, newest at the top (the same writer and
    the same dedup as Raf's own tabs: Customer Name + SPM # for cancels,
    Customer Name + Account BAN for disconnects).
  * Feedback is never written by code: a new row has it blank, and an old row
    is never touched, so whatever Maria types stays.
  * write() never fails the metrics run. A re-run would post the Slack board
    twice, and the next day's 30-day window adds anything a bad day missed.

BACKFILL (all past orders, run on a Lucy — Tableau, never Megan's Mac):
    python -m automations.shared.owner_order_tabs --owner "Sahil Multani" --since 2025-10-01
It pulls the Order Log in 60-day Order-Date chunks (the size the daily run
already pulls), so one download serves both tabs. Safe to repeat: rows already
on a tab are skipped. Then --carry-feedback copies the feedback the team
already typed on Raf's "Starr Capi + Sahil" tabs (no Tableau, runs anywhere).
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List
from zoneinfo import ZoneInfo

from automations.shared.tab_mirror import SAHIL_SHARED

TZ = ZoneInfo("America/Chicago")
FEEDBACK = "Feedback"

# Column order of a NEW tab, in each writer's own field names (fill.py maps by
# header label, so a person can reorder or add columns later).
COLUMNS = {
    "cancels": ["Rep", "Customer Name", "Package", "SPM #", "Order Date",
                "Install Date", "Status Date", "Customer Phone",
                "Days to Appointment", "DTR Status", "Tech Install", FEEDBACK],
    "disconnects": ["Rep", "Customer Name", "Package", "SPM Number",
                    "Account BAN", "Order Date", "Install Date", "Status Date",
                    "Customer Phone", "Product Type", "DTR Status",
                    "Eligibility Reason", "Auto Bill Pay", "Tech Install",
                    FEEDBACK],
}
KINDS = tuple(COLUMNS)


@dataclass(frozen=True)
class OrderSheet:
    sheet: str
    cancels: str
    disconnects: str

    def tab(self, kind: str) -> str:
        return getattr(self, kind)


# Owner (as Tableau spells it, any case) -> where their orders go.
OFFICES: Dict[str, OrderSheet] = {
    "sahil multani": OrderSheet(SAHIL_SHARED,
                                cancels="Sahil's Office - Cancelled Orders",
                                disconnects="Sahil's Office - Disconnects"),
}

# Raf's "AT&T Fiber Metrics Report" tabs that already hold this owner's orders
# and the feedback typed on them — read once by --carry-feedback.
RAF_ORDERS_SHEET = "1Xddk29xvB3LYp24KndVbijgTngUVSAuQ-r5tjh7uqO8"
OLD_TABS = {"cancels": "Starr Capi + Sahil- Cancels Ongoing",
            "disconnects": "Starr Capi + Sahil - New Internet Disconnects"}


def office_for(owner: str):
    return OFFICES.get((owner or "").strip().lower())


def _fill(kind: str):
    if kind == "cancels":
        from automations.canceled_orders import fill
    else:
        from automations.disconnects import fill
    return fill


def _key_cols(kind: str):
    return (("Customer Name", "SPM #") if kind == "cancels"
            else ("Customer Name", "Account BAN"))


def _date(s: str, year_hint: int | None = None):
    s = (s or "").strip()
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    if year_hint:                       # 'M/D' with no year
        try:
            return dt.datetime.strptime(f"{s}/{year_hint}", "%m/%d/%Y").date()
        except ValueError:
            pass
    return None


def newest_first(rows: List[dict]) -> List[dict]:
    """Status Date (the cancel / disconnect day) newest first; undated last."""
    def key(r):
        od = _date(r.get("Order Date", ""))
        d = _date(r.get("Status Date", ""), od.year if od else None)
        if d and od and d < od:         # 'M/D' that crossed New Year
            d = d.replace(year=d.year + 1)
        return d or dt.date.min
    return sorted(rows, key=key, reverse=True)


def _ensure_tab(book, title: str, kind: str, *, dry_run: bool, logfn) -> bool:
    """True if the tab exists (or was just made). A new tab gets the header,
    bold + frozen, and a wide Feedback column."""
    from automations.recruiting_report.fill import _retry
    meta = _retry(book.fetch_sheet_metadata,
                  {"fields": "sheets.properties(sheetId,title)"})
    if any(s["properties"]["title"] == title for s in meta.get("sheets", [])):
        return True
    cols = COLUMNS[kind]
    if dry_run:
        logfn(f"  orders (dry-run): would create tab {title!r}")
        return False
    ws = _retry(book.add_worksheet, title=title, rows=1000, cols=len(cols))
    _retry(ws.update, [cols], "A1", value_input_option="RAW")
    fb = cols.index(FEEDBACK)
    _retry(book.batch_update, {"requests": [
        {"repeatCell": {"range": {"sheetId": ws.id, "startRowIndex": 0,
                                  "endRowIndex": 1},
                        "cell": {"userEnteredFormat": {"textFormat": {"bold": True}}},
                        "fields": "userEnteredFormat.textFormat.bold"}},
        {"updateSheetProperties": {"properties": {
            "sheetId": ws.id, "gridProperties": {"frozenRowCount": 1}},
            "fields": "gridProperties.frozenRowCount"}},
        {"updateDimensionProperties": {"range": {
            "sheetId": ws.id, "dimension": "COLUMNS",
            "startIndex": fb, "endIndex": fb + 1},
            "properties": {"pixelSize": 320}, "fields": "pixelSize"}},
    ]})
    logfn(f"  orders: created tab {title!r}")
    return True


def write(kind: str, owner: str, rows: List[dict], *, dry_run: bool = False,
          logfn: Callable = print) -> bool:
    """Add the orders not on the owner's tab yet, newest at the top.

    No-op (True) for an owner with no order sheet. NEVER raises: returns False
    and prints a ⚠ line on trouble, so the caller's Slack post still happens.
    """
    office = office_for(owner)
    if office is None:
        return True
    tab = office.tab(kind)
    try:
        from automations.recruiting_report.fill import open_by_key
        book = open_by_key(office.sheet)
        if not _ensure_tab(book, tab, kind, dry_run=dry_run, logfn=logfn):
            logfn(f"  orders (dry-run): would add {len(rows)} row(s) to {tab!r}")
            return True
        # copies: the disconnects writer adds a key to each dict it writes
        res = _fill(kind).insert_new_rows_at_top(
            book, tab, newest_first([dict(r) for r in rows]), dry_run=dry_run)
        logfn(f"  orders: {tab!r} — {res.get('new_count', 0)} new, "
              f"{res.get('skipped_already_in_sheet', 0)} already there"
              + (" (dry-run)" if dry_run else ""))
        return True
    except Exception as e:  # noqa: BLE001 — never cost the office its Slack post
        logfn(f"  ⚠ orders: could not update {tab!r} — {type(e).__name__}: "
              f"{str(e).splitlines()[0][:200] if str(e) else ''}. Tomorrow's "
              f"run adds anything missing from the last 30 days.")
        return False


# ------------------------------------------------------------------ backfill
def _chunks(since: dt.date, end: dt.date, days: int = 60):
    start = since
    while start <= end:
        stop = min(start + dt.timedelta(days=days - 1), end)
        yield start, stop
        start = stop + dt.timedelta(days=1)


def _sort_newest_first(book, title: str, logfn) -> None:
    """Re-sort a tab by Status Date, newest first. Whole rows move, so typed
    Feedback stays with its order. Only after a backfill: a backfill of OLD
    orders is inserted at the top like any new row."""
    from automations.recruiting_report.fill import _retry
    ws = book.worksheet(title)
    header = [h.strip() for h in _retry(ws.row_values, 1)]
    col = header.index("Status Date")
    _retry(book.batch_update, {"requests": [{"sortRange": {
        "range": {"sheetId": ws.id, "startRowIndex": 1,
                  "startColumnIndex": 0, "endColumnIndex": len(header)},
        "sortSpecs": [{"dimensionIndex": col, "sortOrder": "DESCENDING"}]}}]})
    logfn(f"  {title!r}: sorted newest first")


def backfill(owner: str, since: dt.date, end: dt.date, *, dry_run: bool,
             order_until: dt.date | None = None,
             logfn: Callable = print) -> int:
    """Orders placed `since` → `order_until` (default `end`) whose cancel /
    disconnect day is `since` → `end`."""
    from automations.canceled_orders import pull as cpull
    from automations.disconnects import pull as dpull
    if office_for(owner) is None:
        logfn(f"No order sheet set up for {owner!r} (OFFICES in this file).")
        return 1
    got = {k: [] for k in KINDS}
    failed = []
    for a, b in _chunks(since, min(order_until or end, end)):
        csv = Path(tempfile.gettempdir()) / f"owner_orders_{a}_{b}.csv"
        try:
            # same ALLREPS view + worksheet as dpull: one download, both lists
            cpull.fetch_crosstab(a, b, out_path=csv)
            c = cpull.parse_and_filter(csv, {owner}, status_window=(since, end))
            d = dpull.parse_and_filter(csv, {owner}, status_window=(since, end))
        except Exception as e:  # noqa: BLE001 — keep the other chunks
            logfn(f"  ⚠ Order Date {a} → {b}: FAILED — {type(e).__name__}: "
                  f"{str(e).splitlines()[0][:160] if str(e) else ''}")
            failed.append(f"{a}→{b}")
            continue
        got["cancels"] += c
        got["disconnects"] += d
        logfn(f"  Order Date {a} → {b}: {len(c)} cancelled, {len(d)} disconnected")
    ok = all(write(k, owner, got[k], dry_run=dry_run, logfn=logfn) for k in KINDS)
    if ok and not dry_run:
        from automations.recruiting_report.fill import open_by_key
        office = office_for(owner)
        book = open_by_key(office.sheet)
        for k in KINDS:
            try:
                _sort_newest_first(book, office.tab(k), logfn)
            except Exception as e:  # noqa: BLE001 — rows are in; order is cosmetic
                logfn(f"  ⚠ could not sort {office.tab(k)!r}: {e}")
    if failed or not ok:
        logfn(f"=== INCOMPLETE — failed chunks: {failed or 'none'}; "
              f"re-run the same command (rows already there are skipped) ===")
        return 1
    logfn("=== done ===")
    return 0


def carry_feedback(owner: str, *, dry_run: bool, logfn: Callable = print) -> int:
    """Copy feedback already typed on Raf's tabs onto the matching rows (same
    customer + SPM # / Account BAN). Only fills a BLANK Feedback cell."""
    from automations.recruiting_report.fill import open_by_key, _retry
    office = office_for(owner)
    old_book = open_by_key(RAF_ORDERS_SHEET)
    new_book = open_by_key(office.sheet)
    for kind in KINDS:
        f = _fill(kind)
        k1, k2 = _key_cols(kind)

        def keyed(grid):
            h = grid[0]
            i, j = f._find_col(h, k1), f._find_col(h, k2)
            fb = next(n for n, x in enumerate(h) if x.strip().lower() == "feedback")
            return i, j, fb

        old = _retry(old_book.worksheet(OLD_TABS[kind]).get_all_values)
        i, j, fb = keyed(old)
        said = {}
        for r in old[1:]:
            if len(r) > fb and r[fb].strip():
                said[(r[i].strip().lower(), r[j].strip().lower())] = r[fb].strip()
        ws = new_book.worksheet(office.tab(kind))
        new = _retry(ws.get_all_values)
        i, j, fb = keyed(new)
        cells = []
        for n, r in enumerate(new[1:], start=2):
            k = (r[i].strip().lower(), r[j].strip().lower())
            if k in said and not (len(r) > fb and r[fb].strip()):
                cells.append({"range": f"{_col(fb)}{n}", "values": [[said[k]]]})
        logfn(f"  {office.tab(kind)!r}: {len(cells)} feedback note(s) carried "
              f"over from {OLD_TABS[kind]!r}" + (" (dry-run)" if dry_run else ""))
        if cells and not dry_run:
            _retry(ws.batch_update, cells, value_input_option="RAW")
    return 0


def _col(i: int) -> str:
    from gspread.utils import rowcol_to_a1
    return rowcol_to_a1(1, i + 1)[:-1]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="owner_order_tabs",
                                 description=__doc__.splitlines()[0])
    ap.add_argument("--owner", required=True, help='e.g. "Sahil Multani"')
    ap.add_argument("--since", help="backfill: first Order Date (YYYY-MM-DD)")
    ap.add_argument("--order-until", help="backfill: last Order Date to pull "
                    "(default yesterday) — to add an older stretch only")
    ap.add_argument("--carry-feedback", action="store_true",
                    help="copy the feedback already typed on Raf's tabs")
    ap.add_argument("--dry-run", action="store_true", help="write nothing")
    args = ap.parse_args(argv)
    if office_for(args.owner) is None:
        print(f"No order sheet set up for {args.owner!r}.")
        return 1
    rc = 0
    if args.since:
        end = dt.datetime.now(TZ).date() - dt.timedelta(days=1)
        until = (dt.date.fromisoformat(args.order_until)
                 if args.order_until else None)
        rc = backfill(args.owner, dt.date.fromisoformat(args.since), end,
                      dry_run=args.dry_run, order_until=until)
    if args.carry_feedback:
        rc = carry_feedback(args.owner, dry_run=args.dry_run) or rc
    if not (args.since or args.carry_feedback):
        print("Nothing to do: pass --since and/or --carry-feedback.")
        return 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
