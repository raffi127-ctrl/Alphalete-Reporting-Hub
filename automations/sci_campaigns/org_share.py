"""SCI Campaigns: how much of SCI's units the Alphalete org sold.

Raf, Loom 2026-12-24: under the SCI table he typed five labels and asked for
the numbers (the DM he also asked for is OFF, Eve same day: sent by hand only):

  Alphalete org total Units            ORG Sales Board, TOTALS of the campaigns
                                       SCI also has on this tab: ATT Fiber
                                       Team, ATT NDS Team, B2B, Verizon
  Alphalete org % of sales             = that / 'Total Units'
  SCI AT&T Fiber + NDS + Wireless      = the three SCI rows added up
  Alphalete org total units (only
    these programs)                    ORG Sales Board, 'ATT Fiber Team' TOTALS
                                       + 'ATT NDS Team' TOTALS
  % of Alphalete org sales to SCI      = the two rows above

Eve, same day: compare the same campaigns only. What the org sells that has no
row on the SCI tab (Retail, Just Energy, BOX, Spectrum) goes on its own line
under the %, = 'ALL TOTALS' minus the campaigns above, and one more line adds
both up: everything the org sold.

The org numbers are written as VALUES: the board's headers carry no year
('WE 12.06' is there once per year), so a live lookup would start reading the
wrong year twelve months from now. The rest are formulas.

The board's weeks end on Sunday and the SCI tab's columns on the Saturday
before it, so column 12/05 pairs with 'WE 12.06'.

Only BLANK cells are filled, and only for weeks where SCI's own numbers are
there (before 12/2024 the tracker had no AT&T NDS, so a share would be wrong).

  python -m automations.sci_campaigns.org_share --week 2026-12-05         # dry
  python -m automations.sci_campaigns.org_share --week 2026-12-05 --post  # DM Raf
  ... --post --to U088E2KJEV8                                             # test
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from typing import Dict, List, NamedTuple, Optional

from automations.sci_campaigns import fill as scf

BOARD_TAB = "Alphalete ORG Sales Board"
BOARD_CORNER = "alphalete org"              # col A of the leaderboard header row
ALL_TOTALS = "all totals"
PROGRAM_SECTIONS = ("att fiber team", "att nds team")
SCI_SECTIONS = PROGRAM_SECTIONS + ("b2b", "verizon")   # have a row on the tab
OTHER_LABEL = ("Alphalete org units not in SCI "
               "(Retail, Just Energy, BOX, Spectrum)")
OTHER_START = "alphalete org units not in sci"
ALL_LABEL = "Alphalete org ALL campaigns total units"
ALL_START = "alphalete org all campaigns"
SCI_PROGRAM_ROWS = ("at&t fiber", "at&t nds", "at&t selling wireless")

DM_USERS = "U045Z8N0ZQC"                    # Raf only, like his other Lucy DMs

_WE = re.compile(r"^\s*WE\s+(\d{1,2})\.(\d{1,2})\s*$", re.I)


class Rows(NamedTuple):
    org_total: int
    org_pct: int
    other: int
    org_all: int
    sci_programs: int
    org_programs: int
    programs_pct: int


class OrgWeek(NamedTuple):
    total: int          # the campaigns SCI has too
    programs: int       # Fiber + NDS
    other: int          # everything else on the board


def find_rows(grid: List[List[str]]) -> Rows:
    """The five label rows, below 'Total Units'. Matched loosely, so fixing a
    typo in a label does not break the fill."""
    start = scf.total_row(grid)
    if start is None:
        raise KeyError(f"no {scf.TOTAL_ROW_LABEL!r} row on the tab")
    got: Dict[str, int] = {}
    for r in range(start, len(grid)):
        # Brackets come and go in the hand-typed labels.
        a = scf.norm(re.sub(r"[()]", " ", grid[r][0] if grid[r] else ""))
        if a.startswith("alphalete org total units"):
            key = "org_programs" if "only" in a else "org_total"
        elif a.startswith("alphalete org %"):
            key = "org_pct"
        elif a.startswith(OTHER_START):
            key = "other"
        elif a.startswith(ALL_START):
            key = "org_all"
        elif a.startswith("sci at&t fiber"):
            key = "sci_programs"
        elif a.startswith("% of alphalete org"):
            key = "programs_pct"
        else:
            continue
        got.setdefault(key, r + 1)
    missing = [f for f in Rows._fields if f not in got]
    if missing:
        raise KeyError(f"label row(s) not found below 'Total Units': {missing}")
    return Rows(**got)


def add_labels(grid: List[List[str]]) -> List[dict]:
    """Put our two labels in the empty rows under the org %, the first time
    only. Edits `grid`; returns the cells to write."""
    names = [scf.norm(r[0] if r else "") for r in grid]
    at = next((i for i, n in enumerate(names)
               if n.startswith("alphalete org %")), None)
    if at is None:
        raise KeyError("no 'Alphalete org % of sales' row on the tab")
    out = []
    for label, start in ((OTHER_LABEL, OTHER_START), (ALL_LABEL, ALL_START)):
        have = next((i for i, n in enumerate(names) if n.startswith(start)), None)
        if have is not None:
            at = have
            continue
        at += 1
        if at >= len(grid) or any((c or "").strip() for c in grid[at]):
            raise KeyError(f"row {at + 1} is not empty, no room for {label!r}")
        grid[at][0] = label
        out.append({"range": f"A{at + 1}", "values": [[label]]})
    return out


def board_weeks(header: List[str], today: dt.date) -> Dict[dt.date, int]:
    """{week-ending Sunday: 0-based column}. Newest first and no year in the
    text, so the year comes from walking back: each week is older than the one
    before it."""
    out: Dict[dt.date, int] = {}
    prev: Optional[dt.date] = None
    for c, cell in enumerate(header):
        m = _WE.match(cell or "")
        if not m:
            continue
        mo, d = int(m.group(1)), int(m.group(2))
        limit = prev or today + dt.timedelta(days=8)
        for y in (limit.year, limit.year - 1):
            try:
                w = dt.date(y, mo, d)
            except ValueError:
                continue
            if w < limit:
                out[w] = c
                prev = w
                break
    return out


def read_board(grid: List[List[str]], today: dt.date) -> Dict[dt.date, OrgWeek]:
    """The org's units per week, off the leaderboard at the top of the board."""
    top = next((i for i, r in enumerate(grid)
                if r and scf.norm(r[0]) == BOARD_CORNER
                and any(_WE.match(c or "") for c in r)), None)
    if top is None:
        raise KeyError(f"no leaderboard header on {BOARD_TAB!r}")
    total = None
    sections: Dict[str, List[str]] = {}
    current = None
    for r in grid[top + 1:]:
        a = scf.norm(r[0] if r else "")
        if a == ALL_TOTALS:
            total = r
        elif a in SCI_SECTIONS:
            current = a
        elif a == "totals" and current:
            sections.setdefault(current, r)
            current = None
        if total is not None and len(sections) == len(SCI_SECTIONS):
            break
    if total is None or len(sections) != len(SCI_SECTIONS):
        raise KeyError(f"{BOARD_TAB!r}: found ALL TOTALS={total is not None}, "
                       f"sections={sorted(sections)}")

    def num(row, c):
        return scf._as_int(row[c]) if c < len(row) else None

    out: Dict[dt.date, OrgWeek] = {}
    for w, c in board_weeks(grid[top], today).items():
        t = num(total, c)
        parts = [num(sections[s], c) for s in PROGRAM_SECTIONS]
        if t and all(p is not None for p in parts):
            # Verizon is blank before it started (10/2026): that is a 0.
            same = sum(num(sections[s], c) or 0 for s in SCI_SECTIONS)
            out[w] = OrgWeek(same, sum(parts), t - same)
    return out


def plan(grid: List[List[str]], board: Dict[dt.date, OrgWeek]) -> tuple:
    """-> ([{range, values}], [weeks written], [weeks the board doesn't have])"""
    rows = find_rows(grid)
    camp = scf.campaign_rows(grid)
    tr = scf.total_row(grid)
    sci = [camp[k] for k in SCI_PROGRAM_ROWS]
    updates, weeks, absent = [], [], []
    for sat, col in sorted(scf.week_columns(grid).items(), reverse=True):
        if any(not scf._as_int(scf._existing(grid, r, col)) for r in sci):
            continue
        blank = [f for f in Rows._fields
                 if not scf._existing(grid, getattr(rows, f), col)]
        if not blank:
            continue
        org = board.get(sat + dt.timedelta(days=1))
        if org is None:
            absent.append(sat)
            continue
        c = scf.a1col(col)
        want = {
            "org_total": org.total,
            "org_pct": f"={c}{rows.org_total}/{c}{tr}",
            "other": org.other,
            "org_all": f"={c}{rows.org_total}+{c}{rows.other}",
            "sci_programs": "=" + "+".join(f"{c}{r}" for r in sci),
            "org_programs": org.programs,
            "programs_pct": f"={c}{rows.org_programs}/{c}{rows.sci_programs}",
        }
        updates += [{"range": f"{c}{getattr(rows, f)}", "values": [[want[f]]]}
                    for f in blank]
        weeks.append(sat)
    return updates, weeks, absent


def fill(sh, ws, today: dt.date, *, dry_run: bool) -> tuple:
    """Fill every blank week. -> ([weeks written], [weeks not on the board])"""
    from automations.recruiting_report.fill import _retry
    grid = _retry(ws.get_all_values)
    board_ws = _retry(lambda: sh.worksheet(BOARD_TAB))
    # The leaderboard is the top of a 2,600-row tab: read only that much.
    board = read_board(_retry(lambda: board_ws.get("A1:ZZ200")), today)
    labels = add_labels(grid)
    updates, weeks, absent = plan(grid, board)
    if updates:
        updates = labels + updates
    print(f"  org share: {len(weeks)} week(s), {len(updates)} cell(s) "
          f"{'planned' if dry_run else 'to write'}")
    for w in weeks[:4]:
        o = board[w + dt.timedelta(days=1)]
        print(f"    {w:%m/%d/%y}: org {o.total}, Fiber+NDS {o.programs}, "
              f"not in SCI {o.other}")
    if absent:
        print(f"    not on {BOARD_TAB!r}: "
              f"{', '.join(f'{w:%m/%d/%y}' for w in absent)}")
    if weeks and not dry_run:
        _retry(lambda: ws.batch_update(updates,
                                       value_input_option="USER_ENTERED"))
        rows = find_rows(grid)
        cols = scf.week_columns(grid)
        span = [cols[w] for w in weeks]
        a, b = scf.a1col(min(span)), scf.a1col(max(span))
        _retry(lambda: ws.batch_format(
            [{"range": f"{a}{getattr(rows, f)}:{b}{getattr(rows, f)}",
              "format": {"numberFormat": (
                  {"type": "PERCENT", "pattern": "0.0%"} if f.endswith("pct")
                  else {"type": "NUMBER", "pattern": "#,##0"})}}
             for f in Rows._fields]))
    return weeks, absent


def message(grid: List[List[str]], week: dt.date) -> str:
    """The DM for one week (the tab's Saturday), off the tab itself."""
    rows, tr, cols = find_rows(grid), scf.total_row(grid), scf.week_columns(grid)

    def read(w):
        c = cols.get(w)
        if c is None:
            return None
        v = [scf._as_int(scf._existing(grid, r, c)) for r in
             (rows.org_total, tr, rows.org_programs, rows.sci_programs)]
        if not all(v):
            return None
        return v + [scf._as_int(scf._existing(grid, rows.other, c)) or 0]

    now = read(week)
    if now is None:
        raise KeyError(f"WE {week:%m/%d/%y} is not filled on the tab")
    before = read(week - dt.timedelta(days=7))

    def line(name, org, sci, old):
        s = f"\u2022 {name}: *{org / sci:.1%}* ({org:,} of {sci:,} units)"
        return s + (f", prior week {old[0] / old[1]:.1%}" if old else "")

    return "\n".join([
        f"*Alphalete Org share of SCI sales, WE {week.month}/{week.day}*",
        line("All SCI campaigns", now[0], now[1], before and before[:2]),
        line("AT&T Fiber + NDS + Wireless", now[2], now[3],
             before and before[2:4]),
        f"\u2022 Not in SCI's numbers (Retail, Just Energy, BOX, Spectrum): "
        f"{now[4]:,} units",
        f"\u2022 Everything the org sold: *{now[0] + now[4]:,}* units",
    ])


def send(text: str, to: str = DM_USERS) -> None:
    # Lucy's xoxp USER token on the mini, same as slack_post.
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    ch = client.conversations_open(users=to)["channel"]["id"]
    if not client.chat_postMessage(channel=ch, text=text).get("ok"):
        raise RuntimeError("Slack did not take the DM")


def main(argv=None) -> int:
    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.sci_campaigns import run
    ap = argparse.ArgumentParser(description="DM one week's org share")
    ap.add_argument("--week", required=True, metavar="YYYY-MM-DD",
                    help="the tab's week column (a Saturday)")
    ap.add_argument("--post", action="store_true",
                    help="send it (default: print only)")
    ap.add_argument("--to", default=DM_USERS, help="Slack user id (tests)")
    ap.add_argument("--sandbox", action="store_true")
    args = ap.parse_args(argv)
    sh = open_by_key(run.SHEET_ID)
    ws = run._find_ws(sh, run.SANDBOX_TAB if args.sandbox else run.PROD_TAB)
    text = message(_retry(ws.get_all_values), dt.date.fromisoformat(args.week))
    print(text)
    if args.post:
        send(text, args.to)
        print("  sent")
    return 0


if __name__ == "__main__":
    sys.exit(main())
