"""6+ days out by rep, split by who caused the wait (Eve 2026-12-23, for Raf).

A sale is "6+ days out" when its install date is 6 or more days after the sale.
AT&T's First Available Date (FAD) says whose wait that is:
    Rep     AT&T offered a day less than 6 days out, the install was set later
    AT&T    AT&T's first day was itself 6+ days out, or 12/31/2036, which means
            "no appointment at that address" (Chris Williford + Raf, 12/22/2026)
    No FAD  no date on the order (mostly Self Install, or a sale 1-2 days old)

SOURCE  ATT TRACKER 2.1 - D2D -> ORDER LOG -> SalesBoardOriginal -> 'A.Order
        Log', by SALE date, last 28 days but never before 12/22/2026: until that
        day Smart Circle overwrote the FAD whenever the install moved.
        NEW INTERNET rows, canceled left out, install date required.
        Which captain an owner belongs to: newest day of 'Fiber Activation by
        REP (daily log)' (fiber_activation_rate), the same teams as the
        'Activation by Rep' tabs.
OUTPUT  'Captainship Metrics Report - ABP and 6 days out': one COUNTS row per
        rep a day in LOG_TAB (permanent; a re-run replaces only its own day),
        and '6+ Days by Rep - <Captain> (ATT Fiber)' redrawn from it.

    python -m automations.six_days_by_rep.run --dry-run
    python -m automations.six_days_by_rep.run --redraw
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List
from zoneinfo import ZoneInfo

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

TZ = ZoneInfo("America/Chicago")
OUT_DIR = Path(__file__).resolve().parents[2] / "output" / "six_days_by_rep"
SHEET_ID = "1XlHdh3OIQYmyY7VGTZWc-OK-rIlz6ClomLULyR5I0y0"
LOG_TAB = "6+ Days by REP (daily log)"
LOG_HEADER = ["Date", "Captainship", "Owner", "Rep", "Sales",
              "6+ Rep", "6+ AT&T", "6+ No FAD"]
TOTAL = "Total"
FAD_LOCKED_FROM = dt.date(2026, 12, 22)
WINDOW_DAYS = 28
MIN_DAYS = 6
NO_SLOT_YEAR = 2036
HELD_EXIT = 75      # the house "held, not crashed" code


def norm(name: str) -> str:
    return " ".join("".join(c for c in (name or "").lower()
                            if c.isalpha() or c.isspace()).split())


def window(today: dt.date):
    return max(FAD_LOCKED_FROM, today - dt.timedelta(days=WINDOW_DAYS - 1)), today


def _date(v: str):
    try:
        return dt.datetime.strptime((v or "").strip(), "%m/%d/%Y").date()
    except ValueError:
        return None


def bucket(sold: dt.date, install: dt.date, fad) -> str:
    if (install - sold).days < MIN_DAYS:
        return "under"
    if fad is None:
        return "nofad"
    if fad.year == NO_SLOT_YEAR or (fad - sold).days >= MIN_DAYS:
        return "att"
    return "rep"


def read_rows(path: Path) -> List[List[str]]:
    raw = Path(path).read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16")
    elif raw[1:2] == b"\0":
        text = raw.decode("utf-16-le")
    else:
        text = raw.decode("utf-8-sig")
    first = text.split("\n", 1)[0]
    return list(csv.reader(text.splitlines(), delimiter="\t" if "\t" in first else ","))


def count(rows: List[List[str]], start: dt.date, end: dt.date) -> Dict[tuple, Counter]:
    """{(owner key, rep): Counter(under/rep/att/nofad)}. Columns by NAME; the
    FAD one was renamed on 12/22 ('spe.dtr First Available Date')."""
    head = [h.lstrip("\ufeff").strip().lower() for h in (rows[0] if rows else [])]

    def col(*names):
        for i, h in enumerate(head):
            if any(h == n or (n.endswith("*") and n[:-1] in h) for n in names):
                return i
        raise ValueError(f"Order Log export is missing {names}; got {head}")
    o, r_, sold_i, prod, inst, fad, st = (
        col("owner name"), col("rep"), col("sp.order date*"), col("product type*"),
        col("spe.install date"), col("first available*"), col("order status"))
    need = max(o, r_, sold_i, prod, inst, fad, st)
    out: Dict[tuple, Counter] = defaultdict(Counter)
    for r in rows[1:]:
        if len(r) <= need or r[prod].strip().upper() != "NEW INTERNET":
            continue
        if r[st].strip().lower().startswith("cancel"):
            continue
        sold, install = _date(r[sold_i]), _date(r[inst])
        if not sold or not install or not start <= sold <= end:
            continue
        out[(norm(r[o]), r[r_].strip())][bucket(sold, install, _date(r[fad]))] += 1
    return out


def roster(activation_log) -> List[tuple]:
    """[(team, owner)] of the newest day in fiber_activation_rate's log."""
    from automations.fiber_activation_rate import run as fa
    from automations.fiber_activation_rate.sheet import UNASSIGNED
    body = [r for r in activation_log[1:] if len(r) > 3 and r[0]]
    if not body:
        raise ValueError(f"'{fa.LOG_TAB}' is empty: no captainships to read")
    last = max(r[0] for r in body)
    seen = []
    for r in body:
        if r[0] == last and r[1] and r[1] != UNASSIGNED and r[2] != fa.CAPTAINSHIP:
            if (r[1], r[2]) not in seen:
                seen.append((r[1], r[2]))
    return seen


def log_rows(day: dt.date, teams, counts) -> List[List]:
    out = []
    for team, owner in teams:
        mine = {rep: c for (o, rep), c in counts.items() if o == norm(owner)}
        for rep, c in [(TOTAL, sum(mine.values(), Counter()))] + sorted(mine.items()):
            out.append([day.isoformat(), team, owner, rep, sum(c.values()),
                        c["rep"], c["att"], c["nofad"]])
    return out


def write_log(book, day: dt.date, new_rows, *, logfn=print):
    from automations.recruiting_report.fill import _retry
    try:
        ws = book.worksheet(LOG_TAB)
        grid = _retry(ws.get_all_values)
    except Exception as e:  # noqa: BLE001
        if type(e).__name__ != "WorksheetNotFound":
            raise
        ws = book.add_worksheet(title=LOG_TAB, rows=2000, cols=len(LOG_HEADER))
        grid = []
    if grid and any(any(r) for r in grid) and grid[0][:len(LOG_HEADER)] != LOG_HEADER:
        raise RuntimeError(f"'{LOG_TAB}' has an unexpected header {grid[0]}: not touching it")
    d = day.isoformat()
    keep = [r[:len(LOG_HEADER)] for r in grid[1:] if r and r[0] and r[0] != d]
    rows = [LOG_HEADER] + keep + new_rows
    if ws.row_count < len(rows) + 10:
        ws.add_rows(len(rows) + 2000 - ws.row_count)
    old = len(grid)
    # Pad with blanks so a shorter re-run of the day leaves no old tail, in ONE
    # write: a crash can never leave the history cleared.
    pad = [[""] * len(LOG_HEADER) for _ in range(max(0, old - len(rows)))]
    ws.update(values=rows + pad, range_name="A1", value_input_option="RAW")
    logfn(f"  log: {len(new_rows)} row(s) for {d}, {len(keep)} older kept")
    return ws


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="pull + print, write nothing")
    ap.add_argument("--csv", default=None, help="read this Order Log export instead of pulling")
    ap.add_argument("--date", default=None, help="YYYY-MM-DD (default today, CT)")
    ap.add_argument("--redraw", action="store_true", help="only redraw the tabs from the log")
    args = ap.parse_args(argv)
    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.six_days_by_rep import sheet
    if args.redraw:
        book = open_by_key(SHEET_ID)
        sheet.draw(book, _retry(book.worksheet(LOG_TAB).get_all_values))
        return 0

    day = dt.date.fromisoformat(args.date) if args.date else dt.datetime.now(TZ).date()
    start, end = window(day)
    print(f"6+ days out by rep, {day}: sales {start} to {end}"
          f"{' (dry-run)' if args.dry_run else ''}", flush=True)
    if args.csv:
        path = Path(args.csv)
    else:
        from automations.scheduled_6_days_out.pull import ALLREPS_VIEW_URL_TMPL, WORKSHEET
        from automations.shared.tableau_patchright import download_crosstab_patchright
        from automations.shared import order_log_hold
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        path = download_crosstab_patchright(
            ALLREPS_VIEW_URL_TMPL.format(start=start.isoformat(), end=end.isoformat()),
            WORKSHEET, OUT_DIR / f"order_log_{day.isoformat()}.csv")
        v = order_log_hold.verdict(path, day)
        if v["verdict"] == "stale":
            print(f"HELD: Tableau's Order Log is behind (newest {v['newest']}, "
                  f"needs {v['needs']}). Nothing written.")
            return HELD_EXIT
    counts = count(read_rows(path), start, end)
    if not counts:
        raise RuntimeError("no New Internet sales in the Order Log export: nothing written")

    from automations.fiber_activation_rate import run as fa
    act = open_by_key(fa.SHEET_IDS["real"]).worksheet(fa.LOG_TAB)
    teams = roster(_retry(act.get_all_values))
    rows = log_rows(day, teams, counts)
    ours = {norm(o) for _t, o in teams}
    for team, owner in teams:
        t = next(r for r in rows if r[1] == team and r[2] == owner and r[3] == TOTAL)
        print(f"  {team} | {owner}: {t[4]} sales | 6+ rep {t[5]}, AT&T {t[6]}, no FAD {t[7]}")
    print("  not in a Fiber captainship: "
          + ", ".join(sorted({o for o, _r in counts if o not in ours})))
    if args.dry_run:
        print("(dry-run) nothing written.")
        return 0
    book = open_by_key(SHEET_ID)
    ws = write_log(book, day, rows)
    sheet.draw(book, _retry(ws.get_all_values), log_ws=ws)
    print("DONE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
