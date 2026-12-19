"""Find one phone number (or order number) in the B2B order log, any dates.

Deposit lines carry no phone number, only the customer's name. The B2B order
log does (spe.TN, one per line sold), and Tableau still serves old dates, so
this pulls the log a month at a time, newest first, and prints only the rows
that hold the number.

READ-ONLY: downloads crosstabs, posts nothing, writes one diag tab.

    rerun att_order_log_find --number <digits> --from 2025-12-01 --to 2026-06-07
    python -m automations.att_order_log.find_number --number <digits> --from-file X
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
from pathlib import Path
from typing import List, Tuple

CHUNK_DAYS = 31
# What identifies the sale. Matched by label; a missing one is just left out.
SHOW = ("Owner & Office", "Rep", "Customer Name", "sp.Order Date (copy)",
        "sp.SPM Number", "Product Type (Broken Out)", "DTR Status (enriched)",
        "spe.dtr Posted Date (copy)", "spe.TN", "spe.Name")


def digits(v) -> str:
    return re.sub(r"\D", "", str(v if v is not None else ""))


def needle_of(number: str) -> str:
    """Digits to look for; a leading US 1 is dropped so +1 (254)… matches."""
    d = digits(number)
    if len(d) == 11 and d.startswith("1"):
        d = d[1:]
    if len(d) < 7:
        raise ValueError("need at least 7 digits to search, got {!r}".format(number))
    return d


def windows(start: dt.date, end: dt.date) -> List[Tuple[dt.date, dt.date]]:
    """Month-sized windows covering start..end, newest first, no gap/overlap."""
    out, e = [], end
    while e >= start:
        s = max(start, e - dt.timedelta(days=CHUNK_DAYS - 1))
        out.append((s, e))
        e = s - dt.timedelta(days=1)
    return out


def search(grid, needle: str) -> Tuple[int, int, List[dict]]:
    """(data rows, rows that have a phone, matching rows). A blank-phone count
    matters: a month whose phone column came back empty has NOT been searched."""
    if not grid:
        return 0, 0, []
    hdr = [" ".join(str(h or "").split()) for h in grid[0]]
    want = {" ".join(s.split()): s for s in SHOW}
    tn = hdr.index("spe.TN") if "spe.TN" in hdr else None
    n = phones = 0
    hits, seen = [], set()
    for r in grid[1:]:
        if not any(str(c or "").strip() for c in r):
            continue
        n += 1
        if tn is not None and len(r) > tn and len(digits(r[tn])) >= 10:
            phones += 1
        if any(needle in digits(c) for c in r):
            row = {want[h]: " ".join(str(r[i] or "").split())
                   for i, h in enumerate(hdr) if h in want and i < len(r)}
            key = tuple(sorted(row.items()))
            if key not in seen:
                seen.add(key)
                hits.append(row)
    return n, phones, hits


def _report(label, grid, needle, rec) -> int:
    n, phones, hits = search(grid, needle)
    rec("[find] {}: {:,} rows, {:,} with a phone, {} match(es)".format(
        label, n, phones, len(hits)))
    for h in hits:
        rec("[find] MATCH " + " | ".join("{}={}".format(k, v) for k, v in h.items() if v))
    return len(hits)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="att_order_log.find_number")
    ap.add_argument("--number", required=True)
    ap.add_argument("--from", dest="start", default=None, metavar="YYYY-MM-DD")
    ap.add_argument("--to", dest="end", default=None, metavar="YYYY-MM-DD")
    ap.add_argument("--from-file", default=None, help="search a saved export")
    ap.add_argument("--no-upload", action="store_true")
    args = ap.parse_args(argv)
    needle = needle_of(args.number)

    from automations.att_order_log import clean

    buf = []

    def rec(msg=""):
        print(msg, flush=True)
        buf.append(str(msg))

    if args.from_file:
        _report(Path(args.from_file).name, clean.load_grid(args.from_file), needle, rec)
        return 0
    if not args.start:
        ap.error("--from is needed (or --from-file)")
    start = dt.date.fromisoformat(args.start)
    end = dt.date.fromisoformat(args.end) if args.end else dt.date.today()

    import tempfile
    import time

    from patchright.sync_api import sync_playwright

    from automations.att_order_log.run import CROSSTAB_SHEET
    from automations.recruiting_report.opt_phase import drive_crosstab_dialog
    from automations.shared import tableau_patchright as tp
    from automations.vantura_churn import cdp_pull

    total, failed = 0, []
    with tempfile.TemporaryDirectory() as tmp, \
            cdp_pull._cdp_lock(label="att_order_log find"):
        cdp_pull._kill_ours()
        proc = cdp_pull._launch()
        time.sleep(20)
        try:
            with sync_playwright() as p:
                browser = p.chromium.connect_over_cdp(
                    "http://127.0.0.1:{}".format(cdp_pull.CDP_PORT))
                ctx = browser.contexts[0] if browser.contexts else browser.new_context()
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                tp._ensure_tableau_authenticated(page, verbose=False,
                                                 allow_form_login=True)
                for s, e in windows(start, end):
                    url = ("https://us-east-1.online.tableau.com/#/site/sci/views/"
                           "ATTTRACKER-B2B/ORDERLOG?:iid=1&Start%20Date={}"
                           "&End%20Date={}").format(s.isoformat(), e.isoformat())
                    dst = Path(tmp) / "{}_{}.csv".format(s, e)
                    try:
                        drive_crosstab_dialog(page, url, CROSSTAB_SHEET, dst,
                                              verbose=False)
                        total += _report("{} .. {}".format(s, e),
                                         clean.load_grid(dst), needle, rec)
                    except Exception as ex:  # noqa: BLE001 — one month, not the run
                        failed.append("{} .. {}".format(s, e))
                        rec("[find] {} .. {}: NOT SEARCHED ({}: {})".format(
                            s, e, type(ex).__name__, str(ex)[:200]))
        finally:
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001
                pass
            cdp_pull._kill_ours()
    rec("[find] done: {} match(es); not searched: {}".format(
        total, ", ".join(failed) or "none"))
    if not args.no_upload:
        from automations.att_order_log.probe import _upload
        _upload(buf)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
