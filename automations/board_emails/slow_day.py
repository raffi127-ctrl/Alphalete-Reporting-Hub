"""A low day is not always a half-loaded one: ask SaraPlus before holding.

2026-12-23: the Org Sales Board email and the B2B captainship emails were held
because B2B showed 17 on Tuesday vs 40 the Tuesday before. Tableau was fine --
one owner sold 0 and the other had a slow day, and SaraPlus said the same (20).
`short_sections` only sees the drop, so it cannot tell the two apart.

Each office's machine already relays its day's SaraPlus sales ("ICD Relay").
When EVERY owner in the section has a full read of that day, and the board has
at least MIN_SHARE of what SaraPlus counted, the day really was slow and the
email goes out. Anything less sure -- an owner with no read, an empty read, a
read taken before the day was over, a sheet that won't open -- keeps the hold.

Only sections where the two were checked to count the same thing are listed in
SECTIONS. B2B: week ending 12/20 Eveliz was 172 on the board, 173 in SaraPlus.
"""
from __future__ import annotations

import datetime as dt
import json
from typing import Callable, Dict, List, Optional, Sequence

SECTIONS = ("b2b",)
MIN_SHARE = 0.8
# First day of NUMBERS this applies to. 12/22's Org email was approved by hand
# while "short"; clearing that hold the same day would read as "the numbers came
# in" and mail the whole org an identical update.
FROM = dt.date(2026, 12, 23)


def _norm(name: str) -> str:
    return " ".join(str(name or "").lower().split())


def section_owners(g: Sequence[Sequence[str]], hr: int, end: int) -> List[str]:
    """The ranked owners of one daily section (rows `hr`..`end`, 1-based)."""
    return [str(row[1]).strip() for row in g[hr:end]
            if len(row) > 1 and str(row[0]).strip().isdigit()
            and str(row[1]).strip()]


def saraplus_sales(day: dt.date) -> Dict[str, int]:
    """{owner name, normalized: SaraPlus sales that day}. An owner is left out
    unless their machine read the day after it ended."""
    from automations.icd_alerts import offices as O
    from automations.icd_alerts import post as P
    from automations.recruiting_report.fill import open_by_key
    values = (open_by_key(P.RELAY_SPREADSHEET_ID).worksheet(P.RELAY_TAB)
              .get_all_values())
    head = [str(h).strip() for h in values[0]]
    c_office, c_day, c_at, c_sales = (head.index(h) for h in (
        "Office", "Day", "Received At", "Sales JSON"))
    offices = O.all_offices()
    out: Dict[str, int] = {}
    for row in values[1:]:
        if len(row) <= c_sales or P._day_key(row[c_day]) != day.isoformat():
            continue
        office = offices.get(str(row[c_office]).strip().lower())
        at = P._parse_received(str(row[c_at]).strip())
        if office is None or at is None or at.date() <= day:
            continue
        try:
            sales = json.loads(row[c_sales] or "{}")
        except ValueError:
            continue
        if not sales:       # nobody listed: a zero day or a failed read?
            continue
        out[_norm(office.owner)] = sum(
            P._apps(m, office.campaign) for m in sales.values())
    return out


def is_slow_day(section: str, owners: Sequence[str], total: int, day: dt.date,
                *, sales: Optional[Callable[[dt.date], Dict[str, int]]] = None,
                ) -> bool:
    """True only when SaraPlus confirms the board's low total. Never raises."""
    if _norm(section) not in SECTIONS or not owners or day < FROM:
        return False
    try:
        got = (sales or saraplus_sales)(day)
    except Exception as e:  # noqa: BLE001 -- can't confirm: keep the hold
        print(f"  (SaraPlus check skipped: {type(e).__name__}: {e})",
              flush=True)
        return False
    missing = [o for o in owners if _norm(o) not in got]
    if missing:
        print(f"  {section}: SaraPlus has no full read of {day} for "
              f"{', '.join(missing)} -- still held", flush=True)
        return False
    sara = sum(got[_norm(o)] for o in owners)
    ok = total >= sara * MIN_SHARE
    print(f"  {section}: {total} on the board, {sara} in SaraPlus on {day} -- "
          f"{'a slow day, not held' if ok else 'numbers missing, held'}",
          flush=True)
    return ok
