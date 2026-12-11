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

# Every step an office's own machine can take, so an agent too old to NAME
# what it took can still be read as having taken all of them.
ALL = ("seed", "ownerville", "blueink", "contacts", "owner_submit", "no_shows")


def armed_offices(book=None, log=print) -> Set[str]:
    """Office keys whose OWN machine reports the board armed, for ANY step.

    Kept for callers that only need the yes/no. What each one has taken over
    is `armed_steps`, which is what `steps_for` reads.
    """
    return set(armed_steps(book=book, log=log))


def armed_steps(book=None, log=print) -> Dict[str, Set[str]]:
    """office key -> the step names that office's OWN machine has taken over.

    ONE STEP AT A TIME (Megan, 2026-12-01: "start on step 2 and make sure it's
    running then we move over step 3 .. so that we can check to make sure each
    one goes through and not all at once where there are a 100 glitches and I
    get lost"). An office is not armed or unarmed any more: it has taken over
    some steps and not others, and the Hub side runs exactly the rest.

    Empty on any failure: the caller then runs everything, which is the safe
    direction. A machine that reports nothing about the switch has taken over
    NOTHING as far as this is concerned.

    AN OLD AGENT THAT SAYS ONLY "ARMED" MEANS EVERY STEP, because that is what
    arming meant before steps were named, and a box armed yesterday must not
    quietly stop being deferred to.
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

    # NEWEST ROW WINS, PER MACHINE -- and that is the whole of this fix.
    # These tabs are APPEND-ONLY: a box that was armed on Monday still has
    # Monday's row saying so for ever. Reading every row and unioning them
    # meant `onboarding_on: False` could only ever be ignored -- a `continue`
    # never removes what an older True already added -- so an office could be
    # armed but never DISARMED from here.
    #
    # WHAT THAT COST (2026-12-11). raf's box was armed around the 2026.12.07
    # release, so the Hub stood down for all six steps; the box could not run
    # them either, because the board's entry point was not in its file set.
    # Both sides stood down and Blue Ink stopped on 12/07 with nothing said.
    # Switching the box off did not help, because four older rows still said
    # True. `fleet_release.machine_releases` already reads these same tabs
    # newest-row-wins; this one simply did not.
    #
    # LAST THING THE MACHINE SAID is what counts, scanning in tab order, which
    # is the same direction the rows are appended.
    latest: Dict[tuple, Dict] = {}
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
            for mid, info in (P.machines_for(row, col) or {}).items():
                latest[(office, str(mid))] = info or {}

    out: Dict[str, Set[str]] = {}
    for (office, _mid), info in latest.items():
        if (info or {}).get("onboarding_on") is not True:
            continue
        named = (info or {}).get("onboarding_steps")
        if named is None:
            # Armed, but too old to say which steps -> all of them.
            out.setdefault(office, set()).update(ALL)
        else:
            out.setdefault(office, set()).update(
                w for w in str(named).replace(",", " ").split() if w)
    return out


def steps_for(office_key: str, steps, armed) -> list:
    """The step names the HUB side should still run for `office_key`.

    `armed` is either the {office: {steps}} map from `armed_steps` or the plain
    set of office keys from `armed_offices`; a bare set means every step, which
    is what it meant before steps were named.

    WHAT THE OFFICE HAS TAKEN OVER COMES OFF, one step at a time, and
    everything else stays here. A step this office has NOT taken over is still
    run here even if its neighbours have moved -- that is the whole point of
    moving them one at a time.
    """
    names = [n for n, _ in steps] if steps and not isinstance(steps[0], str) \
        else list(steps or [])
    key = (office_key or "").strip().lower()
    if isinstance(armed, dict):
        gone = set(armed.get(key) or ())
    else:
        gone = set(ALL) if key in (armed or set()) else set()
    return [n for n in names
            if n in NEVER_HANDED_OVER or n not in gone]
