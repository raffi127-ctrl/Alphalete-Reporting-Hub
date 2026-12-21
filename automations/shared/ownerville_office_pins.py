"""Knock-board names that are ONE ownerville office, not a person.

Everywhere else the ownerville impersonation finds an office by its OWNER's
name on the Office Access list (`_find_owner_and_impersonate`), and the first
row with that name wins. That breaks when:

  * the owner has TWO offices — Angel Padilla holds 22400 (Azul Connections
    Inc) and 23858 (Azul Connections Inc 2nd); a name search takes whichever
    row comes first, and
  * the board is for the person who RUNS one of them, not for the owner.

Rafael, 2026-09-23 (mail "daily knocks"): Shealey Miller manages under Angel
Padilla; she gets her own knocks board in his and Chan's captainship reports
plus the 9 PM mail. Shealey, 2026-09-24: "It's would be Azul connections 2nd"
-> office 23858.

A name listed here is searched by OFFICE NUMBER on the Office Access list, and
the identity check accepts the session only if it landed on that number — the
owner's other office is refused, same as any other wrong office.

Keys are the board spelling (EXTRA_KNOCK_OWNERS, owners.py, zones.py all use
it). Matching is case- and spacing-insensitive.
"""
from __future__ import annotations

import re
from contextlib import contextmanager
from typing import Dict, Optional

# board name -> ownerville office number
OFFICE_PINS: Dict[str, str] = {
    "Shealey Miller": "23858",   # Azul Connections Inc 2nd (owner: Angel Padilla)
    # Chan Park 2026-11-30: "His ownerville number is 24313". Owner nuevo:
    # se busca por numero para no depender de como lo escribe Office Access.
    "Jaden Prevost": "24313",
    # 2026-11-12/13: a NAME search for these two landed on Maxamad Aden's
    # 23066 three runs in a row (Colten's + Jairo's daily knocks). Their own
    # offices, from funnel_board/state/resolved_offices.json (2026-09-15).
    "Karrington Moody": "21757",
    "Justin Fermin": "23425",
}


# board name -> office number to use ONLY once ownerville has granted it.
# Unlike a pin, a missing or still-pending row is not a failure: the search
# goes on by name, exactly as before. For an owner who moved offices while the
# Office Access request for the new one is still waiting — the first run after
# the grant picks the new office up on its own, nobody has to push anything.
# The name check after impersonation still holds (same owner on both rows).
# Once the old office is gone, move the entry to OFFICE_PINS or drop it.
PREFERRED_OFFICES: Dict[str, str] = {
    # Coel Reif moved from Tally (23171) to Southpeak Management Group on
    # 2026-12-14; Tally reads 0 knocks since. Eve requested access to 24066
    # on 2026-12-21 ("Request Sent"); Coel approved it the same day.
    # Stays here (not OFFICE_PINS) while Tally 23171 is still listed.
    "Coel Reif": "24066",
}


def _key(name) -> str:
    return " ".join(str(name or "").lower().split())


_BY_KEY = {_key(k): v for k, v in OFFICE_PINS.items()}


# Pins that hold only while one report runs (scoped_pins). Empty otherwise.
_SCOPED: Dict[str, str] = {}


@contextmanager
def scoped_pins(pins: Dict[str, str]):
    """Inside this block `pins` win over OFFICE_PINS, and everything goes back
    afterwards. For a report that reads a person from a DIFFERENT office than
    the other reports do: Shealey Miller gave 24273 (Sapphire Marketing) for
    the Lumen Owners mail (Eve, 2026-11-03), while her captainship boards and
    the 9 PM mail stay on 23858."""
    saved = dict(_SCOPED)
    _SCOPED.update({_key(k): v for k, v in pins.items()})
    try:
        yield
    finally:
        _SCOPED.clear()
        _SCOPED.update(saved)


def preferred_office(name) -> Optional[str]:
    """The office to try first for `name` if it is granted, else None."""
    k = _key(name)
    for n, office in PREFERRED_OFFICES.items():
        if _key(n) == k:
            return office
    return None


def pinned_office(name) -> Optional[str]:
    """The office number `name` is pinned to, or None for a normal owner."""
    k = _key(name)
    return _SCOPED.get(k) or _BY_KEY.get(k)


# --- account-number FALLBACK for onboarded offices -------------------------
# A pin above REPLACES the name search. This only kicks in AFTER every name
# spelling has missed. Three new offices failed their first 9 PM knock board on
# a name the Office Access table spells differently — Jairo 9/29, Drew 9/28,
# Omar 10/26 ("Omar Mohammad" typed at onboarding, "Omar Mohamad" in
# ownerville) — and each one needed a code fix pushed to Lucy 3 while the board
# sat dark. Every onboarded office already carries its ownerville account
# number (`ov_account`, the Office Access table's first column), and a number
# does not have spellings. So a name that misses gets one more try by number
# before the board is given up, and the identity check accepts that number.
_ONBOARDED_FILES = (
    "automations/office_metrics/onboarded_offices.json",
    "automations/b2b_metrics/onboarded_offices.json",
)
_FALLBACK: Optional[Dict[str, str]] = None


def _digits(value) -> str:
    m = re.search(r"\d+", str(value or ""))
    return m.group(0) if m else ""


def _load_fallback(rows=None) -> Dict[str, str]:
    """{normalized name: account} from the onboarded offices. A name that maps
    to two DIFFERENT numbers is dropped — a guess between two offices is the
    exact mistake the identity check exists to stop."""
    if rows is None:
        import json
        from pathlib import Path
        root = Path(__file__).resolve().parents[2]
        rows = []
        for rel in _ONBOARDED_FILES:
            try:
                data = json.loads((root / rel).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            rows.extend(r for r in (data or []) if isinstance(r, dict))
    seen: Dict[str, set] = {}
    for r in rows:
        acct = _digits(r.get("ov_account"))
        if not acct:
            continue
        for field in ("knocks_office", "owner"):
            k = _key(r.get(field))
            if k:
                seen.setdefault(k, set()).add(acct)
    return {k: next(iter(v)) for k, v in seen.items() if len(v) == 1}


def account_fallback(name) -> Optional[str]:
    """The onboarded ownerville account number for `name`, or None. Used only
    once the name search has failed — never instead of it."""
    global _FALLBACK
    if _FALLBACK is None:
        _FALLBACK = _load_fallback()
    return _FALLBACK.get(_key(name))


def label_is_office(label, office_id: str) -> bool:
    """True when ownerville's office label ("Angel Padilla (23858 - Azul
    Connections Inc 2nd)") is on `office_id` — the number, as a whole token."""
    return bool(office_id) and re.search(
        r"(?<!\d)%s(?!\d)" % re.escape(office_id), str(label or "")) is not None
