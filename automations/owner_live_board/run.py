"""Owner Sales Board live fill -- an owner's Lucy ECO sales, written onto their
Google Sheet sales board through the day (Raf 2026-12-02: "Can we get LUCY ECO
to update the sales board live as sales come in?" -- first owner: Cyrus Wade).

WHERE THE NUMBERS COME FROM, spelled out:
  workbook 'Lucy Access App' (1_5YGHhZ…) -> tab 'ICD Relay' -> row Office=<relay_key>,
  Day=<today> -> column 'Sales JSON' = {REP: {Int, Int Up, DTV, NL}}
  (written by the owner's own Lucy ECO from their SaraPlus; read via
  automations.icd_sales_board.relay_read).

WHERE THEY GO:
  the board in config.json -> tab 'Sales Board' (Fiber Sales Board template
  layout) -> rep row by NAME in col B -> TODAY's day block -> Int | Int Up | DTV | NL.

SAFETY is the same as our own board's live fill (rep_sales_fill.board.plan_day):
  * Apps (a formula) and Roll Call are never written;
  * a day carrying a roll-call letter (T, RT, CR, STF ...) is left alone --
    only a plain X gives way to a real sale;
  * a cell holding a number is never blanked (a short reading is not proof
    nobody sold);
  * only TODAY's block, and only if the tab's date row says the tab IS this
    week (the day number under today's banner must equal today's date) --
    a tab nobody rolled yet is reported, never written.
  * a rep who sold but has no row is REPORTED, never added.

Writes only with --apply AND "apply": true for that board. --target <sheet id>
sends the writes to a sandbox copy instead (sandbox-first rule).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.rep_sales_fill import board as B

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "config.json"
DAY_ROW, DATE_ROW, SUB_ROW = 1, 2, 3


def load_config() -> List[Dict]:
    return json.loads(CONFIG.read_text(encoding="utf-8"))["boards"]


def _log(msg: str) -> None:
    print(msg, flush=True)


# --- the board ---------------------------------------------------------------

def normalize_banners(grid: List[List[str]]) -> List[List[str]]:
    """The template writes 'TUE'; rep_sales_fill.board knows 'TUES'. Copy the
    grid with row 1 normalized so day_blocks finds every day."""
    g = [list(r) for r in grid]
    if g:
        g[0] = ["TUES" if str(c).strip().upper() == "TUE" else c for c in g[0]]
    return g


def roster(grid, name_col: int) -> Dict[int, str]:
    """{row: name} from the first rep row down to the row above TOTALS."""
    out = {}
    for r in range(SUB_ROW + 1, len(grid) + 1):
        name = B.cell(grid, r, name_col).strip()
        if name.upper() == "TOTALS":
            break
        if name:
            out[r] = name
    return out


def _norm(s: str) -> str:
    t = re.sub(r"\(.*?\)", " ", str(s or ""))
    return " ".join(t.lower().split())


def match_rep(relay_name: str, rows: Dict[int, str],
              aliases: Dict[str, str]) -> Tuple[Optional[int], str]:
    """(row, note). Alias first, then exact, then one name's words all inside
    the other's ('SANJUANITA FAJARDO YANEZ' <-> 'Sanjuanita Yanez'). Two
    candidates is a question for a person: None, never a guess."""
    alias = {_norm(k): _norm(v) for k, v in (aliases or {}).items()}
    want = alias.get(_norm(relay_name), _norm(relay_name))
    norm = {r: _norm(n) for r, n in rows.items()}
    exact = [r for r, n in norm.items() if n == want]
    if len(exact) == 1:
        return exact[0], ""
    if len(exact) > 1:
        return None, "%r matches %d rows" % (relay_name, len(exact))
    toks = set(want.split())
    part = [r for r, n in norm.items()
            if toks and n and (toks <= set(n.split()) or set(n.split()) <= toks)
            and len(set(n.split()) & toks) >= 2]
    if len(part) == 1:
        return part[0], ""
    if len(part) > 1:
        return None, "%r matches %d rows by name words" % (relay_name, len(part))
    return None, "%r sold but has no row on the board" % relay_name


def week_ok(grid, cols: Dict[str, int], day: dt.date) -> Tuple[bool, str]:
    """The banner's date cell (row 2, over the day's Apps column = one left of
    Int) must read today's day-of-month."""
    first = min(cols.values())
    for c in (first - 1, first):
        raw = B.cell(grid, DATE_ROW, c).strip()
        if raw:
            try:
                ok = int(float(raw)) == day.day
            except ValueError:
                return False, "date cell %r is not a number" % raw
            return ok, ("" if ok else "tab shows day %s under %s, today is %s -- "
                        "tab not rolled to this week" % (raw, day.strftime("%a"), day.day))
    return False, "no date under today's banner"


def plan(grid, day: dt.date, sales: Dict[str, Dict[str, int]], name_col: int,
         aliases: Dict[str, str]) -> Tuple[List[Dict], List[str]]:
    g = normalize_banners(grid)
    cols = B.day_blocks(g).get(day.strftime("%A"))
    if not cols:
        return [], ["no %s block on the tab" % day.strftime("%A")]
    ok, why = week_ok(g, cols, day)
    if not ok:
        return [], [why]
    rows = roster(g, name_col)
    # Owner boards come with every day pre-typed as 0. For this run a typed 0
    # in today's cells is the same as blank -- otherwise every rep who has not
    # sold yet reads as "has a number, will not blank it".
    for r in rows:
        for c in cols.values():
            if r - 1 < len(g) and c - 1 < len(g[r - 1]) and \
                    str(g[r - 1][c - 1]).strip() in ("0", "0.0"):
                g[r - 1][c - 1] = ""
    updates, notes = [], []
    for name, metrics in sorted(sales.items()):
        row, note = match_rep(name, rows, aliases)
        if row is None:
            if any(metrics.get(m) for m in B.METRICS):
                notes.append(note)
            continue
        writes, day_notes = B.plan_day(g, row, cols, metrics, overwrite=True)
        notes.extend("%s: %s" % (rows[row], n) for n in day_notes)
        for _m, col, _cur, new in writes:
            updates.append({"range": _a1(row, col), "values": [[new]]})
    return updates, notes


def week_tab_title(titles: List[str], day: dt.date, prefix: str = "Sales Board") -> Optional[str]:
    """This week's board tab. Named like ours: 'Sales Board WE 12.6' (the
    week's SUNDAY); a bare 'Sales Board' is accepted when it is the only one
    (week_ok() still checks its dates before anything is written)."""
    sunday = day + dt.timedelta(days=(6 - day.weekday()))
    want = {"%d.%d" % (sunday.month, sunday.day), "%d/%d" % (sunday.month, sunday.day)}
    boards = [t for t in titles if t.strip().lower().startswith(prefix.lower())]
    for t in boards:
        m = re.search(r"(\d{1,2}[./]\d{1,2})\s*$", t.strip())
        if m and m.group(1) in want:
            return t
    bare = [t for t in boards if t.strip().lower() == prefix.lower()]
    return bare[0] if len(bare) == 1 else None


def _a1(row: int, col: int) -> str:
    letters, c = "", col
    while c > 0:
        c, rem = divmod(c - 1, 26)
        letters = chr(65 + rem) + letters
    return "%s%d" % (letters, row)


# --- one run -----------------------------------------------------------------

def run_board(cfg: Dict, day: dt.date, *, apply_writes: bool,
              target: Optional[str] = None) -> int:
    from automations.icd_sales_board import relay_read as RR
    from automations.recruiting_report.fill import open_by_key

    label = cfg["owner"]
    sales = (RR.read_all().get(cfg["relay_key"]) or {}).get(day)
    if not sales:
        _log("%s: no Lucy ECO reading for %s yet -- nothing to write" % (label, day))
        return 0
    sheet = target or cfg["sheet_id"]
    book = open_by_key(sheet)
    title = week_tab_title([w.title for w in book.worksheets()], day,
                           cfg.get("tab_prefix", "Sales Board"))
    if not title:
        _log("%s: no 'Sales Board WE %s' tab yet -- nothing written (week not rolled?)"
             % (label, (day + dt.timedelta(days=6 - day.weekday())).strftime("%m.%d")))
        return 0
    ws = book.worksheet(title)
    grid = ws.get_all_values()
    updates, notes = plan(grid, day, sales, cfg.get("name_col", 2),
                          cfg.get("aliases", {}))
    for n in notes:
        _log("%s: %s" % (label, n))
    write = apply_writes and (cfg.get("apply") or target)
    _log("%s: %d cell(s) to update%s%s" % (
        label, len(updates), "" if write else " (DRY RUN, nothing written)",
        " -> SANDBOX %s" % target if target else ""))
    for u in updates:
        _log("   %s -> %r" % (u["range"], u["values"][0][0]))
    if write and updates:
        ws.batch_update(updates, value_input_option="USER_ENTERED")
    return len(updates)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--owner", help="only this owner (as in config.json)")
    ap.add_argument("--day", help="YYYY-MM-DD (default: today, Central)")
    ap.add_argument("--apply", action="store_true", help="write (else dry run)")
    ap.add_argument("--target", help="sheet id of a SANDBOX copy to write instead")
    a = ap.parse_args(argv)
    if a.day:
        day = dt.date.fromisoformat(a.day)
    else:
        from zoneinfo import ZoneInfo
        day = dt.datetime.now(ZoneInfo("America/Chicago")).date()
    for cfg in load_config():
        if a.owner and cfg["owner"].lower() != a.owner.lower():
            continue
        try:
            run_board(cfg, day, apply_writes=a.apply, target=a.target)
        except Exception as e:                     # one owner never stops the next
            _log("%s: FAILED -- %s: %s" % (cfg["owner"], type(e).__name__, e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
