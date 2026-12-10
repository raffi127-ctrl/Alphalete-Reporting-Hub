"""Which onboarding steps an office actually does.

Megan, 2026-11-09: *"we need to ask them if they have blue ink on the
enrollment because if they don't then they can't enroll in apex and so we would
skip that part."*

APEX GENUINELY CANNOT RUN WITHOUT BLUE INK, and not as a matter of policy:
`apex_new_starts.eco_run.plan` reads each person's DOB, address, city and zip
OUT OF THE SIGNED PACKET, and anybody without one is blocked with "no signed
Blue Ink packet — type this one by hand". An office with no Blue Ink would have
every person blocked, every week, for ever.

WHY A BOARD NEEDS TO KNOW. Those two columns would otherwise sit empty on every
row, so the office would read as permanently behind, the printed sheet would
count boxes nobody can ever tick, and the chase list would name work that does
not exist. A step an office does not do is not an outstanding step.

HOW IT IS MARKED: the cells are written `n/a` when the week is seeded. That
needs no new idea anywhere else -- `remaining()` already counts any non-empty
cell as answered, `write_step` already refuses to overwrite one, and the
printed grid already shows a cell's text when it is not a date. An office that
later gets Blue Ink has those cells cleared and everything resumes.

UNKNOWN IS NOT NO. An office nobody has asked yet returns None, and nothing is
marked -- the columns stay open and the usual sources fill them if they can.
Marking an unasked office `n/a` would quietly switch off a step that works.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence

# The Office Settings column holding the answer, and what counts as one.
TAB = "Office Settings"
COL_OFFICE = "Office"
COL_BLUEINK = "Blue Ink"
COL_RATE = "Rate of Pay"
COL_OV_PROGRAM = "OwnerVille Programme"

# THE REST OF WHAT APEX ASKS (Megan, 2026-11-19: "this should be on the
# enrollment form so we can have them enter in what is correct for them").
# Every one of these reached the code as an Alphalete constant in
# apex.DEFAULTS, so until an office answers, its people get Alphalete's.
#
# {what Apex calls it: the Office Settings column that answers it}
APEX_COLUMNS = {
    "position": "Position",
    "pay_basis": "Pay Basis",
    "pay_frequency": "Pay Frequency",
    "department": "Department",
    "country": "Country",
    "security_role": "Security Role",
    "pay_state": "State Working In",
    "tax_state": "State Taxed In",
}

# THE TWO THAT MUST BE ASKED, never defaulted. The others are a description of
# the job and a wrong one is visible to anyone reading the record; these two
# land on a TAX record, where Texas on a Florida office is both wrong and
# invisible. Same reasoning as the rate, and the same answer: an office nobody
# has asked holds its people back and is named, rather than being handed
# Alphalete's.
APEX_MUST_ASK = ("pay_state", "tax_state")

YES = {"yes", "y", "true", "1", "on"}
NO = {"no", "n", "false", "0", "off", "none"}

# What an office without Blue Ink does not do. Apex is here because its data
# comes out of the packet; Blue Ink is here because there is no account.
WITHOUT_BLUEINK: Sequence[str] = ("Blue Ink", "Added to APEX")

# What goes in the cell. Short, obvious on a printed sheet, and not a date --
# so `cell_text` prints it as itself rather than turning it into a tick.
NOT_APPLICABLE = "n/a"


def _rows(book=None) -> List[Dict[str, str]]:
    """Office Settings as {header: value}. [] when it cannot be read.

    BY HEADER: that tab gained an `Owner` column from another session on
    2026-11-06 and a positional read returned the wrong cell in silence
    ([[feedback_no_hardcoded_columns]]).
    """
    try:
        if book is None:
            from automations.icd_alerts import post as P
            from automations.recruiting_report.fill import open_by_key
            book = open_by_key(P.RELAY_SPREADSHEET_ID)
        grid = book.worksheet(TAB).get_all_values()
    except Exception:          # noqa: BLE001
        return []
    if not grid:
        return []
    head = [str(h).strip() for h in grid[0]]
    return [{h: (r[i].strip() if i < len(r) else "")
             for i, h in enumerate(head) if h} for r in grid[1:]]


def on_our_blueink_account(office_key: str) -> bool:
    """Is this office served by ALPHALETE'S Blue Ink account, not its own?

    Blue Ink is the one onboarding source that is not always the office's.
    Raf's new starts get their packets from Alphalete's account, which is
    exactly why `uses_blueink` answers True for him without asking anybody.

    IT DECIDES WHERE THE STEP RUNS. Every other step reads something the
    office owns, so it belongs on the office's own computer. This one reads
    OUR account, and that login is not theirs to hold -- putting it on an
    ICD's machine is the cross-account overlap we do not do. So for these
    offices the read stays Hub-side, on a Lucy that already holds the
    session, and only the write goes near the office's board.
    """
    return str(office_key or "").strip().lower() == "raf"


def uses_blueink(office_key: str, book=None) -> Optional[bool]:
    """True / False / None for "does this office have Blue Ink?".

    None means NOBODY HAS ASKED, which is not the same as no.
    """
    key = str(office_key or "").strip().lower()
    if not key:
        return None
    # Alphalete's own account is the one every other part of this was built on.
    if key == "raf":
        return True
    for r in _rows(book):
        if r.get(COL_OFFICE, "").strip().lower() != key:
            continue
        said = r.get(COL_BLUEINK, "").strip().lower()
        if said in YES:
            return True
        if said in NO:
            return False
        return None
    return None


def ov_program(office_key: str, book=None) -> Optional[str]:
    """Which OwnerVille campaign this office's own roster is under, or None.

    Megan, 2026-12-09: *"program should be a dropdown just like the eco
    enrollment form"*. It used to live ONLY in
    `office_admin.config.OFFICES[key].ov_program`, a hand-written dict with
    two entries in it -- so every other office's OwnerVille pass skipped,
    which is correct behaviour and an unanswerable question at the same time.

    NONE IS NOT A DEFAULT, for the same reason as `rate_of_pay`. Reading the
    wrong campaign does not fail: it returns an EMPTY table, which looks
    exactly like an office where nobody has done anything, so a guess here
    would show up as a whole roster quietly behind rather than as an error
    (`launch_check.check_ov_program` says this in its own words). An office
    nobody has asked returns None and its pass skips, out loud.

    The choices the form offers come from the campaign constants themselves
    (`eco_onboarding.settings.OV_PROGRAM_CHOICES`), so a renamed campaign
    cannot leave a dropdown offering an option OwnerVille no longer has.
    """
    key = str(office_key or "").strip().lower()
    if not key:
        return None
    for r in _rows(book):
        if r.get(COL_OFFICE, "").strip().lower() != key:
            continue
        said = r.get(COL_OV_PROGRAM, "").strip()
        return said or None
    return None


def rate_of_pay(office_key: str, book=None) -> Optional[str]:
    """What this office pays per hour, or None when nobody has said.

    Megan, 2026-11-12, after Apex refused the first completed record: *"Rate
    of pay is something that we should ask the ICD upon enrollment, by the
    way, to make sure we're putting the right information for their office
    here."*

    APEX WILL NOT SAVE WITHOUT IT -- the first supervised run filled every
    other box correctly and still bounced on "Rate of Pay is required".

    NONE IS NOT A DEFAULT. $10.00 is what Alphalete pays, and it reached the
    code as a constant; another office's rate is their own, like their address
    and their pay facts. An office nobody has asked returns None and the
    person is held back and named, because a wrong rate lands on a real
    payroll record and nobody would see it was wrong.
    """
    key = str(office_key or "").strip().lower()
    if not key:
        return None
    for r in _rows(book):
        if r.get(COL_OFFICE, "").strip().lower() != key:
            continue
        said = str(r.get(COL_RATE, "")).strip().lstrip("$").strip()
        if not said:
            return None
        try:
            return "%.2f" % float(said)
        except ValueError:
            # Words in a money column: say nothing rather than type them in.
            return None
    return None


def skipped_for(office_key: str, book=None) -> Sequence[str]:
    """The steps this office does not do. () when it does them all, and ()
    when nobody has asked -- an unasked office keeps every column open."""
    return () if uses_blueink(office_key, book) is not False else WITHOUT_BLUEINK


def save_blueink(office_key: str, has_it: bool, book=None, log=print) -> bool:
    """Record the answer on Office Settings. Adds the column if it is new."""
    key = str(office_key or "").strip().lower()
    if not key:
        return False
    try:
        if book is None:
            from automations.icd_alerts import post as P
            from automations.recruiting_report.fill import open_by_key
            book = open_by_key(P.RELAY_SPREADSHEET_ID)
        ws = book.worksheet(TAB)
        grid = ws.get_all_values()
    except Exception as e:     # noqa: BLE001
        log("  office settings not readable: %s" % type(e).__name__)
        return False
    if not grid:
        return False
    head = [str(h).strip() for h in grid[0]]
    if COL_BLUEINK not in head:
        head.append(COL_BLUEINK)
        ws.update_cell(1, len(head), COL_BLUEINK)
    at = next((i for i, r in enumerate(grid[1:], start=2)
               if r and r[0].strip().lower() == key), None)
    if at is None:
        at = len(grid) + 1
        ws.update_cell(at, head.index(COL_OFFICE) + 1, key)
    ws.update_cell(at, head.index(COL_BLUEINK) + 1, "yes" if has_it else "no")
    log("  %s: Blue Ink = %s" % (key, "yes" if has_it else "no"))
    return True


def mark_not_applicable(office_key, week_start, *, dry_run: bool = True,
                        log=print) -> int:
    """Write `n/a` into the steps this office does not do, for one week.

    Only ever fills an EMPTY cell -- `write_step` sees to that -- so a step
    somebody has already earned is never overwritten by a later answer.
    """
    from automations.icd_onboarding import fillers as F

    steps = skipped_for(office_key)
    if not steps:
        return 0
    # WHICHEVER WAY THIS MACHINE CAN REACH THE BOARD. This used to open the
    # tab with gspread and read `ws.get_all_values()` with no office branch at
    # all, so on an office machine -- which has no Google access and reaches
    # the board through the relay -- it raised "cannot import name 'sheet'"
    # and took the whole owner-submit step down with it (2026-12-01).
    rows = F.rows_anywhere(office_key, week_start, log=log)
    names = [("%s %s" % (r.get("Name", ""), r.get("Last Name", ""))).strip()
             for r in rows if r.get("Name") or r.get("Last Name")]
    if not names:
        return 0
    log("  %s does not use Blue Ink — marking %s n/a for %d people"
        % (office_key, " and ".join(steps), len(names)))
    if dry_run:
        return 0
    n = 0
    if F.on_office_machine(office_key):
        # `write_values`, not `tick`: a tick stamps the date, and a date in a
        # step this office does not do reads as somebody having done it.
        from automations.icd_onboarding import relay_board as RB
        for column in steps:
            out = RB.write_values(office_key, week_start, column,
                                  {name: NOT_APPLICABLE for name in names},
                                  dry_run=False, log=log)
            n += int((out or {}).get("changed") or 0)
        return n
    from automations.icd_onboarding import sheet as S
    ws = S.board_for(office_key, week_start, create=False)
    if ws is None:
        return 0
    book = F.workbook_for(office_key)
    for column in steps:
        n += S.write_step(book, week_start, column,
                          {name: NOT_APPLICABLE for name in names},
                          dry_run=False, log=lambda *a: None, ws=ws)
    return n


def apex_settings(office_key: str, book=None) -> Dict[str, str]:
    """{apex field: this office's answer} for whatever they HAVE answered.

    Only answered columns appear. A caller overlays this on apex.DEFAULTS, so
    an absent key means "nobody said" and never means "blank it".
    """
    key = str(office_key or "").strip().lower()
    if not key:
        return {}
    for r in _rows(book):
        if r.get(COL_OFFICE, "").strip().lower() != key:
            continue
        out: Dict[str, str] = {}
        for field, column in APEX_COLUMNS.items():
            said = str(r.get(column, "") or "").strip()
            if said:
                out[field] = said
        return out
    return {}


def apex_unanswered(office_key: str, book=None) -> List[str]:
    """The MUST-ASK fields this office has not answered, in Apex's words.

    Empty means nothing is blocking. Anything in here has to stop the person
    rather than fall back, because the fallback is another company's state.
    """
    said = apex_settings(office_key, book=book)
    return [f for f in APEX_MUST_ASK if not said.get(f)]
