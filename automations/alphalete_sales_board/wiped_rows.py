"""Daily watch: rep rows wiped by hand on our Sales Board (Eve 2026-11-30).

WHY. On 11/23, around noon, 31 reps of 'Sales Board WE 11.22' (the week that
had just closed) were wiped by a hand edit: name, numbers, formulas and color
gone, only the '#' in col B left. Nobody noticed for a week; the week's total
showed 260 apps instead of 438, and it took the version history to get them
back. Caught the next morning, the version history gets them back in minutes.

WHAT IT LOOKS FOR. In this week's and last week's 'Sales Board WE' tab, a row
inside the rep block (under the sub-header, above TOTALS) with NO name and NO
formula in the columns where the reps carry formulas. The spare rows at the
bottom are blank too, but they keep their formulas, so they are not flagged.

WHAT IT DOES. Reports only -- it never writes to the board. It DMs Eve (as
Lucy) the tab, the rows, and the reps that were on that tab at the previous
run and are not there any more (names kept in output/sales_board_wiped_rows/).
Nothing found = no DM.

    python -m automations.alphalete_sales_board.wiped_rows             # look, print, no DM
    python -m automations.alphalete_sales_board.wiped_rows --notify    # + DM Eve when found
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001 -- Windows console, best effort
    pass

from automations.alphalete_sales_board import config as C
from automations.alphalete_sales_board import week_roll as W
from automations.sales_board_fixer import checks as K

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "output" / "sales_board_wiped_rows" / "names.json"
# a column counts as "the reps' formula column" when at least this share of
# the named rows hold a formula there
FORMULA_SHARE = 0.8


def week_sundays(today: dt.date) -> List[dt.date]:
    """[this week's Sunday, last week's Sunday] (weeks end on Sunday)."""
    this = today + dt.timedelta(days=(6 - today.weekday()))
    return [this, this - dt.timedelta(days=7)]


def _cell(grid, r: int, c: int) -> str:
    return str(W._cell(grid, r, c) or "")


def formula_cols(formulas, rows: List[int], width: int) -> List[int]:
    """Columns (past the name) where most named rows carry a formula."""
    if not rows:
        return []
    out = []
    for c in range(1, width + 1):
        n = sum(1 for r in rows if _cell(formulas, r, c).startswith("="))
        if n >= FORMULA_SHARE * len(rows):
            out.append(c)
    return out


def wiped_rows(values, formulas) -> List[int]:
    """Rows of the rep block with no name and none of the reps' formulas."""
    first, last = K.block_rows(values)
    nc = K.layout(values).name_col
    named = [r for r in range(first, last + 1) if _cell(values, r, nc).strip()]
    width = max((len(x) for x in formulas[first - 1:last]), default=0)
    cols = [c for c in formula_cols(formulas, named, width) if c > nc]
    if not cols:
        return []                       # no formula pattern to judge by
    return [r for r in range(first, last + 1)
            if not _cell(values, r, nc).strip()
            and not any(_cell(formulas, r, c).startswith("=") for c in cols)]


def rep_names(values) -> List[str]:
    first, last = K.block_rows(values)
    nc = K.layout(values).name_col
    return [_cell(values, r, nc).strip() for r in range(first, last + 1)
            if _cell(values, r, nc).strip()]


def gone_since(before: List[str], now: List[str]) -> List[str]:
    have = {" ".join(n.split()).lower() for n in now}
    return [n for n in before if " ".join(n.split()).lower() not in have]


def message(found: Dict[str, dict]) -> str:
    lines = ["Sales Board: rep rows wiped by hand (no name, no formulas) -- "
             "check the version history before it gets older:"]
    for tab, f in found.items():
        lines.append("- %s: rows %s" % (tab, ", ".join(str(r) for r in f["rows"])))
        if f["gone"]:
            lines.append("  reps there at the last check, gone now (%d): %s"
                         % (len(f["gone"]), ", ".join(f["gone"])))
    return "\n".join(lines)


def load_state(path: Path = STATE) -> Dict[str, List[str]]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def save_state(state: Dict[str, List[str]], path: Path = STATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")


def check(book, today: dt.date, state: Dict[str, List[str]]) -> Dict[str, dict]:
    titles = [w.title for w in book.worksheets()]
    found = {}
    for sun in week_sundays(today):
        tab = W.find_tab(titles, W.BOARD_PREFIX, sun)
        if not tab:
            print("  %s: no tab yet" % W.tab_title(W.BOARD_PREFIX, sun))
            continue
        ws = book.worksheet(tab)
        values = ws.get_all_values()
        if not K.is_board(values):
            print("  %s: does not read as a sales board -- skipped" % tab)
            continue
        formulas = ws.get_all_values(value_render_option="FORMULA")
        rows = wiped_rows(values, formulas)
        names = rep_names(values)
        gone = gone_since(state.get(tab, []), names)
        print("  %s: %d reps, wiped rows: %s" % (tab, len(names), rows or "-"))
        if rows:
            found[tab] = {"rows": rows, "gone": gone}
            # keep the last good list, so tomorrow still says who was there
            state.setdefault(tab, names)
        else:
            state[tab] = names
    for t in list(state):
        if t not in titles:
            state.pop(t)
    return found


# --- owners' boards (Eve 2026-11-30: "que revise tambien a los dueños") -------
# Runs as a step of the owners' Salesboard Fixer, which already opens each
# owner's board every morning -- BEFORE the fixer writes (it may put formulas
# back on a blank row, which would hide the wipe). Owners' boards can carry
# blank rows by design (Isaiah's separator rows), so here the rule is relative:
# a tab is flagged only when it has MORE wiped-looking rows than at the last
# check. The first look at a tab only takes the baseline.
OWNERS_STATE = ROOT / "output" / "sales_board_wiped_rows" / "owners.json"


def _grids(sh, tabs: List[str], render: str) -> List[list]:
    """Every tab in one read, padded like get_all_values()."""
    from gspread.utils import fill_gaps
    res = sh.values_batch_get(["'%s'" % t.replace("'", "''") for t in tabs],
                              params={"valueRenderOption": render})
    return [fill_gaps(vr.get("values", [])) if vr.get("values") else []
            for vr in res["valueRanges"]]


def save_owners_state(state: Dict[str, dict]) -> None:
    OWNERS_STATE.parent.mkdir(parents=True, exist_ok=True)
    OWNERS_STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")


def owner_step(sh, owner: str, sheet_id: str, tabs: List[str],
               state: Dict[str, dict]) -> List[dict]:
    """Findings for one owner's board tabs; updates state in place.
    All tabs in two batch reads (2026-12-01): two reads PER TAB (Cyrus has 20)
    ran the read quota out and the 12/01 run hit its 90-min cap."""
    out = []
    if not tabs:
        return out
    values_all = _grids(sh, tabs, "FORMATTED_VALUE")
    formulas_all = _grids(sh, tabs, "FORMULA")
    for tab, values, formulas in zip(tabs, values_all, formulas_all):
        if not K.is_board(values):
            continue
        rows, names = wiped_rows(values, formulas), rep_names(values)
        key = "%s|%s" % (sheet_id, tab)
        prev = state.get(key)
        print("  %s · %s: %d reps, rows with no name/formulas: %d%s"
              % (owner, tab, len(names), len(rows), "" if prev else " (baseline)"))
        if prev and len(rows) > prev.get("wiped", 0):
            out.append({"owner": owner, "tab": tab, "rows": rows,
                        "gone": gone_since(prev.get("names", []), names)})
            # keep the last good names so tomorrow still says who was there
            state[key] = {"wiped": prev.get("wiped", 0), "names": prev.get("names", [])}
        else:
            state[key] = {"wiped": len(rows), "names": names}
    return out


def owner_message(found: List[dict]) -> str:
    lines = ["Salesboard Fixer: rows wiped by hand on owners' boards (no name, "
             "no formulas, more than yesterday) -- nothing was changed:"]
    for f in found:
        lines.append("- %s: %s rows %s" % (f["owner"], f["tab"],
                                           ", ".join(str(r) for r in f["rows"])))
        if f["gone"]:
            lines.append("  reps there yesterday, gone now (%d): %s"
                         % (len(f["gone"]), ", ".join(f["gone"])))
    return "\n".join(lines)


def owners_preview() -> int:
    """Each owner's board as the fixer step sees it today. No state, no DM."""
    from automations.sales_board_fixer import run as F
    owners = json.loads(F.OWNERS_FILE.read_text(encoding="utf-8"))["owners"]
    for o in owners:
        try:
            sh = F._book(o["sheet_id"])
            tabs = ([t for t in o["tabs"] if t in F._tabs(sh)] if o.get("tabs")
                    else F.owner_tabs(sh, o.get("boards", 1), o.get("week_end", False),
                                      o.get("newest_right", False), o.get("copy_tabs", False)))
            lanes = F.lane_tabs(sh, o.get("tabs"))
            owner_step(sh, o["name"], o["sheet_id"], [t for t in tabs if t not in lanes], {})
        except Exception as e:  # noqa: BLE001 -- one board never stops the rest
            print("  %s: could not read (%s: %s)" % (o["name"], type(e).__name__, str(e)[:80]))
    return 0


def tell_eve(text: str) -> None:
    try:
        from automations.shared import slack_metrics_post as smp
        from automations.sales_board_fixer.run import EVE_USER_ID
        client = smp._client()
        if "lucy" not in client.auth_test().get("user", "").lower():
            print("! this machine does not post as Lucy -- no DM")
            return
        ch = client.conversations_open(users=EVE_USER_ID)["channel"]["id"]
        client.chat_postMessage(channel=ch, text=text)
        print("  DM to Eve")
    except Exception as e:  # noqa: BLE001 -- the DM never hides the real exit code
        print("! DM to Eve failed: %s" % e)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--notify", action="store_true", help="DM Eve when rows are wiped")
    ap.add_argument("--sheet", help="test copy: this sheet id instead of the real board")
    ap.add_argument("--today", help="YYYY-MM-DD (default: today, Central)")
    ap.add_argument("--owners", action="store_true",
                    help="look at the owners' boards (as the fixer step would): prints only")
    a = ap.parse_args(argv)
    if a.owners:
        return owners_preview()
    if a.today:
        today = dt.date.fromisoformat(a.today)
    else:
        from zoneinfo import ZoneInfo
        today = dt.datetime.now(ZoneInfo("America/Chicago")).date()
    from automations.recruiting_report.fill import open_by_key
    book = open_by_key(a.sheet or C.SPREADSHEET_ID)
    print("Sales Board wiped-rows watch, today %s:" % today)
    state = {} if a.sheet else load_state()
    found = check(book, today, state)
    if not a.sheet:
        save_state(state)
    if not found:
        print("  OK -- nothing wiped")
        return 0
    text = message(found)
    print(text)
    if a.notify and not a.sheet:
        tell_eve(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
