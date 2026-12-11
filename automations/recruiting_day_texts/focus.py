"""The Daily Recruiting Focus picture, texted with the morning schedule.

Megan 2026-12-10, from Dana Iverson: she asked for her office's Daily Focus
numbers "so I dont have to sign into app stream every time", in the morning
with her other reports, by text. An office with `focus_tab` set on its
config row gets ONE more text each morning: a short line and the picture of
its own section (Current Week beside Last Week) off the Daily Recruiting
Focus workbook.

The picture is the SHEET, as the overnight fill left it. Nothing is pulled
here, so the only way this can be wrong is an old or empty tab; `check`
refuses both rather than text one (never a blank, never last week's board
passed off as this week's).
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import List, Optional, Sequence

# Section geometry is found by label, never by a fixed row: the section starts
# where col C reads "<owner>\nCurrent Week"; the row under "Monday" holds the
# day-of-month numbers.
LABEL_COL = 2          # col C, 0-indexed
DAY_COLS = range(3, 8)  # Mon..Fri of Current Week, 0-indexed (D..H)


def _cell(row: Sequence[str], i: int) -> str:
    return (row[i] if i < len(row) else "").strip()


def anchor(rows: Sequence[Sequence[str]], owner: str) -> Optional[int]:
    """0-indexed row of this owner's 'Current Week' header, or None."""
    want = owner.strip().lower()
    for i, r in enumerate(rows):
        c = _cell(r, LABEL_COL).lower()
        if "current week" in c and c.split("current week")[0].strip() == want:
            return i
    return None


def monday_of(day: dt.date) -> dt.date:
    return day - dt.timedelta(days=day.weekday())


def check(rows: Sequence[Sequence[str]], owner: str, day: dt.date) -> None:
    """Raise ValueError (in words a person can act on) unless the owner's
    section is on THIS week and has numbers in it."""
    a = anchor(rows, owner)
    if a is None:
        raise ValueError("no '%s' section on the Daily Focus tab" % owner)
    block = rows[a:a + 24]
    head = next((i for i, r in enumerate(block)
                 if _cell(r, LABEL_COL + 1).lower() == "monday"), None)
    if head is None or head + 1 >= len(block):
        raise ValueError("%s's section has no Monday..Friday header" % owner)
    shown = _cell(block[head + 1], LABEL_COL + 1)
    want = str(monday_of(day).day)
    if shown != want:
        raise ValueError(
            "%s's section still shows the week starting on the %s, not this "
            "week's Monday the %s -- the overnight fill did not reach it"
            % (owner, shown or "(blank)", want))
    filled = [c for r in block[head + 2:] for c in
              (_cell(r, i) for i in DAY_COLS) if c]
    if not filled:
        raise ValueError("%s's section has no numbers for this week" % owner)


def text(day: dt.date) -> str:
    """The line above the picture. M/D by hand -- %-m is not Windows-safe."""
    return "Daily Recruiting Focus Report %d/%d \U0001F4CA" % (day.month, day.day)


def picture(tab: str, owner: str, day: dt.date, out_dir: Path) -> Path:
    """Check the section, then export it. Raises rather than draw a bad one."""
    from automations.daily_focus_post import roster
    from automations.recruiting_report import fill, focus_shot
    sh = fill.open_by_key(roster.SPREADSHEET_ID)
    rows: List[List[str]] = fill._retry(sh.worksheet(tab).get_all_values)
    check(rows, owner, day)
    out = out_dir / ("%s-%s-focus.png" % (day, owner.lower().replace(" ", "-")))
    out.parent.mkdir(parents=True, exist_ok=True)
    return focus_shot.render_section(sh, tab, owner, out)
