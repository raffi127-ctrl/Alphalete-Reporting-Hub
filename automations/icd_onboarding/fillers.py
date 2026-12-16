"""Letting the existing automations tick the ICD board.

Megan, 2026-11-09: "wire up the fillers so the steps tick themselves."

Nearly every step already has something that knows the answer. None of it is
rewritten here — this is the one place those answers become ticks, so there is
a single thing to read when asking what is allowed to mark somebody's step
done, and a single place the rules live.

    AppStream retention       ->  Showed Up
    OwnerVille View Progress  ->  Digi Docs · Onboarding Quizzes ·
                                  Headshot Photo · UID Request · Owner Submit
    Blue Ink                  ->  Blue Ink
    Sterling / fadv           ->  BG Status
    2nd-round contact sync    ->  Contact Added
    the Apex run              ->  Added to APEX

THE RULES, AND WHY EACH ONE IS HERE

  * ON ONLY. A source saying "not done" leaves the box alone; only True ticks.
    A tick is evidence something happened, and no source here is entitled to
    say it did not — `obcl_ov_sweep.earned` has worked that way from the start
    and this keeps it.
  * UNREAD IS NOT UNDONE. `done_columns` answers None when the header it needs
    is missing, which means the page could not be read, not that the step is
    outstanding. None never ticks and never counts as a no.
  * A SOURCE ONLY TICKS ITS OWN COLUMNS. Blue Ink has no business touching
    Owner Submit. Anything outside a source's list is refused rather than
    quietly ignored, so a wiring mistake shows up here instead of as a wrong
    tick on a real person.
  * NOBODY MARKED OFF IS TICKED. They left; ticking their steps would put them
    back on the chase list, and the printed sheet would carry a person who is
    not coming in.
"""
from __future__ import annotations

from typing import (Dict, FrozenSet, Iterable, List, Mapping, Optional,
                    Sequence)

from automations.icd_onboarding import board as B
from automations.shared import campaign as _CAMP

# What each source is allowed to write. Read off the automations that already
# fill these, not invented: obcl_ov_sweep.config.COLUMNS is exactly its five.
SOURCES: Dict[str, Sequence[str]] = {
    "ownerville": ("Digi Docs", "Onboarding Quizzes", "Headshot Photo",
                   "UID Request", "OV BG Status", "Owner Submit",
                   # OwnerVille's own gates on Owner Submit, which it has
                   # always read and never had a column for (2026-11-24).
                   *B.OV_GATES,
                   # CHARTER'S OWN BOXES, off its own View Progress on the
                   # second pass (2026-12-05). Same source -- OwnerVille --
                   # and the same step, so they belong to this list rather
                   # than a seventh source that opens the same page.
                   *B.CHARTER_STEPS),
    "blueink": ("Blue Ink",),
    "sterling": ("BG Status",),
    "contacts": ("Contact Added",),
    "apex": ("Added to APEX",),
    # The seed's second read: who of the scheduled actually turned up.
    "appstream": (B.SHOWED_UP,),
}


# WHAT AN ALERT LOOKS LIKE IN A STEP CELL. A step that cannot be done until a
# person decides something writes what it is waiting for into its own column,
# because that column is where the leader is already looking -- and it is the
# only surface they read. The prefix is what makes it an ASK rather than an
# answer: `plan` treats a cell starting with it as still outstanding, so the
# real date lands on top of it the moment the step actually runs. Without that
# the alert would wedge the step shut forever (2026-11-15).
# ONE definition, in board.py -- because `plan` here and `write_step` /
# `tick_plan` over there all have to agree on what an ask is, and when they
# did not the ask wedged the step shut (2026-11-22).
ALERT_PREFIX = B.ASK_PREFIX
is_alert = B.is_ask


def columns_for(source: str) -> Sequence[str]:
    if source not in SOURCES:
        raise ValueError(
            "%r is not a source. Known: %s" % (source, ", ".join(sorted(SOURCES))))
    return SOURCES[source]


def _is_send_back(text) -> str:
    """Is this cell a campaign's own send-back note rather than any other ask?

    Scoped deliberately: `test_an_ask_never_overwrites_an_answer_or_another_ask`
    pins that an ask does not replace an ask, and that rule still holds for
    every other kind. Only this one is the campaign's CURRENT words, which are
    worth nothing if they are a fortnight old.
    """
    said = str(text or "").strip()
    for p in (ALERT_PREFIX, ""):
        if said.startswith(p) and said[len(p):].startswith(_CAMP.SENT_BACK_PREFIX):
            return True
    return False


def would_write(got: Mapping[str, Mapping[str, str]]) -> int:
    """How many cells a plan would change.

    `plan` returns only what would CHANGE -- somebody already ticked is not in
    it -- so this is the count, and it is the same number the live path lands.

    WHY IT EXISTS. Both halves of `apply` used to `return 0` on a dry run, so
    EVERY tick step answered "0 cell(s) it would write" however much it had
    found. `arm --run <step>` is how a step is proved before an office is
    armed for it, and for the five tick steps it could only ever print a zero
    -- which on 2026-12-07 read as "contacts is broken on Raf's box" and cost
    an afternoon. A dry run's whole job is to say what the live run would do
    ([[feedback_dont_explain_away_a_zero]]).
    """
    return sum(len(people or {}) for people in (got or {}).values())


def plan(rows: List[Dict], source: str,
         verdicts: Mapping[str, Mapping[str, object]]) -> Dict[str, Dict[str, str]]:
    """{column: {name: what to write}} for one source's answers.

    A verdict of True means "done" and the cell gets today's date. A verdict
    that is a STRING means "done, and this is what it says" and the cell gets
    the string — Megan, 2026-11-09: "We should just have Background Status:
    xStatus". A date proves something happened; for a background check the
    useful thing is WHICH answer came back, and the board has one cell to say
    it in.

    `verdicts` is {person: {column: True/False/None}} — the shape
    `ov_table.done_columns` already returns, so a source adapter is a dict and
    not a translation layer.

    Returns only what would CHANGE: somebody already ticked is not listed, so
    running this every hour writes nothing on the hours nothing happened.
    """
    allowed = set(columns_for(source))
    # Matched on the SET of ways a name can be written, not one exact fold:
    # Sterling files a compound legal surname where the board has one word.
    # `row_at` returns nothing when a name reaches two rows, so an unsure
    # match is held rather than written. See board.name_keys.
    mine = list(B.live(rows))             # marked off — not ours to tick
    idx = B.row_index(mine)

    import datetime as _dt
    stamp = _dt.date.today().strftime("%m/%d/%Y")

    out: Dict[str, Dict[str, str]] = {}
    for who, answers in (verdicts or {}).items():
        row = B.row_at(idx, mine, who)
        if row is None:
            continue                      # not on this week's board
        for column, verdict in (answers or {}).items():
            if column not in allowed:
                raise ValueError(
                    "%r may not tick %r — it owns %s"
                    % (source, column, ", ".join(sorted(allowed))))
            if verdict is True:
                text = stamp
            elif isinstance(verdict, str) and verdict.strip():
                text = verdict.strip()
            else:
                continue                  # False = not done, None = unread
            answered = str(row.get(column) or "").strip()
            if answered and not is_alert(answered):
                # A TICK is written once. A STATUS may advance, and only
                # advance -- so a late "Sent" email cannot pull somebody back
                # from Passed, and a `Showed Up` date CAN replace an earlier
                # No Show, because somebody marked absent on Monday walking in
                # on the Tuesday is the case this board exists to survive.
                if column not in B.STATUS_STEPS:
                    continue
                if (B.status_rank(text, column)
                        <= B.status_rank(answered, column)):
                    continue
            # AN ASK DOES NOT REPLACE AN ASK. Rewriting it every pass is churn
            # on a cell nobody would see change, and a freshly computed wording
            # must not discard the note a person is already acting on.
            #
            # ONE EXCEPTION, and it is about content rather than timing: a
            # SEND-BACK note replaces an older send-back note (2026-12-05).
            # Charter sends a rep back more than once, asking for something
            # different each time, and this cell is the only surface the office
            # reads -- so keeping the FIRST note has them re-fixing what is
            # already fixed while the live request sits unseen. Identical text
            # is still skipped, so there is no churn either way, and the real
            # date writes over any of it the moment the step runs.
            if is_alert(text) and answered and not (
                    _is_send_back(text) and _is_send_back(answered)
                    and text != answered):
                continue
            name = ("%s %s" % (row.get("Name", ""), row.get("Last Name", ""))).strip()
            out.setdefault(column, {})[name] = text
    return out


def describe(got: Dict[str, Dict[str, str]]) -> str:
    """What a dry run says. One line per column, names spelled out — a count
    on its own cannot be checked against anything. Where a column carries a
    value rather than a date, the value is shown with the name."""
    if not got:
        return "  nothing to tick"
    lines = []
    for col, people in sorted(got.items()):
        bits = []
        for name in sorted(people):
            text = people[name]
            dated = len(text) == 10 and text[2] == "/" and text[5] == "/"
            bits.append(name if dated else "%s (%s)" % (name, text))
        lines.append("  %-20s %d  %s" % (col, len(people), ", ".join(bits)))
    return "\n".join(lines)


def describe_clears(gone: Mapping[str, Sequence[str]]) -> str:
    """What a dry run says about the clears. Silent when there are none, so
    the ordinary pass -- which clears nothing -- reads exactly as it did."""
    if not gone:
        return ""
    return "\n".join(
        "  CLEAR %-14s %d  %s" % (col, len(names), ", ".join(sorted(names)))
        for col, names in sorted(gone.items()))


def apply(workbook, week_start, source: str,
          verdicts: Mapping[str, Mapping[str, object]],
          *, dry_run: bool = True, log=print, office_key: str = "") -> int:
    """Tick what `source` has earned. DRY BY DEFAULT.

    Every filler goes through here rather than writing cells itself, so the
    on-only rule and the marked-off rule are kept in one place instead of
    being re-implemented five times.
    """
    from automations.icd_onboarding import sheet as S

    # Their own week tab where they have a book, the stacked tab otherwise.
    ws = S.board_for(office_key, week_start, create=False) if office_key \
        else S.stacked_tab(workbook)
    if ws is None:
        log("  no board to tick for %s" % (office_key or "this workbook"))
        return 0
    # A column this code knows about and the tab has not got would otherwise
    # never appear on a board that already existed.
    #
    # NOT ON A DRY RUN. A header is a write, and a dry run writes nothing --
    # this sat above the dry-run check and would quietly add columns to a live
    # board during a verification run (2026-11-15). It says what it would add
    # instead, which is the useful half anyway.
    if dry_run:
        head = [str(h).strip() for h in (S._values(ws)[S.HEADER_ROW - 1] or [])]
        would = [c for c in list(B.COLUMNS) + list(S.PAST_THE_CHART)
                 if c not in head]
        if would:
            log("  (dry run — would add the %s column(s))" % ", ".join(would))
    else:
        try:
            S.ensure_columns(ws, log=log)
        except Exception as e:   # noqa: BLE001 — never fail a tick over a header
            log("  (could not add missing columns: %s)" % type(e).__name__)
    rows = B.for_week(S.rows_of(ws.get_all_values()), week_start)
    got = plan(rows, source, verdicts)
    gone = clears(rows, source, verdicts)
    log("%s, week of %s:" % (source, B.week_label(week_start)))
    log(describe(got))
    if gone:
        log(describe_clears(gone))
    if dry_run:
        log("  (dry run — nothing written)")
        return would_write(got)
    n = 0
    for column, people in got.items():
        # The tab this already opened, handed down: five columns were five
        # re-opens and five re-reads of the same board.
        n += S.write_step(workbook, week_start, column, people, ws=ws,
                          log=lambda *a: None)
    log("  ticked %d" % n)
    # AND THE OFFICE'S OWN COPY. Megan, 2026-12-16: "both until we do away
    # with the google one". Raf reads the D2D OBCL tab in his own workbook
    # while the automation writes the LucyECO book, so a correction was
    # right on one board and stale on the other. Never raises -- the office
    # copy going stale must not cost the tick on the real board.
    try:
        from automations.icd_onboarding import legacy_mirror as LM
        LM.mirror(workbook, week_start, got, log=log)
    except Exception as e:     # noqa: BLE001 -- see legacy_mirror's docstring
        log("  (office copy not mirrored: %s)" % type(e).__name__)
    # AFTER the ticks, never instead of them. A clear is the small half of
    # this and the one that can take something away, so it runs last and its
    # count is kept separate -- a run that cleared four and ticked nothing
    # should not read as "ticked 4".
    for column, people in gone.items():
        S.clear_cells(ws, week_start, column, people, dry_run=False, log=log)
    return n


# --------------------------------------------------- finding an office's board

def workbook_for(office_key: str):
    """The Google workbook holding that office's Onboarding tab.

    Their own metrics workbook — the one they already have. Resolved from
    `office_metrics.offices` so there is no second list of sheet ids to drift.
    Raises rather than returning None: a silent miss here is a tick that never
    lands and nobody notices.
    """
    # GUARDED, AND IT NAMES THE CALL THAT SHOULD HAVE BEEN MADE. This is the
    # gspread half: neither `recruiting_report.fill` nor `office_metrics` is
    # on an office box. Four write paths reached it there anyway and answered
    #
    #     ModuleNotFoundError: No module named 'automations.recruiting_report.fill'
    #
    # with nothing saying what to use instead -- which on 2026-12-02 cost a
    # day of calling owner submit "blocked". They go through
    # `apply_anywhere` / `rows_anywhere` now, and a guard holds that; this is
    # the belt for the fifth one, so it arrives as an instruction rather than
    # as a module name.
    try:
        from automations.recruiting_report.fill import open_by_key
    except ImportError as e:
        raise RuntimeError(
            "the board cannot be opened with gspread on this computer -- it "
            "reaches its board through the relay. Use "
            "`fillers.rows_anywhere` to read and `fillers.apply_anywhere` to "
            "write; both pick gspread on a Lucy and the relay here. (%s)"
            % e) from None

    key = str(office_key or "").strip().lower()
    try:
        from automations.office_metrics import offices as OM
    except ImportError as e:
        raise RuntimeError(
            "the office list that holds each office's workbook id "
            "(office_metrics.offices) is the Hub's and is not on this "
            "computer. This board is reached through the relay here -- see "
            "`fillers.apply_anywhere`. (%s)" % e) from None
    rows = OM.OFFICES if isinstance(OM.OFFICES, list) else list(OM.OFFICES.values())
    for o in rows:
        if str(getattr(o, "key", "")).strip().lower() == key:
            sid = getattr(o, "sheet_id", "")
            if not sid:
                raise RuntimeError("office %r has no metrics workbook" % office_key)
            return open_by_key(sid)
    # Alphalete itself is not an ICD and has no metrics workbook; its board
    # lives on Raf's All in One.
    if key == "raf":
        from automations.shared.workbooks import ALL_IN_ONE_RAF
        return open_by_key(ALL_IN_ONE_RAF)
    raise RuntimeError(
        "no office %r in office_metrics.offices — its board cannot be found"
        % office_key)


# ------------------------------------- reaching the board from either machine

def on_office_machine(office_key: str = "") -> bool:
    """Is this the office's OWN computer, the one with no Google access?

    True only where a LucyEco enrolment for that office is installed, which is
    exactly the machine that cannot open a Sheet. A Lucy has an admin key and
    no office enrolment, so it answers False and keeps using gspread -- and so
    does a dev checkout, which is why nothing changes for a hand run.
    """
    from automations.icd_onboarding import relay_board as RB
    return RB.available(office_key)


def rows_anywhere(office_key: str, week_start, *, log=print) -> List[Dict]:
    """That office's rows for the week, read whichever way this machine can.

    Every step reads the board before it writes it -- to obey on-only, to skip
    anyone marked off, and to know who is even on the week. On a Lucy that is a
    gspread read; on the office's own computer there is no such thing, so it
    goes through the relay. An empty list means the week has nobody on it, and
    a board that could not be read raises rather than answering "nobody"
    ([[feedback_empty_means_proven_zero]]).
    """
    from automations.icd_onboarding import relay_board as RB

    if on_office_machine(office_key):
        return B.for_week(RB.week(office_key, week_start), week_start)
    # BELOW THE BRANCH ON PURPOSE. `sheet` is the gspread half and does not
    # ship to an office machine, which reaches its board through the relay
    # above. Imported at the top of this function it raised ImportError on an
    # office box before the branch could send it the other way -- which is
    # how every step that reads before it writes came back with nothing
    # there (2026-12-01).
    from automations.icd_onboarding import sheet as S
    # `board_for`, NOT `open_board(workbook_for(...))`. The second reads the
    # old stacked `Onboarding` tab, and every office with a book of their own
    # -- a tab per week, Megan 2026-11-21 -- has their people somewhere else
    # entirely. It answered "nobody on the board for that week" about a week
    # with 32 people on it, and every step that reads before it writes then
    # did nothing at all: Blue Ink, Contact Added and Added to APEX all read
    # 0 of 32 on Raf's 11/22 board (found 2026-11-24).
    #
    # `apply` has always used `board_for`. So the writes were aimed at the
    # right tab while the reads were aimed at the old one, which is why this
    # failed as silence rather than as an error -- the steps had nobody to
    # write about. `test_fillers` now holds the two to the same sheet.
    ws = S.board_for(office_key, week_start, create=False)
    if ws is None:
        log("  no board for %s on the week of %s yet"
            % (office_key, B.week_label(week_start)))
        return []
    return B.for_week(S.rows_of(ws.get_all_values()), week_start)


# WHICH SOURCES MAY TAKE A TICK BACK OFF, and it is one.
#
# Megan, 2026-12-08: "OV is truth - we should match it." Said about sixteen
# Phone Verify / Email Verify cells our own code had ticked on AT&T rows,
# which OwnerVille had never said were verified. A cell that claims done when
# OwnerVille says otherwise is worse than a blank: it stops the chase for
# somebody who still needs chasing.
#
# THIS DOES NOT REPEAL THE ON-ONLY RULE. `relay_board.tick` refuses a rewrite
# whatever a caller sends, and every other source -- Sterling, Blue Ink,
# contacts, Apex -- still only ever writes. That rule protects a real answer
# from a step that did not read anything; it was never meant to preserve a
# wrong one. The difference is that OwnerVille's reader distinguishes the two
# already: False means "read the row, not done", None means "no answer" and
# is left alone ([[feedback_empty_means_proven_zero]]).
CLEARS: FrozenSet[str] = frozenset({"ownerville"})


def clears(rows: List[Dict], source: str,
           verdicts: Mapping[str, Mapping[str, object]]) -> Dict[str, List[str]]:
    """{column: [names]} whose cell should go back to blank.

    DELIBERATELY NOT PART OF `plan`. A tick and a clear are different enough
    that mixing them puts "write a blank" one typo away from every tick the
    board makes, and the blast radius of the two is not the same.

    Only a verdict of exactly False counts. None is "unread" and never
    clears -- which is the whole safety of this, because a header OwnerVille
    renames reads as None, not as "nobody has done it".

    LEFT ALONE even on a False:
      * a column this source does not own, and any source not in `CLEARS`;
      * a STATUS column -- those advance and never blank, so clearing one
        would throw away which answer came back;
      * a cell holding an ASK -- that is a person's instruction, and OwnerVille
        saying "not done" is what put it there;
      * a row marked off, and a cell that is already blank.
    """
    if source not in CLEARS:
        return {}
    allowed = set(columns_for(source))
    # The same name matching `plan` uses, so a source that can tick somebody
    # can also take its own tick back off them. Two different rules here
    # would mean a cell that can be written and never cleared.
    mine = list(B.live(rows))
    idx = B.row_index(mine)

    out: Dict[str, List[str]] = {}
    for who, answers in (verdicts or {}).items():
        row = B.row_at(idx, mine, who)
        if row is None:
            continue
        for column, verdict in (answers or {}).items():
            if verdict is not False:
                continue            # None = unread. Only a measured no clears.
            if column not in allowed or column in B.STATUS_STEPS:
                continue
            said = str(row.get(column) or "").strip()
            if not said or is_alert(said):
                continue
            out.setdefault(column, []).append(who)
    return out


def apply_anywhere(office_key: str, week_start, source: str,
                   verdicts, *, dry_run: bool = True, log=print) -> int:
    """`apply`, aimed at whichever way THIS machine can reach the board.

    On a Lucy that is gspread, unchanged. On the office's own computer it is
    the relay, which is the whole point: an ICD's onboarding should run on the
    ICD's machine, against the ICD's own logins (Megan, 2026-11-16).

    The on-only rule is applied twice on the relay path, on purpose. Here,
    because `plan` needs to know what a cell already says to handle an ask
    that must not replace an ask; and again at the relay, which refuses a
    rewrite whatever a caller sends. Two machines could be ticking the same
    week at once during a changeover, and the write is the only place that can
    settle it.
    """
    from automations.icd_onboarding import relay_board as RB

    if not on_office_machine(office_key):
        # PASS THE OFFICE ON. Without it `apply` falls to its own default of
        # "" and opens the old stacked tab instead of the office's own week
        # tab -- so a run reported "ticked 12" while the twelve cells landed
        # on the board nobody reads any more (2026-11-22: a new start's six
        # OwnerVille columns, counted and lost). Same shape as by_hand.write
        # on 2026-11-21: a green run and an unchanged board.
        return apply(workbook_for(office_key), week_start, source, verdicts,
                     dry_run=dry_run, log=log, office_key=office_key)

    all_rows = RB.week(office_key, week_start)
    rows = B.for_week(all_rows, week_start)
    got = plan(rows, source, verdicts)
    gone = clears(rows, source, verdicts)
    log("%s, week of %s (through the relay):" % (source, B.week_label(week_start)))
    log(describe(got))
    if gone:
        log(describe_clears(gone))
    if dry_run:
        log("  (dry run — nothing written)")
        return would_write(got)
    # A COLUMN THE BOARD HAS NOT GOT, healed the way `apply` heals it above --
    # the relay path had no `ensure_columns` at all until 2026-12-05, so a
    # board on an office's own computer could never gain one.
    #
    # FOR FREE, out of the rows already read. `_boardRows` keys every row on
    # the header, so the keys ARE the header and no second call is needed; a
    # board with no rows yet cannot say, and is asked. Costing a round trip
    # per step would have been five a pass for a header that is right every
    # day but one.
    # EVERY column this code knows about, not just the ones this step writes
    # -- which is what `sheet.ensure_columns` compares on the other path. A
    # hand-owned column like `Campaign` is never in `got`, so checking `got`
    # alone would never notice it missing and the relay would never add it
    # (2026-12-05).
    known = list(B.COLUMNS) + [B.TERMINATED_AT, B.REMOVED_WHY]
    header = set(all_rows[0].keys()) if all_rows else None
    if header is None or any(c not in header for c in known):
        RB.ensure_columns(office_key, week_start, dry_run=False, log=log)
    n = 0
    for column, people in got.items():
        if column in B.STATUS_STEPS:
            out = RB.advance(office_key, week_start, column, people,
                             dry_run=False, log=log)
        else:
            out = RB.tick(office_key, week_start, column, list(people),
                          dry_run=False, log=log)
        n += int(out.get("changed") or 0)
    log("  ticked %d" % n)
    # See the same block in `apply`: last, and counted separately.
    #
    # A REFUSED CLEAR NEVER FAILS THE PASS, which is the one place this differs
    # from a tick. `board_clear` is new, and an ECO box picks up a new script
    # on its own clock (3-30 min) -- an office still on the older one answers
    # "bad day", because an unknown board call falls through doPost to the day
    # check, NOT "unknown call" as `is_not_deployed` looks for. Rather than
    # teach that function to read a second string that a real day-carrying
    # call also uses, every refusal is logged and dropped: a clear that did
    # not happen leaves the cell exactly as this code left it yesterday, so
    # the worst case is the behaviour we already had. The ticks above are
    # already written and must not be thrown away over it.
    for column, people in gone.items():
        try:
            RB.clear(office_key, week_start, column, people,
                     dry_run=False, log=log)
        except RB.RelayBoardError as e:
            log("  %s: this office's relay would not clear (%s)" % (column, e))
            break
    return n


def seed_anywhere(office_key: str, week_start, people, *,
                  dry_run: bool = True, log=print):
    """`sheet.seed`, aimed the same way. Returns whatever that path returns.

    Both sides are idempotent and both skip somebody already on the week, so
    an hourly seed behaves the same wherever it runs.
    """
    from automations.icd_onboarding import relay_board as RB

    if not on_office_machine(office_key):
        # `sheet` is the gspread half and does not ship to an office box; see
        # rows_anywhere. Imported inside the branch that uses it.
        from automations.icd_onboarding import sheet as S
        return S.seed(workbook_for(office_key), week_start, people,
                      dry_run=dry_run, log=log,
                      ws=S.board_for(office_key, week_start,
                                     create=not dry_run))
    out = RB.seed(office_key, week_start, people, dry_run=dry_run, log=log)
    # Same shape sheet.seed answers with, so callers counting `add` do not
    # have to know which machine they are on.
    return {"add": list(out.get("names") or []),
            "keep": int(out.get("already") or 0), "left": []}


def alert(office_key: str, week_start, source: str,
          asks: Mapping[str, str], *, dry_run: bool = True, log=print) -> int:
    """Write what a step is WAITING ON A PERSON FOR into its own column.

    `asks` is {person: one sentence}. It goes in the source's column with
    `ALERT_PREFIX`, so the leader reading down that column sees what to do,
    and the step's real date overwrites it later with no tidying up.

    Used by the Apex run for a name its two sources spell differently (Megan,
    2026-11-15: "that 'alert' needs to go back to the admin to approve the
    correct name so that you can run it"). It does not tick anything and it
    never replaces an answer that is already there.
    """
    cols = columns_for(source)
    if len(cols) != 1:
        raise ValueError(
            "%r owns %d columns; say which with apply()" % (source, len(cols)))
    verdicts = {}
    for who, said in (asks or {}).items():
        said = " ".join(str(said or "").split())
        if not str(who or "").strip() or not said:
            continue
        verdicts[str(who)] = {cols[0]: ALERT_PREFIX + said}
    if not verdicts:
        return 0
    # THROUGH `apply_anywhere`. `apex_new_starts.eco_run` calls this on an
    # office's own computer, where `workbook_for` opens the board with gspread
    # -- a module that box does not have. Same shape as the owner-submit write
    # fixed the same day (2026-12-01).
    return apply_anywhere(office_key, week_start, source, verdicts,
                          dry_run=dry_run, log=log)


def tick(office_key: str, week_start, source: str, names: Iterable[str],
         *, dry_run: bool = True, log=print) -> int:
    """Tick one source's single column for `names`, on an office's board.

    For the jobs that know the answer AT THE MOMENT THEY DO THE THING — the
    contact sync as it adds somebody, the Apex run as it saves a record. They
    write straight to the sheet because they run on a machine that already has
    Google access; the relay exists for the EXTENSION, which does not.

    Megan, 2026-11-09, choosing this over reading a state file afterwards: "the
    contact job ticks the board as it goes ... so the ICD can see that it's
    done."
    """
    cols = columns_for(source)
    if len(cols) != 1:
        raise ValueError(
            "%r owns %d columns; say which with apply()" % (source, len(cols)))
    verdicts = {str(n): {cols[0]: True} for n in names if str(n or "").strip()}
    if not verdicts:
        return 0
    # THROUGH `apply_anywhere`, for the same reason `alert` does: the docstring
    # above was written when "a machine that already has Google access" was the
    # only machine this ran on, and `apex_new_starts.eco_run` now calls it on
    # the office's own computer, which has neither gspread nor credentials
    # (2026-12-01). The relay path answers 0 and SAYS why rather than raising.
    try:
        return apply_anywhere(office_key, week_start, source, verdicts,
                              dry_run=dry_run, log=log)
    except RuntimeError as e:
        log("  board: %s" % e)
        return 0


def mark_removed_anywhere(office_key: str, week_start, names, *,
                          reason: str = "", restore: bool = False,
                          dry_run: bool = True, log=print) -> int:
    """Put people in the board's REMOVED section, whichever way this machine
    can reach the board -- the relay on an office's own computer, gspread on a
    Lucy. Returns how many rows changed.

    THE ROW STAYS. The removed section is part of the board; this is where a
    row goes, not something that happens to it (Megan, 2026-11-24: "we're not
    taking anyone off of the board. They're still on the board. They're just
    on the removed section").
    """
    from automations.icd_onboarding import relay_board as RB

    want = [str(n).strip() for n in (names or []) if str(n).strip()]
    if not want:
        return 0
    if on_office_machine(office_key):
        out = RB.mark(office_key, week_start, want, reason=reason,
                      restore=restore, dry_run=dry_run, log=log)
        return int((out or {}).get("changed") or 0)
    # Below the branch; see rows_anywhere.
    from automations.icd_onboarding import sheet as S
    ws = S.board_for(office_key, week_start, create=False)
    if ws is None:
        log("  no board for %s on the week of %s"
            % (office_key, B.week_label(week_start)))
        return 0
    return S.mark_removed(ws, week_start, want, reason=reason,
                          restore=restore, dry_run=dry_run, log=log)


def write_values_anywhere(office_key: str, week_start, column: str,
                          values, *, dry_run: bool = True, log=print) -> int:
    """Fill `column` with an explicit value per person, whichever way this
    machine can reach the board. WRITE-ONCE: a cell that already says
    something is left alone, which is what makes it safe for the
    `board.BY_HAND` columns -- somebody's own pick always beats a derived
    answer.

    Not `apply_anywhere`: that one is for a SOURCE's tick columns and checks
    the column against what that source owns. Campaign, Classroom, Location
    and Start Time have no source and are nobody's step; they are facts read
    off a page or off the office's own table.
    """
    from automations.icd_onboarding import relay_board as RB

    want = {str(k).strip(): str(v or "").strip()
            for k, v in (values or {}).items()
            if str(k).strip() and str(v or "").strip()}
    if not want:
        return 0
    if on_office_machine(office_key):
        out = RB.write_values(office_key, week_start, column, want,
                              dry_run=dry_run, log=log)
        return int((out or {}).get("changed") or 0)
    # Below the branch; see rows_anywhere.
    from automations.icd_onboarding import sheet as S
    ws = S.board_for(office_key, week_start, create=False)
    if ws is None:
        log("  no board for %s on the week of %s"
            % (office_key, B.week_label(week_start)))
        return 0
    return S.fill_blanks(ws, week_start, column, want,
                         dry_run=dry_run, log=log)
