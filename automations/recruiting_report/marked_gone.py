"""ICDs Megan has marked gone, so Daily Focus stops raising an alert for them.

An ICD whose office AppStream refuses is almost always an ICD who left
(Megan, 2026-12-02: "if we don't have access they prob went away"). On
2026-12-16 she marked the Daily Focus alerts for these done ("mark these as
done so we stop looking into them"), and the alert opened again on the very
next run, because nothing in the report knew. This list is what it knows.

What it does: a name here that AppStream REFUSES is left out of the alert and
out of the run's failed list, so a run missing only these names is clean.

What it does NOT do:
  * a timeout, a pull error or an unmapped row still alerts, whoever it is;
  * if AppStream lets the office in again, the ICD is pulled as normal;
  * it never touches their tab or office-mapping.json (CLAUDE.md: only an
    actual shutdown does that).

Add a name with the date and why. Any tab's spelling works (case and spacing
are ignored), so list every spelling the alert has shown.
"""
from __future__ import annotations

from typing import Iterable, List, Tuple

MARKED_GONE = {
    # name (as the alert shows it): (date marked, why)
    "Lj Brown": ("2026-12-16", "AppStream refused; Megan marked the alert done"),
    "Jeremiah Minor": ("2026-12-16", "AppStream refused; Megan marked the alert done"),
    "Kyle Campas": ("2026-12-16", "AppStream refused; Megan marked the alert done"),
}


def _norm(name) -> str:
    return " ".join(str(name or "").split()).casefold()


_GONE = {_norm(n) for n in MARKED_GONE}


def is_gone(name) -> bool:
    return _norm(name) in _GONE


def split(names: Iterable[str]) -> Tuple[List[str], List[str]]:
    """(still to alert on, marked gone), each in the order given."""
    keep, gone = [], []
    for n in names:
        (gone if is_gone(n) else keep).append(n)
    return keep, gone
