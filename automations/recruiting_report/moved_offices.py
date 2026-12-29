"""An owner who is moving to a NEW AppStream office: read the new one as soon
as it has numbers, the old one until then.

WHY (Eve, 2026-12-29). Coel Reif got a new AppStream (24066 Southpeak) and the
mapping was pointed at it on 12/21, but he was still recruiting in the old one
(23171 Tally): 24066 read 0 for every week while 23171 had 106 first interviews
booked. The Focus Report would have filled his tab with zeros. Eve: "justo antes
de correr ese reporte, que mire, y si tiene numeros en la cuenta nueva que use
la nueva."

The choice is made PER WEEK, at read time, so old weeks keep coming from the
office he worked in back then and nobody has to flip anything on the day he
moves. "Has numbers" = at least one first interview booked that week. A stray
email does not count: 24066 had received exactly 1 with nobody recruiting in it.

The mapping files hold the NEW office. Drop the entry once the old one closes.
"""
from __future__ import annotations

from typing import Callable, Dict

#: new office id -> the old one it replaces
MOVED_FROM: Dict[str, str] = {
    "24066": "23171",       # Coel Reif: Tally -> Southpeak (Dec 2026)
}

_KEY = "first_booked"


def has_numbers(metrics) -> bool:
    """Weekly metrics ({key: n}) or daily ones ({key: {day: n}})."""
    v = (metrics or {}).get(_KEY)
    if isinstance(v, dict):
        return any((n or 0) > 0 for n in v.values())
    return (v or 0) > 0


def unreadable(metrics) -> bool:
    """The page came back without the row at all. That is a bad read, not an
    empty office, so it must never be taken as "he is not using it yet"."""
    if not metrics:
        return False                    # {} = access denied, handled apart
    v = metrics.get(_KEY)
    if isinstance(v, dict):
        return all(n is None for n in v.values())
    return v is None


def read(office_id: str, fetch: Callable[[str], dict], label: str = "",
         log=print) -> dict:
    """`fetch(office_id)` for an ordinary office; new-then-old for a moved one."""
    old = MOVED_FROM.get(str(office_id))
    new_data = fetch(office_id)
    if not old or has_numbers(new_data):
        if old:
            log(f"[moved office] {label}: using the new office {office_id}")
        return new_data
    if unreadable(new_data):
        return new_data
    old_data = fetch(old)
    if has_numbers(old_data):
        log(f"[moved office] {label}: new office {office_id} has no first "
            f"interviews yet, using the old one {old}")
        return old_data
    return new_data
