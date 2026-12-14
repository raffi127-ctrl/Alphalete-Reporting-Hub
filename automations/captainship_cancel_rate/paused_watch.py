"""Tell us when a PAUSED owner starts selling again (Eve 2026-12-14).

captains.PAUSED_ICDS silences the daily "didn't fill" note for an owner Tableau
dropped while nobody knew if the office had closed. Silence alone would hide a
comeback, so each Cancel Rate run also reads their week on the ORG Sales Board:

  Alphalete ORG Sales Board -> "Fiber - New Internet" table
      -> the owner's row -> "RUNNING WEEK TOTALS"

At or over their number, ONE post a week goes to #claudecorrections. Read-only
on the board. An owner no longer on the board is simply not watched.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Optional

from automations.captainship_cancel_rate import captains as C

TABLE = "fiber - new internet"
TOTAL_COL = "running week totals"
STATE = (Path(__file__).resolve().parents[2] / "output" / "state"
         / "paused_owner_watch.json")


def _norm(s) -> str:
    return " ".join(str(s or "").split()).strip().lower()


def week_sales(grid: list, name: str) -> Optional[int]:
    """The owner's running-week New Internet total, or None if not on the board."""
    col, want = None, _norm(name)
    for row in grid:
        cells = [_norm(c) for c in row]
        if TOTAL_COL in cells:              # a daily table's header row
            col = cells.index(TOTAL_COL) if cells[0] == TABLE else None
        elif col is not None and want in cells[:2] and col < len(cells):
            try:
                return int(float(cells[col].replace(",", "") or 0))
            except ValueError:
                return None
    return None


def week_ending(today: dt.date) -> dt.date:
    """The Sunday of the week the board shows (it runs through yesterday)."""
    day = today - dt.timedelta(days=1)
    return day + dt.timedelta(days=6 - day.weekday())


def _read_board() -> list:
    from automations.org_sales_board import run as _org
    from automations.org_sales_board.tabs import BOARD_TAB
    from automations.recruiting_report import fill
    return fill.open_by_key(_org.SHEET_ID).worksheet(BOARD_TAB).get_all_values()


def _load() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 -- no state yet is normal
        return {}


def check(today: dt.date, *, grid: Optional[list] = None,
          dry_run: bool = False) -> list:
    """Post for every paused owner who is back. Returns [(name, sales)]."""
    if not C.PAUSED_ICDS:
        return []
    grid = _read_board() if grid is None else grid
    week, told, back = week_ending(today), _load(), []
    for key, bar in C.PAUSED_ICDS.items():
        name, sales = key.title(), week_sales(grid, key)
        print(f"  paused: {name} -- "
              + ("not on the ORG Sales Board" if sales is None else
                 f"{sales} new internet, WE {week:%m/%d} (posts at {bar})"))
        if sales is None or sales < bar or told.get(key) == week.isoformat():
            continue
        back.append((name, sales))
        if dry_run:
            continue
        from automations.day_orchestrator import notify
        sent = notify.post_alert(f"{name} is selling again", [
            f"*{name}* has {sales} new internet sales for the "
            f"week ending {week:%m/%d}.",
            "They are on pause in Captainship Cancel Rate because Tableau "
            "Metrics stopped listing them. If they are staying, ask for them to "
            "be put back on their captain's team in Tableau, then take them off "
            "PAUSED_ICDS (captainship_cancel_rate/captains.py).",
        ], tag="paused-owner", incident="finding-paused-owner-" + key.replace(" ", "-"),
            label=name, needs_human=True)
        if not sent:                        # not posted: try again tomorrow
            continue
        told[key] = week.isoformat()
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(told, indent=2), encoding="utf-8")
    return back


if __name__ == "__main__":
    # Look without posting: python -m automations.captainship_cancel_rate.paused_watch
    print(check(dt.date.today(), dry_run=True))
