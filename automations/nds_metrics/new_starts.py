"""NDS new starts for the week: name + orientation date (Carlos 2026-12-14:
"Can you get me a screenshot of all the NDS new starts scheduled to start this
week" ... "Just the name and the orientation date. Post on the NDS metrics
thread").

Read off the Vantura 'Daily Update' tab: rows whose Campaign is NDS and whose
Orientation Date falls Monday..Sunday of the given day's week. Columns are found
by their header text, never by position (the tab's columns move).
ON_REQUEST section of nds_metrics: `rerun nds_metrics --only nds_new_starts`.
"""
from __future__ import annotations  # Lucy 2 runs Python 3.9

import datetime as dt
import re
from pathlib import Path
from typing import List, Optional, Tuple

VANTURA_SHEET_ID = "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"
TAB = "Daily Update"


def _norm(s) -> str:
    return " ".join(str(s or "").split()).lower()


def parse_date(s) -> Optional[dt.date]:
    m = re.match(r"\s*(\d{1,2})/(\d{1,2})/(\d{2,4})", str(s or ""))
    if not m:
        return None
    y = int(m.group(3))
    y = y + 2000 if y < 100 else y
    try:
        return dt.date(y, int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None


def week_of(day: dt.date) -> Tuple[dt.date, dt.date]:
    mon = day - dt.timedelta(days=day.weekday())
    return mon, mon + dt.timedelta(days=6)


def starts_for_week(grid: List[List[str]], day: dt.date,
                    campaign: str = "NDS") -> List[Tuple[str, dt.date]]:
    """[(name, orientation date)] for `campaign` in the week holding `day`,
    sorted by date then name."""
    hdr = [_norm(c) for c in grid[0]]

    def col(*names):
        for n in names:
            if n in hdr:
                return hdr.index(n)
        raise RuntimeError("Daily Update has no %r column" % (names[0],))
    i_name, i_camp, i_ori = col("name"), col("campaign"), col("orientation date")
    lo, hi = week_of(day)
    out = []
    for row in grid[1:]:
        row = list(row) + [""] * (max(i_name, i_camp, i_ori) + 1)
        if _norm(row[i_camp]) != _norm(campaign):
            continue
        d = parse_date(row[i_ori])
        name = " ".join(str(row[i_name]).split())
        if d and lo <= d <= hi and name:
            out.append((name, d))
    out.sort(key=lambda t: (t[1], t[0].lower()))
    return out


def build(today: dt.date, out_path: Path, log=print) -> Path:
    from automations.b2b_metrics.rep_boards import render_table_png
    from automations.recruiting_report.fill import open_by_key, _retry
    ws = open_by_key(VANTURA_SHEET_ID).worksheet(TAB)
    grid = _retry(lambda: ws.get("A1:V6000"))
    rows = starts_for_week(grid, today)
    lo, hi = week_of(today)
    table = [(name, "", False, {"Orientation Date": {"rate": d.strftime("%a %-m/%-d"), "color": ""}})
             for name, d in rows]
    title = "NDS NEW STARTS — WEEK OF %s (%d)" % (lo.strftime("%-m/%-d"), len(rows))
    sub = "Orientation %s – %s, from the Daily Update" % (lo.strftime("%a %-m/%-d"),
                                                          hi.strftime("%a %-m/%-d"))
    log("[nds] new starts week of %s: %d" % (lo, len(rows)))
    return render_table_png(title, sub, ["Orientation Date"], table, Path(out_path))
