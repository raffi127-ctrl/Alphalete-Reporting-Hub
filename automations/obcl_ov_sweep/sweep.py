"""The pure half: who on the tab still owes a tick, and which ticks an
OwnerVille read earns. No browser, no Sheets — see test_sweep.py."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List

from automations.obcl_ov_sweep import config
from automations.obcl_ov_sweep.ov_table import OV_PASSED
from automations.shared import obcl_charts as oc


@dataclass
class Person:
    first: str
    last: str
    row: int                                   # 1-indexed sheet row
    final_status: str = ""
    cols: Dict[str, int] = field(default_factory=dict)   # label -> 1-indexed
    ticked: Dict[str, bool] = field(default_factory=dict)
    cell_text: Dict[str, str] = field(default_factory=dict)  # raw, per mapped col
    bg_status: str = ""
    blue_ink: bool = False
    location: object = None                    # None = chart has no Location col
    chart_date: object = None                  # date the person's chart is for
    status_col: int = 0                        # 1-indexed Final Status column
    classroom: str = ""
    charter: bool = False                      # Campaign cell, else the week's classroom list
    ov_bg_col: int = 0                         # 1-indexed "OV BG Status"; 0 = chart has none
    ov_bg: str = ""                            # what that cell says now
    extra_cols: Dict[str, int] = field(default_factory=dict)  # CHARTER_BOXES on this chart
    extra_ticked: Dict[str, bool] = field(default_factory=dict)

    @property
    def skipped_columns(self) -> tuple:
        """Columns this sweep must neither tick nor untick for this row."""
        if not self.charter:
            return ()
        return (config.CHARTER_NA + config.CHARTER_NO_SUBMIT
                + config.CHARTER_OWN_READ)

    @property
    def name(self) -> str:
        return f"{self.first} {self.last}".strip()

    @property
    def open_columns(self) -> List[str]:
        """Mapped columns present on this chart and not yet ticked."""
        return [c for c in config.COLUMNS
                if c in self.cols and not self.ticked.get(c)
                and c not in self.skipped_columns]


def _truthy(v: str) -> bool:
    return (v or "").strip().lower() in config.TRUTHY


def _gone(final_status: str) -> bool:
    s = (final_status or "").lower()
    # Charter's send-back note is CHARTER'S words, not our status: a note like
    # "background check failed review" must not read as the rep being gone,
    # which would drop them off the picture and stop their boxes ticking.
    if s.strip().startswith(config.SENT_BACK_PREFIX.strip().lower()):
        return False
    return any(w in s for w in config.GONE_WORDS)


def _charter(chart_date, classroom: str, campaign: str) -> bool:
    """Spectrum/Charter row? The row's Campaign cell when it has one; the
    week's classroom list only when it is blank or the chart has no column."""
    said = config.campaign_says_spectrum(campaign)
    return config.is_charter(chart_date, classroom) if said is None else said


def people(values: List[List[str]]) -> List[Person]:
    """Everyone in EVERY chart on the tab — last week's carried chart too.

    Deliberately not blueink_docs.roster.parse_tab: that drops charts dated for
    another week, which is right for SENDING but wrong here. Quizzes and UIDs
    finish days after the start date, and those people are exactly the ones
    still sitting in the carried chart. Columns come from each chart's own
    header, by label.
    """
    out: List[Person] = []
    for ch in oc.find_charts(values):
        cols = ch["cols"]
        fi, la = cols.get("Name"), cols.get("Last Name")
        if not fi:
            continue
        fs = cols.get("Final Status")
        bg = cols.get("BG Status : Last Checked")
        bi = cols.get("Blue Ink")
        lo = cols.get("Location")
        cr = cols.get("Classroom")
        ob = cols.get(config.OV_BG_COL)
        cdate = oc.chart_date(ch)
        mapped = {c: cols[c] for c in config.COLUMNS if c in cols}
        extra = {c: cols[c] for c in config.CHARTER_BOXES if c in cols}
        for r in range(ch["start_row"], ch["end_row"] + 1):
            row = values[r - 1] if r - 1 < len(values) else []

            def cell(i):
                return row[i - 1].strip() if i and i - 1 < len(row) else ""

            first, last = cell(fi), cell(la)
            if not first or first == "Name":
                continue
            out.append(Person(
                first=first, last=last, row=r, final_status=cell(fs),
                cols=mapped,
                ticked={c: _truthy(cell(i)) for c, i in mapped.items()},
                cell_text={c: cell(i) for c, i in mapped.items()},
                bg_status=cell(bg), blue_ink=_truthy(cell(bi)),
                location=cell(lo) if lo else None, chart_date=cdate, status_col=fs or 0,
                classroom=cell(cr), charter=_charter(cdate, cell(cr),
                                                     cell(cols.get("Campaign"))),
                ov_bg_col=ob or 0, ov_bg=cell(ob),
                extra_cols=extra,
                extra_ticked={c: _truthy(cell(i)) for c, i in extra.items()}))
    return out


# Final Statuses that come only AFTER an Owner Submit went through -- a row
# that reads one of these was submitted even if nobody ticked the box (seven
# such rows on the rolling tab, 2026-12-01).
PAST_SUBMIT_WORDS = ("sara+ received", "activations email sent")


def past_owner_submit(p: Person) -> bool:
    """The OBCL says this person was owner submitted: the box, Final Status
    "Owner submitted", or a status that only comes after it."""
    s = (getattr(p, "final_status", "") or "").lower()
    ticked = getattr(p, "ticked", None) or {}
    return ("owner submit" in s or bool(ticked.get("Owner Submit"))
            or any(w in s for w in PAST_SUBMIT_WORDS))


def ov_bg_updates(everyone: List[Person], said: Dict[str, str], key) -> List[tuple]:
    """[(person, word)] for every "OV BG Status" cell that should read
    differently. `said` is {key(person): word} from THIS pass's reads --
    AT&T rows off RES-AT&T, Spectrum rows off Charter, never crossed.
    Somebody nobody read keeps whatever their cell says: unread is not "NA"
    (run._ov_bg_read only says NA off a complete read).

    OWNER SUBMITTED IS PASSED, read or not (Megan 2026-12-01: "The ownerville
    background status can't be pending if they've been owner submitted").
    OwnerVille takes no Owner Submit before the background check passes, and
    a rep from an old week is no longer on its roster to ask."""
    out = []
    for p in everyone:
        if not p.ov_bg_col:
            continue
        word = OV_PASSED if past_owner_submit(p) else said.get(key(p))
        if word and word != p.ov_bg:
            out.append((p, word))
    return out


def owner_submitted(p: Person) -> bool:
    """Already owner-submitted — Final Status says so, or the box is ticked.
    Owner Submit needs every other step done first, so there is nothing left
    to look up (Megan 2026-09-21: re-searching them "is a waste of time")."""
    return ("owner submit" in (p.final_status or "").lower()
            or bool(p.ticked.get("Owner Submit")))


def no_show(p: Person, today=None) -> bool:
    """Blank Final Status AND blank Location once their start day has passed
    = never came. Digi Docs only adds people who show up, so OwnerVille has no
    record of them — searching cost ~10 min a pass for 15 such rows on
    2026-09-21 (Sung Par, Antashia Rich: "0 entries" under Show All). On their
    start day itself they're still checked: the status just isn't filled yet."""
    import datetime as _dt
    today = today or _dt.date.today()
    if p.location is None:              # no Location column: can't tell, so no
        return False
    if (p.final_status or "").strip() or p.location.strip():
        return False
    # Anything already ticked means they DID come — Govany Torres (row 54,
    # 2026-09-21): blank status + location, but docs/quizzes/headshot/UID all
    # done and ready to owner-submit. Only a row with NOTHING done is a no-show.
    if any(p.ticked.values()) or p.blue_ink:
        return False
    return bool(p.chart_date and p.chart_date < today)


def to_check(everyone: List[Person]) -> List[Person]:
    """People worth an OwnerVille lookup: something still open, not gone,
    not already owner-submitted -- UNLESS the Owner Submit box or the UID box
    is still open.

    WHY THE EXCEPTION (Megan 2026-11-30, Heather Calisto): Final Status read
    "Owner submitted" (set by hand) while the Owner Submit box sat unticked and
    red, and her UID read Requested in OwnerVille with nothing on the OBCL --
    because a Final Status of "Owner submitted" meant she was never looked up
    again. The UID comes back from AT&T days AFTER the submit, so it can only
    turn green on a lookup that still happens. The 2026-09-21 "waste of time"
    was a 20-second search box per person; since 2026-11-21 the whole roster
    comes in one request, so asking costs nothing."""
    return [p for p in everyone
            if p.open_columns and not _gone(p.final_status)
            and not no_show(p)
            and (not owner_submitted(p)
                 or any(c in p.open_columns
                        for c in ("Owner Submit", UID_COL)))]


def earned(p: Person, done: Dict[str, object]) -> List[str]:
    """Columns to tick for `p`, given ov_table.done_columns' answer.

    Only a literal True ticks — False (not done) and None (header missing,
    so unread) both leave the box alone. Already-ticked columns are never
    returned, and nothing here ever un-ticks. A UID that is only "Requested"
    is NOT a tick -- see uid_requested: it shows as a green RQ instead.
    """
    return [c for c in p.open_columns if done.get(c) is True]


UID_COL = "UID Request"


def uid_requested(p: Person, done: Dict[str, object]) -> bool:
    """Should this row's UID Request cell read "RQ" (painted green)?

    Megan 2026-11-30 (Heather Calisto): "it should be an orange RQ if
    requested, then go to a green check if passed" -- and later that night,
    "make the RQ in UID the same green color so we can see the red unsent more
    easily". So RQ is painted DONE green; only a box nobody has started is red. OwnerVille's "Requested"
    means the rep sent the form and AT&T has not answered with a UID yet
    (ov_table.uid_cell). So: Requested -> the cell holds the TEXT "RQ", painted
    green; the UID number arriving -> `earned` ticks it TRUE and it paints
    green like every other done box. Never over a tick, never on a column this
    row skips (Spectrum), and not rewritten when it already says RQ."""
    from automations.obcl_ov_sweep import ov_table
    return (UID_COL in p.open_columns
            and done.get(UID_COL) == ov_table.UID_REQUESTED
            and (p.cell_text.get(UID_COL, "") or "").strip().upper() != "RQ")


def stale_ticks(p: Person, done: Dict[str, object]) -> List[str]:
    """Boxes ticked on the OBCL that OwnerVille positively says are NOT done.

    The inverse of `earned`, and deliberately much more cautious than it, because
    ticking a box that was already true costs nothing while UN-ticking one
    erases somebody's work.

    WHY THIS EXISTS. Ammi Rojas' row had UID Request = TRUE while OwnerVille had
    never granted the UID, so she sat unsubmitted with every box on her row
    green and nothing to explain it (Megan, 2026-09-28: "you can uncheck if it's
    not true"). A checkbox the sweep only ever ticks ON can never recover from a
    premature hand-tick.

    FOUR RULES, each one a way to erase real work:

    1. A literal False only. `done_columns` answers True / False / None, and
       None means the header was not read -- never an untick.
    2. The caller must pass a COMPLETE View Progress read, and must not call
       this for anybody not found in OwnerVille. Half a read looks exactly like
       a person who has done nothing.
    3. OWNER SUBMIT IS NEVER UNTICKED. Un-ticking it puts the person back in the
       submit queue, and the submit is an attestation to the campaign that
       cannot be withdrawn -- a false untick there is the one mistake in this
       module that cannot be taken back. A disagreement on that column is for a
       human to look at.
    Headshot Photo IS clearable (Megan 2026-09-28: "Yes, headshots included"),
    but it is the one column here with a SECOND WRITER: the Headshot Bot ticks
    it every 5 minutes for photos that arrived through Slack. If the bot ever
    ticks without its upload showing in OwnerVille's Upload Documents, that box
    will flip on a 5-minute cycle -- cleared here, re-ticked there. See
    config.NEVER_UNTICK: the gated dry list is how we find out whether the two
    sources disagree at all before any of it is switched on.
    """
    return [c for c in config.COLUMNS
            if c not in config.NEVER_UNTICK
            and c not in p.skipped_columns
            and c in p.cols
            and p.ticked.get(c)
            and done.get(c) is False]


def sheet_bg_pending(p: Person) -> bool:
    """Owner Submit YELLOW straight off the sheet (Megan 2026-09-21: "that
    group of pending BGs"): every other sweep box on the row is ticked — Digi
    Docs, Quizzes, Headshot, UID (Blue Ink doesn't count) — and the BG is still
    pending: BG Status says Pending ("Taken - Pending") or Unperformable (Megan,
    same day: "and the unperformables that have everything else done"), or
    Final Status says "Pending on OV" (Faith Moss). Needs no OwnerVille read."""
    others = [c for c in config.COLUMNS if c != "Owner Submit" and c in p.cols]
    if not others or not all(p.ticked.get(c) for c in others):
        return False
    # Blue Ink does NOT block yellow (Megan 2026-09-21, David Dean / Jomanah
    # Bennett): it's outside OwnerVille onboarding, so it can't hold up the
    # owner submit.
    bg = (p.bg_status or "").lower()
    return ("pending" in bg or "unperformable" in bg
            or "pending on ov" in (p.final_status or "").lower())


def paint_plan(everyone: List[Person], ticked_now=(), ready_rows=(),
               bg_pending_rows=(), sheet_only: bool = False, rq_rows=()):
    """[(person, column, colour)] for EVERY sweep column of every active
    person — not only the boxes this pass ticked (Megan 2026-09-21: hand-ticked
    boxes were left white). Ticked (before or now) = GREEN; Owner Submit ready
    to submit = BLUE; Owner Submit done-but-BG-pending = YELLOW; anything else
    = LIGHT RED. Quit / terminated / no-show
    rows are left alone."""
    now = set(ticked_now)
    ready = set(ready_rows)
    bg_wait = set(bg_pending_rows)
    rq = set(rq_rows)
    out = []
    for p in everyone:
        if _gone(p.final_status) or no_show(p):
            continue
        for c in config.COLUMNS:
            if c not in p.cols:
                continue
            if p.ticked.get(c) or (p.row, c) in now:
                out.append((p, c, config.DONE_GREEN))
            elif c == UID_COL and (p.row in rq or (p.cell_text.get(c, "")
                                                  or "").strip().upper() == "RQ"):
                # Requested, no UID back from AT&T yet: green RQ (Megan
                # 2026-11-30). The number arriving ticks it -> green above.
                out.append((p, c, config.UID_RQ_GREEN))
            elif p.charter and c in config.CHARTER_NA:
                # Charter rep: an AT&T-only box does not apply (config note).
                out.append((p, c, config.NOT_APPLICABLE_GREY))
            elif p.charter and c in config.CHARTER_NO_SUBMIT:
                # Charter's owner submit happens in the Charter programme,
                # which this sweep does not read -- leave the colour alone
                # rather than call it blue, yellow or red off the AT&T one.
                continue
            elif c == "Owner Submit" and p.row in ready:
                out.append((p, c, config.READY_BLUE))
            elif c == "Owner Submit" and (p.row in bg_wait
                                          or sheet_bg_pending(p)):
                out.append((p, c, config.BG_PENDING_YELLOW))
            elif c == "Digi Docs":
                # NOT SIGNED YET -> LEAVE THE COLOUR ALONE (Megan 2026-11-30:
                # "the OBCL is supposed to change to a green background once
                # sent and then check green when completed"). Green-on-send is
                # painted by Digi Docs itself and by the team's hand sends; this
                # sweep can only see "signed", so painting red here wiped 23
                # sent-but-unsigned cells back to red at the 15:00 pass.
                continue
            elif c == "Owner Submit" and sheet_only:
                # Without an OwnerVille read we can't know blue (or the OV-only
                # yellow) — leave the last Lucy pass's colour alone rather than
                # overwrite it with red (2026-09-21: wiped Govany Torres' blue).
                continue
            else:
                out.append((p, c, config.NOT_FOUND_RED))
    return out


# Final Status values this sweep may move ON to "Owner submitted" — all
# EARLIER in the process. Anything else (Activations Email sent, Sara+
# Received, MISSING ID, Terminated, ...) is left exactly as a person set it.
#
# THESE ARE THE DROPDOWN'S OWN WORDS, lowercased, and they have to be all of
# them: the tab says "Pending on OV (Email Sent)", so the bare "pending on ov"
# never matched and a submitted rep sat on it until somebody noticed
# (2026-12-22). UNPERFORMABLE is a hold on the way to submit, not an ending --
# Owner Submit ticked means the hold is over.
STATUS_BEFORE_SUBMIT = {"", "showed up to cr", "pending on ov",
                        "pending on ov (email sent)", "needs blueink",
                        "waiting on bgc", "unperformable"}
OWNER_SUBMITTED = "Owner submitted"      # the dropdown's exact spelling


def sent_back(p) -> bool:
    """Final Status holds Charter's send-back note (config.SENT_BACK_PREFIX)."""
    return (getattr(p, "final_status", "") or "").strip().lower().startswith(
        config.SENT_BACK_PREFIX.strip().lower())


def status_updates(everyone: List[Person], ticked_now=()) -> List[Person]:
    """People whose Final Status should now read "Owner submitted" (Megan
    2026-09-21): Owner Submit ticked AND Blue Ink ticked — someone still
    missing Blue Ink stays "Needs BlueInk"."""
    now = set(ticked_now)
    out = []
    for p in everyone:
        if not p.status_col or _gone(p.final_status):
            continue
        submitted = (p.ticked.get("Owner Submit")
                     or (p.row, "Owner Submit") in now)
        if (submitted and p.blue_ink
                and ((p.final_status or "").strip().lower()
                     in STATUS_BEFORE_SUBMIT or sent_back(p))):
            out.append(p)
    return out
