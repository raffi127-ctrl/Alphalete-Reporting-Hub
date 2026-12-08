"""The office's orientation table: which campaign and which room each sitting is.

Megan, 2026-12-07: "these are the campaigns for each time - mark the OBCL",
and "their start time is on applicant stream, whatever time they're
scheduled". Those two sentences are the whole chain this module closes:

    ApplicantStream calendar  ->  the time somebody is scheduled
    the Office Schedule tab   ->  what that time teaches, and where
    the OBCL                  ->  Campaign, Classroom, Location

WHY IT MATTERS MORE THAN THREE COLUMNS LOOK. `Campaign` is what
`shared.campaign.steps_for` reads to decide which boxes a row even has. A
blank cell keeps the AT&T ten, so on 2026-12-07 every one of Raf's 81 rows
read as AT&T and the seven Charter boxes were never ticked for any of the 22
Spectrum people on his board -- not "ticked late", never asked. Three blank
columns were costing 154 cells.

THE TABLE IS RE-READ, NEVER REMEMBERED. It changes week to week (on
2026-12-07: 12:00 Bas + Drew ATT, 12:30 Algemar + Willie ATT, 1:00 JD
Spectrum). A value cached from last week is worse than no value, because it
writes a wrong campaign into a cell nobody will look at again.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

TAB = "Office Schedule"

#: The Classroom dropdown is STRICT, and the table does not spell the leaders
#: the way the dropdown does. "Algemar goes in as Al" (Megan, 2026-12-07).
#: Anything not here goes in as the table writes it: a new leader must land
#: on the board rather than be silently dropped, even if somebody has to fix
#: the spelling once.
CLASSROOMS = ("Al", "Bas", "Aimee", "Drew", "JD", "MJ", "Safiya", "Willie")
LEADER_ALIASES = {"algemar": "Al"}

#: The strict Campaign dropdown's own spelling. The table writes "ATT"; the
#: board -- and `shared.campaign.says_spectrum` -- want "AT&T".
AT_T = "AT&T"
SPECTRUM = "Spectrum"


def normal_time(raw) -> str:
    """"12:30 PM", "12:30pm", " 12:30 " -> "12:30". One spelling to join on.

    AM/PM IS DROPPED ON PURPOSE. These are afternoon sittings written as
    "12:30" and "1:00" in the office's own table and, where AppStream says
    so at all, as "12:30 PM" on the calendar. Keeping the suffix would make
    two spellings of one sitting and join nothing.
    """
    t = " ".join(str(raw or "").split()).upper().replace(".", "")
    m = re.match(r"^(\d{1,2}):(\d{2})", t)
    if not m:
        return ""
    return "%d:%02d" % (int(m.group(1)), int(m.group(2)))


def campaign_word(raw) -> str:
    """"ATT"/"AT&T"/"att" -> "AT&T"; "Spectrum"/"Charter" -> "Spectrum".

    Returns "" for anything else rather than guessing. An unreadable cell is
    not a campaign ([[feedback_empty_means_proven_zero]]).
    """
    t = " ".join(str(raw or "").split()).lower().replace("&", "").replace("-", " ")
    t = " ".join(t.split())
    if t.startswith("spectrum") or t.startswith("charter"):
        return SPECTRUM
    if t.replace(" ", "").startswith("att"):
        return AT_T
    return ""


def classroom_word(raw) -> str:
    """The leader as the Classroom dropdown spells them."""
    t = " ".join(str(raw or "").split())
    if not t:
        return ""
    got = LEADER_ALIASES.get(t.lower())
    if got:
        return got
    for c in CLASSROOMS:
        if c.lower() == t.lower():
            return c
    return t          # a new leader: land it, do not drop it


def read_table(book, log=print) -> List[Dict]:
    """[{time, leader, room, campaign}] off the office's Office Schedule tab.

    Returns [] when the tab or its header is not there, and says so: an
    office that has not laid the table out is not an office whose sittings
    are all AT&T.
    """
    try:
        ws = book.worksheet(TAB)
    except Exception:                 # noqa: BLE001 -- no such tab
        log("  orientation: no %r tab on this workbook" % TAB)
        return []
    grid = ws.get_all_values()
    head = None
    for i, row in enumerate(grid[:10]):
        low = [" ".join(str(c or "").split()).lower() for c in row]
        if any(c.startswith("orientation") for c in low) and \
           any(c.startswith("teaching") for c in low):
            head = (i, low)
            break
    if head is None:
        log("  orientation: %r has no Orientation/Teaching header" % TAB)
        return []
    i, low = head

    def col(*starts):
        for n, c in enumerate(low):
            if any(c.startswith(s) for s in starts):
                return n
        return None
    ci = {"time": col("orientation"), "leader": col("leader"),
          "room": col("where"), "campaign": col("teaching")}
    out = []
    for row in grid[i + 1:]:
        row = list(row) + [""] * (len(low) + 1)
        t = normal_time(row[ci["time"]]) if ci["time"] is not None else ""
        if not t:
            # The table ends at the first row with no time -- what follows is
            # the day's counts, not another sitting.
            if out:
                break
            continue
        out.append({
            "time": t,
            "leader": classroom_word(row[ci["leader"]]) if ci["leader"] is not None else "",
            "room": " ".join(str(row[ci["room"]] or "").split()) if ci["room"] is not None else "",
            "campaign": campaign_word(row[ci["campaign"]]) if ci["campaign"] is not None else "",
        })
    log("  orientation: %d sitting(s) -- %s"
        % (len(out), ", ".join("%s %s" % (r["time"], r["campaign"] or "?")
                               for r in out)))
    return out


def campaign_by_time(table: List[Dict]) -> Dict[str, str]:
    """{time: campaign}. "Teaching" is per SLOT, not per leader.

    Megan, 2026-12-07: "they all teach both campaigns" -- so two leaders
    sharing 12:30 are both teaching whatever 12:30 teaches, and a slot whose
    rows disagree is left out rather than decided by row order.
    """
    seen: Dict[str, set] = {}
    for r in table:
        if r["campaign"]:
            seen.setdefault(r["time"], set()).add(r["campaign"])
    return {t: next(iter(c)) for t, c in seen.items() if len(c) == 1}


def leaders_by_time(table: List[Dict]) -> Dict[str, List[Dict]]:
    """{time: [{leader, room}, ...]} in the order the table lists them."""
    out: Dict[str, List[Dict]] = {}
    for r in table:
        if r["leader"] or r["room"]:
            out.setdefault(r["time"], []).append(
                {"leader": r["leader"], "room": r["room"]})
    return out


def split_evenly(names: List[str], seats: List[Dict]) -> Dict[str, Dict]:
    """Share one sitting's people between the leaders running it.

    THE TABLE DOES NOT SAY WHO GETS WHOM. On 2026-12-07 two leaders shared
    12:00 and two shared 12:30, and Megan accepted an even split in list
    order ("first half to the first leader listed") precisely because
    "anyone can re-pick from the dropdown". So this is a STARTING POINT that
    a person overrides, not an answer -- which is also why nothing here ever
    overwrites a cell somebody has already filled.
    """
    if not seats:
        return {}
    out: Dict[str, Dict] = {}
    n = len(names)
    k = len(seats)
    for i, who in enumerate(sorted(names)):
        # i * k // n keeps the groups contiguous and as even as they divide.
        out[who] = seats[min(k - 1, (i * k) // max(1, n))]
    return out


def plan_for(rows, table) -> Dict[str, Dict[str, str]]:
    """{column: {person: value}} for Campaign / Classroom / Location.

    `rows` is the week's board; `table` is `read_table`'s answer. Only rows
    that HAVE a scheduled time and whose cell is still blank are planned --
    these three are `board.BY_HAND`, so a value somebody picked always wins
    and this only ever fills an empty cell.

    A sitting the table does not list is left alone. The alternative, taking
    the nearest time or the commonest campaign, writes a confident wrong
    answer into the one column that decides which boxes a row has.
    """
    from automations.icd_onboarding import board as B

    camp = campaign_by_time(table)
    seats_by_time = leaders_by_time(table)
    # WHO IS IN EACH SITTING, so the even split is over the real roster and
    # not over whoever happens to be missing a Classroom.
    at_time: Dict[str, List[str]] = {}
    for r in rows or []:
        if str(r.get(B.TERMINATED_AT) or "").strip():
            continue
        t = normal_time(r.get(B.START_TIME))
        name = ("%s %s" % (r.get("Name", ""), r.get("Last Name", ""))).strip()
        if t and name:
            at_time.setdefault(t, []).append(name)

    seats: Dict[str, Dict] = {}
    for t, names in at_time.items():
        seats.update(split_evenly(names, seats_by_time.get(t) or []))

    out: Dict[str, Dict[str, str]] = {B.CAMPAIGN: {}, B.CLASSROOM: {},
                                      B.LOCATION: {}}
    for r in rows or []:
        if str(r.get(B.TERMINATED_AT) or "").strip():
            continue
        name = ("%s %s" % (r.get("Name", ""), r.get("Last Name", ""))).strip()
        t = normal_time(r.get(B.START_TIME))
        if not name or not t:
            continue
        seat = seats.get(name) or {}
        for col, val in ((B.CAMPAIGN, camp.get(t, "")),
                         (B.CLASSROOM, seat.get("leader", "")),
                         (B.LOCATION, seat.get("room", ""))):
            if val and not str(r.get(col) or "").strip():
                out[col][name] = val
    return {c: v for c, v in out.items() if v}
