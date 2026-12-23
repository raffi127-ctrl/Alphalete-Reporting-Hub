"""The ALPHALETE NDS car rides on the Vantura master's 'Stations' tab, by label.

Carlos adds car-ride rows every few weeks ("There should always be 2 less rows
than there are leaders", 2026-09-04), and every fixed range that reads them goes
stale: on 2026-12-16 car_rides still read A5:F14 while the box ran to row 15,
the day it grew to 17 rows. So the box is found, never addressed: the first
header row with a 'Territory Leader' and 'Rep #n' columns, down to the row above
the 'Stations' title in column A.

No 'Stations' title before the next campaign = [] (the caller does nothing):
without that end the station grid below would read as car rides, and car_rides
would move those people in OwnerVille.
"""
from __future__ import annotations

import re
from typing import List, Optional, Tuple

READ_RANGE = "A1:F90"            # covers the NDS section at any size we'd use
_LEADER = re.compile(r"leader", re.I)
_RIDER = re.compile(r"rep\s*#?\s*\d+", re.I)
_PAST = ("verizon", "car rides", "weekly meeting plan")


def ride_box_span(values: List[list]) -> Optional[Tuple[int, int]]:
    """(header row index, index of the 'Stations' title row) or None."""
    rows = [["" if c is None else str(c) for c in (r or [])] for r in values or []]
    for i, hdr in enumerate(rows):
        if not (any(_LEADER.search(c) for c in hdr) and any(_RIDER.search(c) for c in hdr)):
            continue
        for k in range(i + 1, len(rows)):
            title = (rows[k][0] if rows[k] else "").strip().lower()
            if title == "stations":
                return i, k
            if title.startswith(_PAST):
                break
        return None
    return None


def ride_box(values: List[list]) -> List[List[str]]:
    """[header row, ride row, ride row, ...] as the sheet hands them back."""
    span = ride_box_span(values)
    if not span:
        return []
    rows = [["" if c is None else str(c) for c in (r or [])] for r in values or []]
    return rows[span[0]:span[1]]


def ride_grid(values: List[list]) -> List[List[str]]:
    """One row per car ride: the leader, then Rep #1..#n. Columns come off the
    header, so Territory Status and Notes are never read as a person."""
    box = ride_box(values)
    if not box:
        return []
    hdr = box[0]
    cols = [next(i for i, c in enumerate(hdr) if _LEADER.search(c))]
    cols += [i for i, c in enumerate(hdr) if _RIDER.search(c)]
    return [[r[i].strip() if i < len(r) else "" for i in cols] for r in box[1:]]
