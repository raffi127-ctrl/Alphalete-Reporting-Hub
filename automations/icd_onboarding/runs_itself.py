"""Which offices run their own onboarding board, so the Hub side stands down.

THE BOARD IS MOVING ONTO EACH OFFICE'S OWN MACHINE, one office at a time
(Megan, 2026-12-01: "I only want to start on Raf's"). For any one office there
must be exactly ONE runner. Two would walk the same OwnerVille and write the
same board from different computers -- the collision the profile lock exists
to stop, and worse, because a lock on one Mac means nothing on another.

SO THE BOX DECIDES AND THIS DEFERS. `eco_job.switch_on()` on the office's own
computer is the whole switch; `relay.onboarding_on()` reports it on every
relay, and the Hub-side runner skips an office that says it is armed. One
source of truth, so there is no window where both run and no gap where
neither does -- the handover happens the moment the box reports it, not when
somebody remembers to edit a list here.

"I COULD NOT LOOK" IS NOT "THE OFFICE HAS IT COVERED". An unreadable relay, a
missing tab, an agent older than the field: every one of those answers None,
and None means the Hub side KEEPS RUNNING the office. The two failures are not
equals -- a doubled pass writes the same answers twice, and a skipped one
leaves a board with no runner at all, which nobody would notice until a new
start had no paperwork.

THE STEP THE OFFICE CANNOT DO IS NEVER HANDED OVER. `sterling` reads ONE inbox
shared by every office, so it belongs wherever that password is and not on
forty machines (its own docstring says so). It stays on the Hub side for every
office, armed or not.
"""
from __future__ import annotations

from typing import Dict, Optional, Set

# Steps that stay on the Hub side whatever an office says, because they are
# not that office's work to do. See the module docstring.
NEVER_HANDED_OVER = ("sterling",)


def armed_offices(book=None, log=print) -> Set[str]:
    """Office keys whose OWN machine reports the board armed.

    Empty on any failure: the caller then runs everything, which is the safe
    direction. A machine that reports nothing about the switch is NOT armed as
    far as this is concerned.
    """
    try:
        from automations.icd_alerts import post as P
        from automations.recruiting_report.fill import open_by_key
    except Exception as e:  # noqa: BLE001
        log("  (cannot read who is armed: %s) -- running every office here"
            % type(e).__name__)
        return set()
    try:
        book = book or open_by_key(P.RELAY_SPREADSHEET_ID)
    except Exception as e:  # noqa: BLE001
        log("  (relay unreadable: %s: %s) -- running every office here"
            % (type(e).__name__, str(e)[:90]))
        return set()

    out: Set[str] = set()
    for tab, col in ((P.RELAY_TAB, P.COL_MACHINES),
                     (P.KNOCKS_TAB, P.KN_MACHINES)):
        # BOTH TABS, the same reason fleet_release reads both: an office with
        # no SaraPlus never writes a relay row at all.
        try:
            got = book.worksheet(tab).get_all_values()
        except Exception:  # noqa: BLE001 -- renamed tab, no access
            continue
        for row in got[1:]:
            if not row or not (row[P.COL_OFFICE] or "").strip():
                continue
            office = (row[P.COL_OFFICE] or "").strip().lower()
            for info in (P.machines_for(row, col) or {}).values():
                if (info or {}).get("onboarding_on") is True:
                    out.add(office)
    return out


def steps_for(office_key: str, steps, armed: Set[str]) -> list:
    """The step names the HUB side should still run for `office_key`.

    An armed office keeps only what it cannot do for itself.
    """
    names = [n for n, _ in steps] if steps and not isinstance(steps[0], str) \
        else list(steps or [])
    if (office_key or "").strip().lower() not in (armed or set()):
        return names
    return [n for n in names if n in NEVER_HANDED_OVER]
