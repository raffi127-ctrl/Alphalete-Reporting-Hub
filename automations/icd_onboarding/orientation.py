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

    # WE DO NOT DEAL PEOPLE INTO ROOMS. Every sitting on Raf's table has two
    # leaders running it -- 12:00 is Bas in Las Vegas AND Drew in Denver --
    # so a start time cannot say which room somebody is in. Splitting the
    # sitting evenly between them put all five of Bas's people under Drew and
    # gave Bas twelve he had never met (Megan, 2026-12-14: "these are his 5.
    # why are we missing osme").
    #
    # Which room a person sits in is somebody's DECISION, typed into the
    # dropdown on the board. The docstring above already says what to do
    # when the table cannot answer -- "the alternative ... writes a
    # confident wrong answer into the one column that decides which boxes a
    # row has" -- and an even split is that same wrong answer wearing a
    # tidier coat. A blank asks a person; a guess tells a leader to go and
    # find five people who are not coming.
    #
    # One room at that time is still filled: there is nothing to guess.
    seats: Dict[str, Dict] = {}
    for t, names in at_time.items():
        rooms = seats_by_time.get(t) or []
        if len(rooms) == 1:
            seats.update(split_evenly(names, rooms))

    out: Dict[str, Dict[str, str]] = {B.CAMPAIGN: {}, B.CLASSROOM: {}}
    for r in rows or []:
        if str(r.get(B.TERMINATED_AT) or "").strip():
            continue
        name = ("%s %s" % (r.get("Name", ""), r.get("Last Name", ""))).strip()
        t = normal_time(r.get(B.START_TIME))
        if not name or not t:
            continue
        seat = seats.get(name) or {}
        # LOCATION IS A CITY, AND A PERSON TYPES IT (Megan, 2026-12-14:
        # "THe obcl should be city (manually set) not which room in the
        # office"). The orientation table's "Where?" is the ROOM a sitting
        # runs in -- Las Vegas, Denver, Conference Room -- which is a
        # different fact under the same word, and writing it here filled the
        # column with the wrong kind of value: rooms where Raf's own OBCL
        # has Denton, McKinney, Aubrey, Frisco.
        #
        # The room is not lost: it is what CLASSROOM already carries, by its
        # leader's name, which is how the leaders and the printed register
        # refer to it.
        for col, val in ((B.CAMPAIGN, camp.get(t, "")),
                         (B.CLASSROOM, seat.get("leader", ""))):
            if val and not str(r.get(col) or "").strip():
                out[col][name] = val
    return {c: v for c, v in out.items() if v}


def backfill(office_key: str, week_start, times: Optional[Dict] = None, *,
             dry_run: bool = True, log=print) -> Dict[str, int]:
    """Fill Start Time, then Campaign / Classroom / Location, on the rows
    ALREADY on the week's board. Returns {column: rows filled}.

    WHY A BACKFILL AND NOT JUST THE SEED. The seed carries the sitting onto
    the people it ADDS; everybody already on the board keeps a blank, and on
    2026-12-07 that was all 81 of Raf's. A board that only ever gets this
    right for next week's intake is a board that never catches up.

    `times` is {folded "first last": the time}, as `fdot.times_for_week()`
    answers. Omitted, the Start Time already on the board is used -- which is
    the Hub-side case: only the office's own machine can read the calendar,
    and only the Hub can read the office's orientation tab, so the two halves
    run where they can and meet on the board.

    EVERY WRITE IS WRITE-ONCE. These are `board.BY_HAND` columns: a value
    somebody picked always wins.
    """
    from automations.icd_onboarding import board as B
    from automations.icd_onboarding import fillers as F

    out: Dict[str, int] = {}
    if times:
        rows = F.rows_anywhere(office_key, week_start, log=lambda *a: None)
        on_board = {}
        for r in rows or []:
            nm = ("%s %s" % (r.get("Name", ""), r.get("Last Name", ""))).strip()
            if nm:
                on_board[" ".join(nm.lower().split())] = nm
        want = {on_board[k]: v for k, v in times.items() if k in on_board}
        if want:
            n = F.write_values_anywhere(office_key, week_start, B.START_TIME,
                                        want, dry_run=dry_run, log=log)
            out[B.START_TIME] = n

    # RE-READ THE BOARD after Start Time lands: the plan joins on it, and on
    # a live run the rows in hand are a moment out of date.
    rows = F.rows_anywhere(office_key, week_start, log=lambda *a: None)
    if times and not dry_run:
        for r in rows or []:
            nm = " ".join(("%s %s" % (r.get("Name", ""),
                                      r.get("Last Name", ""))).lower().split())
            if nm in times and not str(r.get(B.START_TIME) or "").strip():
                try:
                    r[B.START_TIME] = times[nm]
                except TypeError:
                    pass

    # THE SCHEDULE TAB IS GSPREAD, so this half only ever runs Hub-side.
    # Behind the office branch and not behind a try/except: `workbook_for` is
    # the gspread half and a shipped module must never reach it on an office
    # box (`test_writes_anywhere`). The box has already done its half -- the
    # Start Time above -- and the Hub does this one off the same board.
    if F.on_office_machine(office_key):
        log("  orientation: the schedule tab needs gspread, so the campaign "
            "fill runs Hub-side -- Start Time is on the board for it")
        return out
    book = F.workbook_for(office_key)
    table = read_table(book, log=log)
    if not table:
        return out
    plan = plan_for(rows, table)
    if not plan:
        log("  orientation: nothing blank to fill from the schedule")
        return out
    for col, want in plan.items():
        out[col] = F.write_values_anywhere(office_key, week_start, col, want,
                                           dry_run=dry_run, log=log)
    return out
