"""The LinkedIn calendar picture, drawn in the morning schedule text's look.

    LinkedIn Funnel  |  Tuesday, Dec 8
    From AppStream, as of Mon 7:00 PM
    1st Rounds | Total: 4    2nd Rounds | Total: 1    New Starts | Total: 0
    Time       Interviews    Time       Interviews    Time   Name
    9:00 AM    1             8:45 AM    1             None
    ...

WHY NOT THE SCREENSHOT IT REPLACES. The post used to be a full-page grab of
AppStream's Weekly Calendar: every band of the week, phone numbers, Status
columns, tiny text. Megan, 2026-12-08: "it looks really hard to read. I like
the schedule that we send out via text more, that it's simple, clear, easy.
Let's recreate the LinkedIn one to be more like this."

IT BORROWS `recruiting_day_texts.render` RATHER THAN RESTATING IT -- the
renderer behind that text schedule -- so the two cannot drift apart: same
navy header bars, same grey sub-header, same zebra rows, same 2x draw.

NEW STARTS: `data['starts']` is None when the First Day of Training band
could not be read cleanly. The column is then left OFF rather than printed
as "None" -- an empty list is a proven zero, a failed read is not.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw

from automations.daily_focus_post import schedule
from automations.recruiting_day_texts import render as RD


def _slot_rows(slots: Dict[str, int]) -> List[Tuple[str, int]]:
    """[(time, n)] in clock order; a booking with no time reads 'No time'."""
    return [("No time" if t == "?" else t, n)
            for t, n in sorted(slots.items(), key=lambda kv: schedule._sort_key(kv[0]))
            if n]


def _start_rows(starts) -> Tuple[List[str], List[float], List[Tuple[str, ...]]]:
    """(columns, widths, rows) for the New Starts table -- a Time column only
    when at least one start has a time, like the morning picture."""
    ordered = sorted(starts, key=lambda p: (schedule._sort_key(p[0] or "?"), p[1]))
    if any(t for t, _ in ordered):
        return (["Time", "Name"], [0.32, 0.68],
                [(t or "—", n) for t, n in ordered])
    return ["Name"], [1.0], [(n,) for _, n in ordered]


def draw(day: dt.date, label: str, data: Dict, out: Path,
         as_of: str = "") -> Path:
    """`data` = one office from schedule.read(..., starts=True). Writes and
    returns the PNG."""
    tot = data.get("totals") or {}
    first = _slot_rows(data.get("first") or {})
    second = _slot_rows(data.get("second") or {})
    starts: Optional[list] = data.get("starts")

    S = RD.S
    pad, colw, gap, rh = 24 * S, 300 * S, 24 * S, 34 * S
    ncol = 3 if starts is not None else 2
    width = pad * 2 + colw * ncol + gap * (ncol - 1)
    rows = max(len(first), len(second), len(starts or ()), 1)
    height = pad + 60 * S + (2 + rows) * rh + pad
    img = Image.new("RGB", (width, height), RD.BG)
    d = ImageDraw.Draw(img)
    d.text((pad, pad), "%s Funnel  |  %s" % (label, RD.fmt_day(day)),
           font=RD._font("bold", 22), fill=RD.INK)
    d.text((pad, pad + 32 * S),
           "From AppStream" + (", as of %s" % as_of if as_of else ""),
           font=RD._font("reg", 14), fill=RD.MUTED)
    top = pad + 60 * S
    bottoms = [
        RD._table(d, pad, top, colw,
                  "1st Rounds  |  Total: %d" % tot.get("first", 0),
                  ["Time", "Interviews"], [0.5, 0.5], first, "None booked"),
        RD._table(d, pad + colw + gap, top, colw,
                  "2nd Rounds  |  Total: %d" % tot.get("second", 0),
                  ["Time", "Interviews"], [0.5, 0.5], second, "None booked"),
    ]
    if starts is not None:
        cols, widths, srows = _start_rows(starts)
        bottoms.append(RD._table(d, pad + 2 * (colw + gap), top, colw,
                                 "New Starts  |  Total: %d" % len(starts),
                                 cols, widths, srows, "None"))
    img = img.crop((0, 0, width, max(bottoms) + pad))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out
