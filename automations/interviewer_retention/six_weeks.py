"""The last 6 finished weeks, read fresh from AppStream and checked person by
person against Camila's tracker (Megan 2026-12-28: "make sure we have an
accurate last 6 weeks of read").

Reads every calendar day again (statuses keep changing after the day), then for
each week, oldest first: builds the boxes and rows, compares them with the
tracker, and fills that week on the TEST COPY. Results go on two tabs of the
test copy: 'Last 6 Weeks' (the numbers side by side) and 'Last 6 Weeks -
People' (everyone who differs). Sends nothing. The tracker, the real ARS tabs
and AppStream are only read.

    python -m automations.interviewer_retention.six_weeks --office 11280
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from collections import Counter
from typing import Dict, List

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from automations.interviewer_retention import boxes as bx
from automations.interviewer_retention import check as ck
from automations.interviewer_retention import compare as cmp
from automations.interviewer_retention import diffs as df
from automations.interviewer_retention import from_calendar as fc
from automations.interviewer_retention import parallel as pl
from automations.interviewer_retention import read as rd
from automations.interviewer_retention import run as runner
from automations.interviewer_retention import tracker as tr
from automations.interviewer_retention import write as wr

TAB, PEOPLE_TAB = "Last 6 Weeks", "Last 6 Weeks - People"
CHUNK = 8                       # days per sign-in; saved after each, so a drop loses one chunk


def anchors(today: dt.date, weeks: int) -> List[dt.date]:
    """The Sundays ending the last `weeks` finished weeks, oldest first."""
    last = runner.week_of(today) - dt.timedelta(days=7)
    return [last - dt.timedelta(days=7 * i) for i in reversed(range(weeks))]


def days_to_read(sundays: List[dt.date], today: dt.date) -> List[dt.date]:
    lo = sundays[0] - dt.timedelta(days=6 + runner.LOOKBACK_DAYS)
    hi = today + dt.timedelta(days=runner.LOOKAHEAD_DAYS)
    return [d for d in (lo + dt.timedelta(days=i) for i in range((hi - lo).days + 1)) if d.weekday() != 6]


def read_all(office: str, days: List[dt.date]) -> None:
    for i in range(0, len(days), CHUNK):
        part = days[i:i + CHUNK]
        for attempt in (1, 2):
            try:
                got = rd.read_days(office, part)
                break
            except Exception as e:  # noqa: BLE001 -- one retry on a fresh sign-in, then fail loudly
                if attempt == 2:
                    raise
                print(f"  {part[0]:%m/%d}-{part[-1]:%m/%d} failed ({type(e).__name__}), reading it again", flush=True)
        have = rd.load_cache(office)
        have.update(got)
        rd.save_cache(office, have)


def _put(sheet: str, tab: str, rows: List[List]) -> None:
    import gspread
    from automations.recruiting_report.fill import _retry, open_by_key
    sh = _retry(open_by_key, sheet)
    wide = max(len(r) for r in rows)
    try:
        ws = _retry(sh.worksheet, tab)
    except gspread.exceptions.WorksheetNotFound:
        ws = _retry(sh.add_worksheet, tab, rows=len(rows) + 20, cols=wide)
    _retry(ws.clear)
    if ws.row_count < len(rows) + 5:
        _retry(ws.add_rows, len(rows) + 5 - ws.row_count)
    _retry(ws.update, values=rows, range_name="A1", value_input_option="RAW")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="interviewer_retention.six_weeks")
    ap.add_argument("--office", default="11280")
    ap.add_argument("--weeks", type=int, default=6)
    ap.add_argument("--no-read", action="store_true", help="use the saved AppStream days")
    ap.add_argument("--dry-run", action="store_true", help="print only, write nothing")
    a = ap.parse_args(argv)
    today = dt.datetime.now(pl.CENTRAL).date()
    sundays = anchors(today, a.weeks)
    if not a.no_read:
        read_all(a.office, days_to_read(sundays, today))
    names = fc.load_names(a.office)
    grid, typed = None, None
    head = ["Week", "People on both", "Match", "Match %", "Only in AppStream", "Only in tracker"]
    for _, _, label in pl.LINES:
        head += [f"{label}: AppStream", f"{label}: tracker"]
    table, people_rows, failed = [head], [["Week"] + df.HEADER], []
    for sun in sundays:
        got = runner.fill_week(a.office, sun - dt.timedelta(days=1), dry_run=True, show=lambda *x: None,
                               through=today + dt.timedelta(days=runner.LOOKAHEAD_DAYS), reread=False)
        if grid is None:
            grid = tr.grid(got["owner"], names)
            typed = ck.interviews(grid)
        lo, hi = sun - dt.timedelta(days=6), sun - dt.timedelta(days=1)
        drows, n = df.differences(got["people"], df.typed_rows(grid, lo, hi), lo, hi)
        theirs = bx.week(typed, sun)
        row = [f"{lo.month}/{lo.day} to {hi.month}/{hi.day}", n["both"], n["same"],
               round(100 * n["same"] / n["both"]) if n["both"] else "", n["not_typed"], n["not_in_appstream"]]
        for b, k, _ in pl.LINES:
            row += [cmp._tot(got["boxes"][b], b)[k], cmp._tot(theirs[b], b)[k]]
        table.append(row)
        people_rows += [[row[0]] + r for r in drows]
        print(" | ".join(f"{h}: {v}" for h, v in zip(head, row)))
        print("   ", dict(Counter(r[2] for r in drows)))
        for f in got["flags"]:
            print("    FLAG:", f)
        if not a.dry_run:
            try:
                wr_out = runner.write_week(got, wr.TEST_COPY, show=lambda *x: None)
                print("    test copy:", wr_out["row_counts"], flush=True)
            except Exception as e:  # noqa: BLE001 -- keep comparing the other weeks, fail at the end
                failed.append(f"{sun:%m/%d}: {type(e).__name__}: {e}")
                print("    test copy NOT filled:", failed[-1], flush=True)
    if not a.dry_run:
        _put(wr.TEST_COPY, TAB, [[f"AppStream vs Camila's tracker, read {today.month}/{today.day}"], []] + table)
        _put(wr.TEST_COPY, PEOPLE_TAB, people_rows)
    if failed:
        raise SystemExit("weeks not filled on the test copy: " + "; ".join(failed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
