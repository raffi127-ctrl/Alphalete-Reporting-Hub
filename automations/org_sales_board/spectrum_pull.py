"""Spectrum (Charter) on the ORG Sales Board — one ICD: Rafael Hidalgo.

Raf 2026-12-13: "can we add spectrum to this now? The sales are on tableau
workbook. it comes from credico so it'll be off some times / delayed".

SOURCE TODAY = RAF'S OWN SALES BOARD (SOURCE = "board"). Raf 2026-12-14:
"we're fighting with these guys to fix it ... let's just go off of my sales board
for now". Workbook 'Alphalete SALES BOARD 2025' -> tab 'Sales Board WE m.d' ->
rows whose 'Campaign' is Spectrum -> the 'Apps' column of each day, the same read
as the Leaders Call and the headcount. Always through yesterday. A sale typed
late still reaches its closed week through `refresh_closed`.
Charter fixed its tracker? SOURCE = "charter" puts back everything below.

THE CHARTER SOURCE. Tableau (sci) 'Charter D2D Sales Metrics' -> OrderLog -> worksheet
'Order Log Raw', one row per line. The morning Spectrum Order Log run already
reads it and leaves the lines in the bridge sheet's 'spectrum_sales' tab
(ov_sales_board.spectrum.save_order_lines), so this reads that tab instead of
opening Charter's Tableau a second time.

WHAT COUNTS. Every line, on its SALE DATE, canceled ones included: that IS the
workbook's own 'Sales' (checked 2026-12-13: Executive Summary 481 = 481 lines,
Daily Scorecard 12/9 = 32, 12/8 = 25). It runs above Raf's office Sales Board,
which counts apps and not add-ons.

IT RUNS DAYS BEHIND (12/09 it had sales through 12/02; 12/13, through 12/10).
Two consequences, both handled here:
  * a day Charter has not published is left BLANK, never 0: `to_board_pull`
    says through which day the source answers (fill_section.PartialPull);
  * a week closes on Tuesday with its weekend still missing. `refresh_closed`
    re-reads the closed weeks every day and moves every cell that carries
    them, on the ORG board and on All Campaigns, in ONE write.

    python -m automations.org_sales_board.spectrum_pull            # dry run
    python -m automations.org_sales_board.spectrum_pull --apply
"""
from __future__ import annotations

import datetime as dt
from typing import Callable, Dict, List, Optional, Tuple

from automations.org_sales_board import week as _wk
from automations.org_sales_board.fill_section import PartialPull, WEEKDAY_ORDER

ICD = "Rafael Hidalgo"
SECTION = "Spectrum"
METRIC = "Lines"
CLOSED_ROWS = ("Last Week", "Prior Week", "2 Weeks Prior", "3 Weeks Prior")


SOURCE = "board"          # "board" = Raf's Sales Board | "charter" = Charter's Tableau


# ------------------------------------------------------------------ source
def load(today: Optional[dt.date] = None) -> Tuple[Dict[dt.date, int], Optional[dt.date]]:
    """({sale date: sales}, last day the source answers for)."""
    return load_board(today) if SOURCE == "board" else load_charter()


def load_board(today: Optional[dt.date] = None) -> Tuple[Dict[dt.date, int], Optional[dt.date]]:
    """This board week and the closed ones, off Raf's Sales Board. A missing tab
    raises: a week read as zero would wipe what the boards have."""
    from automations.alphalete_sales_board import tab_names
    from automations.leaders_call.spectrum import SHEET_ID
    from automations.recruiting_report.fill import open_by_key
    today = today or dt.date.today()
    sunday = _wk.reporting_sunday(today)
    book = open_by_key(SHEET_ID)
    titles = [w.title for w in book.worksheets()]
    grids = {}
    for i in range(len(CLOSED_ROWS) + 1):
        we = sunday - dt.timedelta(days=7 * i)
        tab = tab_names.find(titles, "Sales Board WE %d.%d" % (we.month, we.day))
        if not tab:
            raise LookupError(f"no 'Sales Board WE {we.month}.{we.day}' tab")
        grids[we] = book.worksheet(tab).get_all_values()
    days = count_board(grids)
    through = min(today - dt.timedelta(days=1), sunday)
    print(f"  [spectrum] Raf's Sales Board: {sum(days.values())} app(s) in "
          f"{len(grids)} week(s), through {through}", flush=True)
    return {d: n for d, n in days.items() if d <= through}, through


def count_board(grids: Dict[dt.date, list]) -> Dict[dt.date, int]:
    """{day: Spectrum apps} off {week ending: the Sales Board tab's grid}."""
    from automations.spectrum_form_audit import audit as A
    days: Dict[dt.date, int] = {}
    for i, we in enumerate(sorted(grids, reverse=True)):
        apps = A.read_board(grids[we], we).apps
        if i == 0 and not apps:
            raise ValueError(f"no Spectrum rep on the Sales Board WE {we}")
        for per in apps.values():
            for d, n in per.items():
                days[d] = days.get(d, 0) + int(n)
    return days


def load_charter() -> Tuple[Dict[dt.date, int], Optional[dt.date]]:
    """({sale date: lines}, last sale date Charter has published)."""
    from automations.ov_sales_board import spectrum as S
    from automations.recruiting_report.fill import _client
    lines, saved = S.load_order_lines(_client())
    days, through = count(lines)
    print(f"  [spectrum] {len(lines)} line(s) in the bridge ({saved or 'no date'}), "
          f"through {through}", flush=True)
    return days, through


def count(lines: List[dict]) -> Tuple[Dict[dt.date, int], Optional[dt.date]]:
    from automations.ov_sales_board import spectrum as S
    days: Dict[dt.date, int] = {}
    through = None
    for ln in lines:
        iso = S.to_iso(ln.get("Sale Date"))
        if not iso:
            continue
        d = dt.date.fromisoformat(iso)
        through = max(through, d) if through else d
        days[d] = days.get(d, 0) + 1
    return days, through


def to_board_pull(days: Dict[dt.date, int], through: Optional[dt.date]) -> dict:
    if not through:
        return {}
    from automations.alphalete_org_report.tableau_http import _norm_owner
    return PartialPull({_norm_owner(ICD): {METRIC: dict(days)}}, through=through)


# ------------------------------------------------------------------ closed weeks
def _s(g, r: int, c: int) -> str:                  # 1-based
    try:
        v = g[r - 1][c - 1]
    except IndexError:
        return ""
    return str("" if v is None else v).strip()


def _n(g, r: int, c: int) -> int:
    t = _s(g, r, c).replace(",", "")
    try:
        return int(round(float(t))) if t else 0
    except ValueError:
        raise ValueError(f"row {r} col {c} is not a number: {t!r}")


def _a1(c: int) -> str:
    out = ""
    while c:
        c, m = divmod(c - 1, 26)
        out = chr(65 + m) + out
    return out


def _row(g, label: str, start: int = 1, end: Optional[int] = None, col: int = 1) -> int:
    for r in range(start, (end or len(g)) + 1):
        if _s(g, r, col).lower() == label.lower():
            return r
    raise ValueError(f"row {label!r} not found from row {start}")


def _we_col(g, header_row: int, sunday: dt.date) -> Optional[int]:
    """Leaderboard column for a week: headers are 'WE 12.06' / 'WE 12.6'."""
    for c in range(3, len(g[header_row - 1]) + 1):
        t = _s(g, header_row, c).upper()
        if t.startswith("WE "):
            try:
                m, d = (int(x) for x in t[3:].split(".")[:2])
            except ValueError:
                continue
            if (m, d) == (sunday.month, sunday.day):
                return c
        elif c > 4 and not t:
            break
    return None


def _daily_header(g, label: str) -> int:
    for r in range(1, len(g) + 1):
        if _s(g, r, 1) == label and _s(g, r, 3).lower() == "monday":
            return r
    raise ValueError(f"daily box {label!r} not found")


def _owner_row(g, start: int, end: int, name: str = ICD) -> int:
    return _row(g, name, start, end, col=2)


class _Writes:
    """Cell values by (board, row, col); adds accumulate on what is there."""

    def __init__(self):
        self.cells: Dict[tuple, int] = {}

    def put(self, board: str, r: int, c: int, v: int):
        self.cells[(board, r, c)] = int(v)

    def add(self, board: str, g, r: int, c: int, diff: int):
        if not diff:
            return
        if _s(g, r, c).startswith("="):
            return                                  # a live formula follows alone
        key = (board, r, c)
        self.cells[key] = self.cells.get(key, _n(g, r, c)) + diff


def plan_closed(org, ac, days: Dict[dt.date, int], through: dt.date,
                today: dt.date, logfn: Callable[[str], None] = print,
                allow_drop: bool = False) -> Dict[tuple, int]:
    """Pure. `org` / `ac` = the two boards' FORMULA grids. What each closed week
    should say vs what the ORG board's Spectrum box says = the correction, put
    into every cell that carries that week."""
    sunday = _wk.reporting_sunday(today)
    o_lb = _row(org, "ALPHALETE ORG", 2)
    a_lb = _row(ac, "AT&T FIBER TEAM")
    if _we_col(org, o_lb, sunday) != 3 or _we_col(ac, a_lb, sunday) != 3:
        logfn("  [spectrum] a board is not on this week yet — closed weeks "
              "left alone")
        return {}

    h = _daily_header(org, SECTION)
    daycol = {d: next(c for c in range(3, 12) if _s(org, h, c).lower() == d)
              for d in WEEKDAY_ORDER}
    jc = next(c for c in range(3, 20)
              if _s(org, h, c).upper() == "RUNNING WEEK TOTALS")
    tot = _row(org, "Totals", h)
    rep = _owner_row(org, h, tot)
    hist = [_row(org, lab, tot, tot + 8) for lab in CLOSED_ROWS]

    ah = _daily_header(ac, "All Units")
    atot = _row(ac, "Totals", ah)
    arep = _owner_row(ac, ah, atot)
    a_j = next(c for c in range(3, 20)
               if _s(ac, ah, c).upper() == "RUNNING WEEK TOTALS")

    w = _Writes()
    totals: List[Optional[int]] = []
    diffs: List[int] = []
    for i, hr in enumerate(hist):
        sun = sunday - dt.timedelta(days=7 * (i + 1))
        wk = [sun - dt.timedelta(days=6 - k) for k in range(7)]
        # A day after `through` is not out yet: whatever the box has stays.
        new = [days.get(d, 0) if d <= through else _n(org, hr, daycol[WEEKDAY_ORDER[k]])
               for k, d in enumerate(wk)]
        old = [_n(org, hr, daycol[x]) for x in WEEKDAY_ORDER]
        if sum(new) < sum(old) * 0.8 and not allow_drop:
            raise ValueError(f"WE {sun:%m/%d}: the source has {sum(new)} and the "
                             f"board {sum(old)} — a short pull, nothing written")
        totals.append(sum(new))
        diffs.append(sum(new) - sum(old))
        dd = [a - b for a, b in zip(new, old)]
        if not any(dd):
            continue
        logfn(f"  [spectrum] WE {sun.month}.{sun.day}: {sum(old)} -> {sum(new)} "
              f"(Mon-Sun {new})")
        for k, x in enumerate(WEEKDAY_ORDER):
            w.put("org", hr, daycol[x], new[k])
        w.put("org", hr, jc, sum(new))

        # ORG leaderboard: Spectrum's own rows + the org-wide lines.
        col = _we_col(org, o_lb, sun)
        if col:
            lb = next(r for r in range(o_lb, _daily_header(org, "Retail NL"))
                      if _s(org, r, 1) == SECTION and not _s(org, r, 3))
            lbt = _row(org, "TOTALS", lb)
            w.put("org", _owner_row(org, lb, lbt), col, sum(new))
            w.put("org", lbt, col, sum(new))
            for lab in ("ALL TOTALS", "Raf Org"):
                w.add("org", org, _row(org, lab, o_lb, lb), col, diffs[i])

        # All Campaigns: Raf's one line carries every campaign -> add the diff.
        acol = _we_col(ac, a_lb, sun)
        if acol:
            at = _row(ac, "TOTALS", a_lb)
            w.add("ac", ac, _owner_row(ac, a_lb, at), acol, diffs[i])
            w.add("ac", ac, at, acol, diffs[i])
        try:
            wr = _row(ac, f"WE {sun.month}.{sun.day}", atot, atot + 10)
        except ValueError:
            wr = None
        if wr:
            for k, x in enumerate(WEEKDAY_ORDER):
                c = next(c for c in range(3, 12) if _s(ac, ah, c).lower() == x)
                w.add("ac", ac, wr, c, dd[k])
            w.add("ac", ac, wr, a_j, diffs[i])
        if i == 0:                                  # delta box: per-day last week
            dh = next(r for r in range(atot, len(ac) + 1)
                      if _s(ac, r, 3).lower() == "total for week")
            dr = _owner_row(ac, dh, len(ac))
            for k, x in enumerate(WEEKDAY_ORDER):
                c = next(c for c in range(4, len(ac[dh - 1]) + 1)
                         if _s(ac, dh, c).lower() == x)
                if _s(ac, dh + 1, c + 1).lower() != "last week":
                    raise ValueError("All Campaigns delta box changed shape")
                w.add("ac", ac, dr, c + 1, dd[k])

    if not any(diffs) and not w.cells:
        return {}
    # K / L = the week one / two older, on the Totals + history rows of both.
    stack = [tot] + hist
    for r, row in enumerate(stack):
        for step, c in ((1, jc + 1), (2, jc + 2)):
            if r + step <= len(totals):
                w.put("org", row, c, totals[r + step - 1])
    w.put("org", rep, jc + 1, totals[0])
    w.put("org", rep, jc + 2, totals[1])
    for step in (1, 2):
        w.add("ac", ac, arep, a_j + step, diffs[step - 1])
    a_stack = [atot]
    for i in range(len(diffs)):
        s = sunday - dt.timedelta(days=7 * (i + 1))
        try:
            a_stack.append(_row(ac, f"WE {s.month}.{s.day}", atot, atot + 10))
        except ValueError:
            break
    for r, row in enumerate(a_stack):
        for step in (1, 2):
            if r + step <= len(diffs):
                w.add("ac", ac, row, a_j + step, diffs[r + step - 1])
    return w.cells


def refresh_closed(sh, org_ws, ac_ws, *, today: Optional[dt.date] = None,
                   dry_run: bool = True, source=None,
                   logfn: Callable[[str], None] = print) -> int:
    """Returns the number of cells changed. One values write for both tabs, so
    the correction can never land on one board and not on the other."""
    today = today or dt.date.today()
    days, through = source or load(today)
    if not through:
        logfn("  [spectrum] no sales read — closed weeks left alone")
        return 0
    org = org_ws.get_all_values(value_render_option="FORMULA")
    ac = ac_ws.get_all_values(value_render_option="FORMULA")
    cells = plan_closed(org, ac, days, through, today, logfn)
    grids = {"org": org, "ac": ac}
    title = {"org": org_ws.title, "ac": ac_ws.title}
    data = []
    for (b, r, c), v in sorted(cells.items()):
        if _s(grids[b], r, c) == str(v):
            continue
        data.append({"range": "'%s'!%s%d" % (title[b].replace("'", "''"), _a1(c), r),
                     "values": [[v]]})
        if dry_run:
            logfn(f"      {data[-1]['range']}: {_s(grids[b], r, c) or '(blank)'} -> {v}")
    if data and not dry_run:
        sh.values_batch_update({"valueInputOption": "USER_ENTERED", "data": data})
    logfn(f"  [spectrum] closed weeks: {len(data)} cell(s) "
          f"{'to change (dry run)' if dry_run else 'written'}")
    return len(data)


def main(argv=None) -> int:
    import argparse
    from automations.org_sales_board.run import SANDBOX_TAB, SHEET_ID
    from automations.recruiting_report.fill import open_by_key
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--org-tab", default=SANDBOX_TAB)
    ap.add_argument("--allcamp-tab", default="All Campaigns Org Sales Board")
    a = ap.parse_args(argv)
    sh = open_by_key(SHEET_ID)
    tabs = {w.title.strip(): w for w in sh.worksheets()}
    refresh_closed(sh, tabs[a.org_tab.strip()], tabs[a.allcamp_tab.strip()],
                   dry_run=not a.apply)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
