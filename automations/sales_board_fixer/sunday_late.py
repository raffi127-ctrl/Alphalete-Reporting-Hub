"""Sunday's sales typed on the NEW week's tab go back to the week that closed.

Eve 2026-12-14: every owner's new tab is there by Monday 6:30 (week_tab.py), and
their people type Sunday on Monday morning. A sale in the SUN column of a week
whose Sunday has not come yet can only be the Sunday that just closed: Lucy
moves it to last week's tab and then corrects what this week's tab says about
last week (LAST WEEK'S TOTALS, PRIOR, the history line).

A rep moves whole or not at all. Nothing is added up or written over: if last
week's tab already says something else for that rep on Sunday, or the rep is not
on it exactly once, both tabs stay as they are and Eve gets a DM. The same
number on both tabs was typed twice: it only comes off the new one. Texts on
the new Sunday (x, OFF, T) are a planned day off and stay.

Runs with the owners' week tab agent (every 30 minutes on Monday until 13:30
CT) and with the owners' fixer every morning. Never on a Sunday: that day the
column is really today's.

    python -m automations.sales_board_fixer.sunday_late                 # preview
    python -m automations.sales_board_fixer.sunday_late --apply [--owner Cody]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from typing import Dict, List, Optional, Tuple

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001 -- Windows console, best effort
    pass

from automations.alphalete_sales_board.week_roll import base_name
from automations.sales_board_fixer import checks as K
from automations.sales_board_fixer import run as R
from automations.sales_board_fixer import week_tab as W

NOT_SALES = {"apps", "units", "total", "roll call"}
TOLD_FILE = R.OUT_DIR / "sunday_late_told.json"


def _num(v) -> Optional[float]:
    return float(str(v).replace(",", "")) if K._typed_number(v) and "%" not in str(v) and "$" not in str(v) else None


def _blank(v) -> bool:
    return str(v if v is not None else "").strip() == "" or _num(v) == 0


def _sunday(grid) -> Dict[str, int]:
    """Sunday's {header: column}: as wide as Monday's block and only headers
    Monday has too -- after Sunday come trainer, status, '# Days Worked' with
    no banner of their own. The banner says 'SUN' or 'Sunday' (Atef)."""
    lay = K.layout(grid)
    starts: Dict[int, int] = {}
    for c, x in enumerate(grid[lay.day_row - 1], 1):
        off = W.DAY_ABBR.get(str(x).strip().upper())
        if off is not None:
            starts.setdefault(off, c)
    if not {0, 1} <= set(starts):
        return {}
    width = starts[1] - starts[0]
    # by position, and the banner has to agree: Vincent's 12.13 says 'SUN' over
    # Saturday too, and the first 'SUN' would put Sunday's sale on Saturday
    sunday = starts[0] + 6 * width
    if W.DAY_ABBR.get(str(W._cell(grid, lay.day_row, sunday)).strip().upper()) != 6:
        return {}

    def heads(c0):
        out: Dict[str, int] = {}
        for c in range(c0, c0 + width):
            h = " ".join(str(W._cell(grid, lay.sub_row, c)).split()).lower()
            if h:
                out.setdefault(h, c)
        return out
    mon = heads(starts[0])
    sun = {h: c for h, c in heads(sunday).items() if h in mon}
    for h, c in mon.items():       # Vincent's 12.13: Sunday's headers were wiped
        at = sunday + c - starts[0]
        if h not in sun and not str(W._cell(grid, lay.sub_row, at)).strip():
            sun[h] = at
    return sun


def _rows(grid) -> Dict[str, List[int]]:
    first, last = K.block_rows(grid)
    nc = K.layout(grid).name_col
    out: Dict[str, List[int]] = {}
    for r in range(first, last + 1):
        k = " ".join(base_name(W._cell(grid, r, nc)).split()).upper()
        if k:
            out.setdefault(k, []).append(r)
    return out


def plan(new, old) -> Tuple[List[dict], List[str]]:
    """(moves, what a person has to look at). `new` / `old` = the two tabs read
    as formulas. A move: {"name", "put": {a1 on the old tab: v}, "clear":
    {a1 on the new tab: v}, "sales": text}."""
    cols, rows = _sunday(new), _rows(new)
    todo = {}
    for name, rs in rows.items():
        for r in rs:
            sales = {h: W._cell(new, r, c) for h, c in cols.items()
                     if h not in NOT_SALES and (_num(W._cell(new, r, c)) or 0) != 0}
            if sales:
                todo[(name, r)] = sales
    if not todo:
        return [], []
    old_cols, old_rows = _sunday(old), _rows(old)
    moves, ask = [], []
    for (name, r), sales in todo.items():
        text = ", ".join("%s %s" % (h, v) for h, v in sales.items())
        hits = old_rows.get(name, [])
        if len(hits) != 1 or len(rows[name]) != 1:
            ask.append("%s (%s): %s" % (name, text, "not on last week's tab" if not hits
                                        else "more than one row with that name"))
            continue
        to = hits[0]
        put, clear, clash = {}, {}, []
        apps = next((old_cols[h] for h in ("apps", "units") if h in old_cols), 0)
        if apps and not str(W._cell(old, to, apps)).startswith("=") and not _blank(W._cell(old, to, apps)):
            clash.append("last week's Sunday says %s" % W._cell(old, to, apps))
        for h, v in sales.items():
            have = W._cell(old, to, old_cols[h]) if h in old_cols else None
            if have is None:
                clash.append("last week's tab has no '%s' column" % h)
            elif _blank(have):
                put[K.col_letter(old_cols[h]) + str(to)] = v
            elif _num(have) != _num(v):
                clash.append("last week's Sunday already has %s %s" % (h, have))
            clear[K.col_letter(cols[h]) + str(r)] = v
        if clash:
            ask.append("%s (%s): %s" % (name, text, "; ".join(clash)))
            continue
        if "roll call" in cols and "roll call" in old_cols:
            call = W._cell(new, r, cols["roll call"])
            if str(call).strip() and not str(W._cell(old, to, old_cols["roll call"])).strip():
                put[K.col_letter(old_cols["roll call"]) + str(to)] = call
                clear[K.col_letter(cols["roll call"]) + str(r)] = call
        moves.append({"name": name, "put": put, "clear": clear, "sales": text})
    return moves, ask


def week_titles(meta, o: dict, today: dt.date) -> Tuple[Optional[str], Optional[str]]:
    """(this week's tab, last week's) as this owner names them."""
    want = R.week_sunday(today)
    nm = W.naming(o)
    weeks: Dict[dt.date, str] = {}
    for s in meta["sheets"]:
        p = s["properties"]
        d = None if p.get("hidden") else W.tab_date(p["title"], today, nm)
        if d:
            weeks.setdefault(d, p["title"])
    return weeks.get(want), weeks.get(want - dt.timedelta(days=7))


def _read(sh, titles) -> List[list]:
    got = sh.values_batch_get(["'%s'" % t.replace("'", "''") for t in titles],
                              params={"valueRenderOption": "FORMULA"})["valueRanges"]
    return [g.get("values", []) for g in got]


def _put(ws, cells: Dict[str, object]) -> None:
    if cells:
        ws.batch_update([{"range": a, "values": [[v]]} for a, v in cells.items()],
                        value_input_option="RAW")


def do_owner(sh, o: dict, today: dt.date, apply: bool) -> Tuple[List[str], List[str]]:
    """(lines of what moved, lines a person has to look at)."""
    if today.weekday() == 6:
        return [], []
    meta = sh.fetch_sheet_metadata({"fields": "sheets(properties(sheetId,title,index,hidden))"})
    new_t, old_t = week_titles(meta, o, today)
    if not new_t or not old_t:
        return [], []
    new, old = _read(sh, [new_t, old_t])
    if not K.is_board(new) or not K.is_board(old):
        return [], []
    moves, ask = plan(new, old)
    for m in moves:
        print("  %s: %s, '%s' -> '%s' %s" % (m["name"], m["sales"], new_t, old_t,
                                              m["put"] or "(already there)"))
    for x in ask:
        print("  ? " + x)
    if not moves or not apply:
        return [], ask
    # last week's tab first and read back; only then it leaves the new one, and
    # only what still says the same (the owner may be typing right now)
    _put(sh.worksheet(old_t), {a: v for m in moves for a, v in m["put"].items()})
    new2, old2 = _read(sh, [new_t, old_t])
    gone, done = {}, []
    for m in moves:
        ok = (all(_at(old2, a) == str(v) for a, v in m["put"].items())
              and all(_at(new2, a) == str(v) for a, v in m["clear"].items()))
        if ok:
            gone.update({a: "" for a in m["clear"]})
            done.append("%s: %s" % (m["name"], m["sales"]))
        else:
            ask.append("%s (%s): the cells changed while Lucy was moving them" % (m["name"], m["sales"]))
    _put(sh.worksheet(new_t), gone)
    if o.get("rolls_with") == "week_roll":      # Cy, Joe Logan
        from automations.alphalete_sales_board import week_roll
        week_roll.sync_closed_week(sh, today, True)
    else:
        W.resync(sh, today, True, o)
    return done, ask


def _at(grid, a1: str) -> str:
    col = "".join(ch for ch in a1 if ch.isalpha())
    return str(W._cell(grid, int(a1[len(col):]), R._col_of(a1)))


def owner_step(sh, o: dict, today: dt.date, apply: bool) -> None:
    """One owner, with the DM. Never stops the caller."""
    if not o.get("tab_name") and not o.get("new_week_tab"):
        return                                  # one undated board: no last week's tab
    try:
        done, ask = do_owner(sh, o, today, apply)
    except Exception as e:  # noqa: BLE001
        print("== %s: Sunday's late sales not checked (%s: %s)" % (o["name"], type(e).__name__, e))
        return
    if not apply:
        return
    try:
        told = json.loads(TOLD_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        told = {}
    week = R.week_sunday(today).isoformat()
    seen = told.get(week, [])
    fresh = [x for x in ask if o["name"] + "|" + x not in seen]
    if not done and not fresh:
        return
    text = "%s's sales board: Sunday's sales were typed on the new week's tab." % o["name"]
    if done:
        text += "\nMoved to last week's tab, totals corrected:\n" + "\n".join("- " + x for x in done)
    if fresh:
        text += "\nNot moved, please check:\n" + "\n".join("- " + x for x in fresh)
    try:
        if R._dm_eve(text):
            TOLD_FILE.parent.mkdir(parents=True, exist_ok=True)
            TOLD_FILE.write_text(json.dumps({week: seen + [o["name"] + "|" + x for x in fresh]},
                                            indent=1), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        print("! DM to Eve failed: %s" % e)


def owner_today(o: dict) -> dt.date:
    from zoneinfo import ZoneInfo
    return dt.datetime.now(ZoneInfo(o.get("tz", "America/Chicago"))).date()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--owner")
    ap.add_argument("--sheet", help="test copy: use this sheet id (needs --owner)")
    ap.add_argument("--today", help="YYYY-MM-DD, for a test")
    a = ap.parse_args(argv)
    if a.sheet and not a.owner:
        ap.error("--sheet needs --owner")
    for o in json.loads(R.OWNERS_FILE.read_text(encoding="utf-8"))["owners"]:
        if not o.get("tab_name") and not o.get("new_week_tab"):
            continue
        if a.owner and a.owner.lower() not in o["name"].lower():
            continue
        today = dt.date.fromisoformat(a.today) if a.today else owner_today(o)
        print("== %s" % o["name"])
        if a.sheet:
            print(do_owner(R._book(a.sheet), o, today, a.apply))
            continue
        try:
            sh = R._book(o["sheet_id"])
        except Exception as e:  # noqa: BLE001
            print("  could not open (%s)" % type(e).__name__)
            continue
        owner_step(sh, o, today, a.apply and o.get("apply", False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
