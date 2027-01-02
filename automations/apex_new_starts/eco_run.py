"""New starts -> Apex, on the office's OWN computer.

Megan, 2026-11-06: "what if the ICDs relay machine also just logs into apex and
blueink -- the admin is just saying the task should run and who to run it for?"

The admin holds neither login. This machine holds both: that office's Blue Ink
key and an Apex session its owner signed into by hand (`icd_alerts.apex_signin`,
the same rule as box_signin -- no password is ever typed by Lucy). So the admin
presses a button, the relay carries one fact -- WHICH WEEK -- and everything
else happens here.

    admin    -> relay   "apex_week, week of 2026-11-02"      (admin session)
    here     <- relay   that job, handed out once            (office key)
    here     -> relay   who went in, who needs a hand        (office key)

WHO IS IN THE WEEK IS DECIDED HERE, NOT BY THE ADMIN. The job carries a date
and nothing else. This machine reads its own office's OBCL board for that week
-- whoever turned up and is still on it -- so a stale or edited list cannot be
posted in from outside. The same reasoning as the account-number guard on
background checks. (Until 2026.12.10.9 it read the training calendar instead;
see `from_the_board` for why it stopped.)

THE SOCIAL. From 2026-11-06 this machine may hold one, which Megan decided
after noting that the operator already previews the signed tax document and
copies the number out by hand. It is asked for only when this is actually going
to type it (`live`), it arrives wrapped as a `Secret`, it is never written down
and it cannot reach the result: `json.dumps` refuses a Secret, so a mistake
here fails loudly rather than posting a Social to a Google Sheet. A dry run
never asks for one at all.

WHAT THIS DOES AND DOES NOT DO YET. The whole pipeline up to the typing is
here and testable: roster -> Blue Ink -> per-person values -> what is ready and
what is missing. The typing itself calls the existing Apex path, which has only
ever been driven with somebody watching, so `live=True` is deliberately gated
and the default is a dry run that reports exactly what it would do.
"""
from __future__ import annotations

import datetime as dt
import re
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from automations.apex_new_starts import apex
from automations.apex_new_starts import blueink_data as BID

KIND = "apex_week"


@dataclass
class Starter:
    """One person off the OBCL board, shaped the way `apex_values` expects a
    board Candidate. Separate from board.Candidate on purpose: this one has no
    sales-board row, no trainer and no roll -- inventing those to satisfy a
    constructor would be inventing data.
    """
    name: str
    email: str = ""
    phone: str = ""
    gender: str = ""
    hire_date: Optional[dt.date] = None
    source: str = "onboarding board"


def _board_day(text) -> Optional[dt.date]:
    """A board date cell -> a date, or None. NEVER raises.

    The board writes m/d/Y. A cell that holds anything else -- a word, a
    half-typed date, a blank -- comes back None so the caller falls back
    rather than putting a guess on a payroll record.
    """
    said = str(text or "").strip().split()[:1]
    if not said:
        return None
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y"):
        try:
            return dt.datetime.strptime(said[0], fmt).date()
        except ValueError:
            continue
    return None


def from_the_board(rows: List[Dict], log=print) -> List[Dict]:
    """The OBCL board's week -> who goes to Apex, in the shape `starters` reads.

    WHY THE BOARD AND NOT THE TRAINING CALENDAR (Megan, 2026-12-10: "use the
    OBCL EXT that I've been building"). This job used to walk the office's
    ApplicantStream calendar itself, and on Raf's box that walk lost its page
    at the very first click six times running across four releases -- under
    the agent and detached, held and unheld -- while the board pass, which
    walks the same calendar every half hour, kept the board current. The board
    already holds the answer: `Showed Up` is ticked off ApplicantStream by that
    pass, and a removal (`Terminated`) is somebody the ICD took off. So the
    job reads the board -- one relay call, no browser, no AppStream login to
    share with the resume push.

    WHO GOES: a row that turned up (`Showed Up` holds a date) and is not
    removed. Nobody else -- the same two rules the calendar read and the
    removal check applied between them:

      * blank `Showed Up` -- nobody has said they came. Not a guess either way;
        the next press picks them up once the pass ticks them.
      * `No Show` -- ApplicantStream says they did not come.
      * removed -- "you should only add those then NOT removed from the OBCL"
        (Megan, 2026-11-11). An Apex record is payroll with no undo.

    Phone as the calendar gave it: digits, last ten.

    EACH PERSON'S OWN START DAY. This used to carry no `started`, so every
    record on a week took the week's MONDAY as its hire date -- wrong for
    anybody who began later in the week, on a payroll record with no undo.
    The board's own `Start` cell is carried instead, and `starters` still
    falls back to the Monday for a row that has none.
    """
    from automations.icd_onboarding import board as B
    out, seen = [], set()
    removed = blank = no_show = 0
    for r in rows or []:
        first = str(r.get("Name") or "").strip()
        last = str(r.get("Last Name") or "").strip()
        if not first:
            continue
        # SHOWING UP IS WHAT DECIDES, NOT WHETHER THEY ARE STILL HERE.
        # Megan, 2026-12-16: "anyone who showed up to day 1 (marked yes in
        # appstream) should be added", and earlier the same week: "they
        # could have got it terminated day 3 and they would still need paid
        # for day 1 and 2". A termination used to drop them before anyone
        # looked at whether they had worked, so somebody who turned up on
        # Monday and was let go on Tuesday was never put on payroll at all.
        rank = B.showed_up_rank(r.get(B.SHOWED_UP))
        if rank != 2:
            # Not here on day one: a termination is just how a no-show is
            # written down, so it is counted as the no-show it is.
            if str(r.get(B.TERMINATED_AT) or "").strip():
                removed += 1
                log("    off the board: %s %s (%s)" % (
                    first, last,
                    str(r.get(B.REMOVED_WHY) or "").strip() or "removed"))
            elif rank == 1:
                no_show += 1
            else:
                blank += 1
            continue
        if str(r.get(B.TERMINATED_AT) or "").strip():
            log("    %s %s showed up on day one and was terminated after -- "
                "still going to Apex, so the days worked can be paid"
                % (first, last))
        email = str(r.get("Email") or "").strip()
        phone = re.sub(r"\D", "", str(r.get("Phone") or ""))[-10:]
        key = email.lower() or (first.lower(), last.lower(), phone)
        if key in seen:
            continue
        seen.add(key)
        out.append({"first_name": first, "last_name": last, "email": email,
                    "phone": phone, "started": _board_day(r.get(B.START)),
                    "showed_up_on": _board_day(r.get(B.SHOWED_UP))})
    log("  on the board this week: %d turned up and are still on; %d removed, "
        "%d marked no show, %d not marked yet" % (len(out), removed, no_show,
                                                  blank))
    return out


def starters(rows: List[Dict], day: Optional[dt.date] = None) -> List[Starter]:
    """Board rows (`from_the_board`) -> Starters. No row carries a training
    date, so the start date is the week's Monday."""
    out = []
    for r in rows:
        name = ("%s %s" % (r.get("first_name", ""), r.get("last_name", ""))).strip()
        if not name:
            continue
        out.append(Starter(name=name, email=r.get("email", ""),
                           phone=r.get("phone", ""),
                           hire_date=r.get("started") or day))
    return out


def _folded(name) -> str:
    """A name compared on its letters only, for matching an admin's say-so.

    Deliberately plain: case and punctuation fold away, nothing else. An
    override is somebody naming ONE person, and a fuzzy match here could
    apply their decision to a different person's Social.
    """
    import re as _re
    return " ".join(sorted(
        _re.sub(r"[^a-z ]", "", str(name or "").lower()).split()))


def _packet_contradicts_itself(hire) -> str:
    """"" unless the packet's own two pages disagree about the surname.

    "THE PACKET WINS" (see `_name_disagreement`) settles packet-vs-AppStream.
    It cannot settle a packet that contradicts ITSELF, because then nobody can
    say which page is "the packet". One of the 12/14 week signed an I-9 whose
    Last Name box reads 'Name' -- the field's own label typed into it -- while
    the W-4 on the same packet says her real surname. Letting the packet win
    there puts 'Name' on a payroll record, under a name no one would query
    until payday.

    So this HOLDS, where a disagreement with AppStream only reports. It fires
    on nothing else: the two pages agree for everybody else in that week, and
    a packet missing either name is left to the checks that already cover it.
    """
    import re as _re
    if hire is None:
        return ""
    fold = lambda t: _re.sub(r"[^a-z]", "", str(t or "").lower())  # noqa: E731
    i9 = fold(hire.values.get("last"))
    w4 = fold(hire.values.get("w4_last"))
    if not i9 or not w4 or i9 == w4:
        return ""
    return ("the packet disagrees with itself about this surname — the I-9 "
            "says %r and the W-4 says %r, so neither can be typed until "
            "somebody says which is right"
            % (hire.values.get("last"), hire.values.get("w4_last")))


def _name_disagreement(person, hire) -> str:
    """"" when the packet and AppStream agree about this person's name.

    Compared on the letters only: "McCrobie" vs "Mccrobie" is the same name
    written two ways, while "Davis" vs "Dav" is not. A packet that is simply
    missing a name is somebody else's problem (plan already holds them for a
    missing packet).
    """
    import re as _re

    def fold(t):
        return _re.sub(r"[^a-z]", "", str(t or "").lower())

    want = str(getattr(person, "name", "") or "").split()
    if not want or hire is None:
        return ""
    theirs_last, theirs_first = fold(hire.values.get("last")), \
        fold(hire.values.get("first"))
    ours_last, ours_first = fold(want[-1]), fold(want[0])
    bad = []
    if theirs_last and ours_last and theirs_last != ours_last:
        bad.append("last name: the signed packet says %r, AppStream says %r"
                   % (hire.values.get("last"), want[-1]))
    if theirs_first and ours_first and theirs_first != ours_first:
        bad.append("first name: the signed packet says %r, AppStream says %r"
                   % (hire.values.get("first"), want[0]))
    if not bad:
        return ""
    # THE PACKET WINS (Megan, 2026-12-12: "the packet will be truth since
    # that's what the applicant actully fills out"). This used to hold the
    # person for an admin to pick a spelling, which left two people of a
    # live week uncreated every run. The applicant typed their own name on
    # their own I-9; AppStream's copy was typed by somebody else.
    #
    # It is still said out loud on every run, because the mismatch is worth
    # seeing: a typo on a packet ("Chrisjen Dav", 2026-11-15) now reaches
    # the payroll record, and the only place that shows up is this line.
    return ("the packet and AppStream spell this name differently — the "
            "packet is what gets typed — " + "; ".join(bad))



def _on_the_obcl(name: str) -> bool:
    """Is this person on a D2D OBCL chart at all?

    The OBCL is the record of who turned up, and it is also what Blue Ink
    sends packets from, so a name missing here explains a missing packet
    without anybody having to guess. Read across the dated tabs rather than
    one week's, because a person who starts mid-week lands on the chart for
    the week they actually started.

    A sheet that cannot be read answers True: "we could not check" must
    never read as "they did not show".
    """
    try:
        from automations.recruiting_report import fill as _fill
        from automations.blueink_docs import config as _cfg
        wb = _fill._client().open_by_key(_cfg.SHEET_ID)
    except Exception:  # noqa: BLE001
        return True
    want = _fold(name)
    try:
        for title in [w.title for w in wb.worksheets()
                      if "OBCL" in (w.title or "")][:6]:
            rows = wb.worksheet(title).get_all_values()
            for r in rows:
                if want and want in _fold(" ".join(str(c) for c in r)):
                    return True
    except Exception:  # noqa: BLE001
        return True
    return False

def plan(people: List[Starter], hires: Dict[str, BID.NewHire],
         log=print, office_key: str = "", watched: bool = False,
         settings: Dict = None, ssn_i9_ok=None) -> Dict:
    """Who can go in, and why anybody cannot -- without touching Apex.

    Returns {ready: [(Starter, values)], blocked: [{name, why}]}. Nothing is
    invented: a gap is reported and the person is held back, never filled with
    a placeholder that lands on a payroll record.
    """
    # values, not run: run.py imports the sales board and so Google Sheets,
    # and an office Mac reads a calendar, not a board.
    from automations.apex_new_starts import values as V

    ready, blocked = [], []
    for p in people:
        hire = hires.get(p.name)
        if hire is None or hire.missing_packet:
            # WHICH OF THE TWO IT IS. "No signed Blue Ink packet" covered a
            # packet nobody signed AND a packet that was never sent, and the
            # second is not this report's problem to type around: WE send
            # those (Megan, 1/2: "we are the ones who send them ... they
            # can't just not have one at all").
            #
            # And when it was never sent, the reason is almost always that
            # the person is not on the D2D OBCL at all. That sheet is what
            # Blue Ink sends from, and it is the record of who actually
            # turned up: six people on 12/31 sat on an office board marked
            # showed up, were on no OBCL chart, and so were never sent
            # anything. Megan, 1/2: "if they aren't on the OBCL then they
            # didn't show." So say THAT, rather than sending somebody off to
            # type a record for a person who was never there.
            why = "no signed Blue Ink packet — type this one by hand"
            if hire is None and not _on_the_obcl(p.name):
                why = ("not on the D2D OBCL for this week, so they did not "
                       "show — no packet was ever sent, and nothing should "
                       "be typed until the OBCL says they turned up")
            blocked.append({"name": p.name, "why": why})
            continue
        # THE NAME ON THE PACKET MUST MATCH APPSTREAM. Chrisjen Davis wrote
        # "Dav" in the Last Name box of his own I-9, so the packet said
        # Chrisjen Dav while AppStream -- which is what seeded the board --
        # said Chrisjen Davis. Creating him would have put "Chrisjen Dav" on
        # a payroll record, and nothing downstream would ever have matched
        # him again (Megan, 2026-11-15: "we would look at app stream and
        # flag it for the admin to approve what is correct and then you run
        # it").
        #
        # Nothing guesses which spelling is right -- a nickname, a married
        # name and a typo all look the same from here. It holds, and says
        # what each source claims.
        # TWO DIFFERENT SOCIALS ON ONE PACKET -- held before anything else.
        # Of the 12/14 week, two packets carry the Social twice with two
        # different numbers, one digit apart. Whichever page a run happens to
        # read first decides what lands on payroll, and a wrong Social is the
        # one error nobody sees until payday and nobody can undo.
        if hire is not None and getattr(hire, "ssn_conflict", False):
            # UNLESS AN ADMIN HAS LOOKED AND SAID WHICH PAGE IS RIGHT.
            # Megan, 2026-12-18, about one of them: "Alex's I9 has his
            # correct socail on it". A person named here is let through on
            # the I-9's number -- which is the one `extract` keeps anyway --
            # and the decision is said out loud on every run, because it is
            # somebody's word standing in for a packet that disagrees with
            # itself. Per name only: there is no blanket "I-9 always wins",
            # because the other conflicting packet this week has an I-9 that
            # is wrong in four other places.
            if _folded(p.name) in {_folded(n) for n in (ssn_i9_ok or ())}:
                log("  %s: the packet's two pages give different socials — "
                    "an admin said the I-9's is the right one, so that is "
                    "what gets typed" % p.name)
            else:
                blocked.append({"name": p.name,
                                "why": "the packet carries two DIFFERENT "
                                       "social security numbers — the I-9's "
                                       "and the W-4's are not the same "
                                       "number, so neither can be typed "
                                       "until somebody says which is right"})
                continue
        torn = _packet_contradicts_itself(hire)
        if torn:
            blocked.append({"name": p.name, "why": torn})
            continue
        said = _name_disagreement(p, hire)

        # PASSED ONLY WHEN THERE IS SOMETHING TO PASS. `apex_values` reads
        # the office's answers itself on a machine that can (a Lucy, the
        # Hub); `settings` is the hand-in for the machine that cannot. Always
        # naming the argument would also break every stand-in for this call
        # that was written before it existed, which is a lot of them.
        values = (V.apex_values(p, hire, office_key, settings=settings)
                  if settings else V.apex_values(p, hire, office_key))
        if said:
            # A NOTE, NOT A HOLD. `_name_dispute` was the old key and three
            # places refused to create anybody carrying it; the name is
            # settled now, so it travels under a name nothing gates on.
            values["_name_note"] = said
        # Rate of Pay is in here because Apex REFUSES THE SAVE without one,
        # and because it is the office's own number -- an office nobody has
        # asked has none, and that must hold the person back rather than
        # quietly paying them Alphalete's rate (Megan, 2026-11-12).
        # GENDER IS IN HERE NOW (Megan, 2026-11-13: "we need to only run on
        # the ones I gave you genders for"). Apex refuses the profile tab
        # without one, so starting somebody who has none does not fail
        # early -- it saves the employment tab and then stops, leaving a
        # part-filled record and a person who looks half done. Nothing
        # guesses a gender, so a blank one holds them here, before anything
        # is typed.
        # THE TWO STATE FIELDS HOLD TOO (2026-11-22). `values.apex_values`
        # already DROPS pay_state and tax_state for an office that has not
        # answered them, and says why: "so the person is held back and named
        # rather than filed under another company's state". The drop worked;
        # the hold did not, because this list never named them. Measured that
        # day: 0 of 41 offices have answered either, so all 26 of Raf's week
        # came back "ready" with no State Working In and no State to be taxed
        # in -- which a live run either gets refused for mid-save, leaving the
        # part-filled record described just above, or lands as a blank state
        # on a tax record.
        #
        # Raf's own Apex work does not come through here: the Hub card's
        # button calls apex_values with NO office_key, so nothing is dropped
        # and his records keep Texas and his rate. This path is the ECO build.
        PACKET = ("dob", "address1", "city", "zip")
        FROM_THE_OFFICE = ("rate", "pay_state", "tax_state")
        gaps = [lbl for lbl in PACKET + FROM_THE_OFFICE + ("gender",)
                if not values.get(lbl)]
        # A BLANK GENDER HOLDS, WATCHED OR NOT. Gender is assumed from the
        # first name (Megan, 2026-11-24: "remember that we're assuming gender
        # based on name"), and `gender_suggest` deliberately returns blank
        # rather than flip a coin on a name like Kimble.
        #
        # An earlier cut let a watched run through on a blank and left the
        # Gender dropdown for the person to set on the form. Megan,
        # 2026-11-24: "no, I shouldn't have to fill anything on apex" -- that
        # is the one thing this is supposed to spare them. So gender is
        # confirmed BEFORE the fill now, in the pop-up the Send button raises
        # or with --gender on a one-person sitting, and then it is TYPED like
        # every other value. A blank still holds, because the alternative is
        # guessing onto a payroll record with no undo.
        #
        # `watched` therefore no longer relaxes anything here. It is still
        # accepted because supervised.py passes it; it is a candidate for
        # removal, not a switch that does something subtle.
        if gaps:
            # Named by WHERE THE ANSWER LIVES, because each sends somebody
            # somewhere different: the packet means Blue Ink, the enrolment
            # means ask the ICD, the gender means the board. One message that
            # says "missing pay_state" sends them to read a packet that was
            # never going to have it.
            ours = [g for g in gaps if g in FROM_THE_OFFICE]
            theirs = [g for g in gaps if g in PACKET]
            says = []
            if theirs:
                says.append("their packet is missing " + ", ".join(theirs))
            if ours:
                nice = {"rate": "Rate of Pay", "pay_state": "State Working In",
                        "tax_state": "State to be taxed in"}
                says.append("this office's enrolment has no %s — ask the ICD "
                            "and add it" % ", ".join(nice[g] for g in ours))
            if "gender" in gaps:
                says.append("no gender — %r is not a first name the guesser "
                            "will call, so it has to be confirmed before the "
                            "send (the pop-up, or --gender on a sitting). "
                            "Nothing here guesses it onto a payroll record"
                            % (p.name.split()[0] if p.name.split() else p.name))
            why = "; ".join(says)
            blocked.append({"name": p.name, "why": why})
            continue
        ready.append((p, values))
    log("  %d ready, %d held back" % (len(ready), len(blocked)))
    return {"ready": ready, "blocked": blocked}


def _result(week_start: dt.date, *, status: str, added=(), blocked=(),
            error: str = "", counted: int = 0, live: bool = False,
            apex=None, people=None) -> Dict:
    """The job's answer. Plain JSON -- names and reasons, never a number.

    Built in one place so there is one thing to read when asking "could a
    Social end up on the relay?". It cannot: nothing here comes from `ssn`,
    and a Secret would make json.dumps raise on the way out.
    """
    out = {"status": status, "week_start": week_start.isoformat(),
           "counted": counted, "added": list(added),
           "needs_hand": [dict(b) for b in blocked],
           "mode": "live" if live else "dry"}
    if error:
        out["error"] = error
    if people is not None:
        # THE PREVIEW'S LIST: name and the gender that would be used, so the
        # person sending can change one before they press Send. Names and
        # one word each -- nothing from the packet, same rule as the rest.
        out["people"] = [dict(p) for p in people]
    if apex is not None:
        # WHAT APEX ALREADY HOLDS, beside what the data says is ready. Names
        # only -- the same rule as everything else in here.
        out["apex"] = {k: list(v) for k, v in apex.items()}
    return out


def _fold(text) -> str:
    """One spelling of a name, for matching what a person typed to a row."""
    import re as _re
    return _re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def run_week(week_start: dt.date, *, office_appstream: str, office_key: str = "",
             live: bool = False, log=print, genders: Dict = None,
             preview: bool = False, office_settings: Dict = None,
             create_new=(), only=(), ssn_i9_ok=(),
             showed_up_on: Optional[dt.date] = None) -> Dict:
    """The whole job. Returns a result dict; raises nothing the caller must
    catch for correctness (office_jobs also guards, belt and braces).

    `office_appstream` is no longer read -- who is in the week comes off the
    board by `office_key` -- and stays in the signature so nothing that calls
    this has to change with it."""
    monday = week_start - dt.timedelta(days=week_start.weekday())
    # THE OBCL BOARD, NOT THE CALENDAR (`from_the_board` says why). A board
    # that cannot be read is NOT a week with nobody in it: "0 new starts"
    # here would quietly leave real people off payroll.
    try:
        board_rows = _board_rows(office_key, monday, log=log)
    except Exception as e:  # noqa: BLE001
        return _result(monday, status="error", live=live,
                       error="could not read the onboarding board: %s: %s"
                             % (type(e).__name__, str(e)[:300]))
    picked = from_the_board(board_rows, log=log)
    # THE DAY THEY START, not the Thursday after it (Megan, 2026-12-28: "we
    # should add them to apex the same day they start going forward so them
    # being terminated in apex shouldn't be a thing").
    #
    # WHY THE DAY MATTERS AT ALL. The add used to run Thursday or Friday of
    # the first week (run.GOOD_DAYS), days after people began. Anybody let go
    # in between reached Apex already terminated in OwnerVille, and Apex keeps
    # such a record read-only -- maintained through TeleMapper, no Status
    # buttons -- so there was no way to set them Active from here afterwards.
    # Adding on the start day puts the record in before that can happen.
    #
    # SHOWING UP IS THE TRIGGER, NOT THE START CELL (Megan, 2026-12-28: "we
    # need to just get it where they get added the same day they show up").
    # The two are the same day for almost everybody, and where they differ
    # the tick is the one that means a person really turned up: `Start` is
    # what was planned for them, `Showed Up` is what happened. A planned day
    # cannot put somebody on payroll.
    #
    # THE HIRE DATE IS A SEPARATE QUESTION and still comes from `Start`
    # (see `starters`): which day to ADD somebody on, and which day their
    # record SAYS they were hired, are not the same thing.
    if showed_up_on is not None:
        before = len(picked)
        picked = [p for p in picked
                  if (p.get("showed_up_on") or p.get("started")) == showed_up_on]
        log("  showed up %s: %d of %d on the board"
            % (showed_up_on.isoformat(), len(picked), before))
    people = starters(picked, day=monday)
    # ONE PERSON, WHEN ONE PERSON IS WHAT IS MISSING. Megan, 2026-12-16:
    # "why are we running all of them when we know just one is missing".
    # A week is thirty-odd people and forty minutes; a name that is already
    # done is opened, read and closed again for nothing, and the answer
    # about the one who matters arrives at the end of all of it.
    #
    # It FILTERS the week, never adds to it: a name the board does not
    # carry is said out loud rather than invented, because the board is
    # what decides who is in a week.
    if only:
        want = {_fold(n) for n in only}
        # A Starter, NOT a dict -- `people` here is still board-shaped and
        # only becomes dicts further down. `.get` on one raises, which is
        # what turned a one-name run into an AttributeError (2026-12-16).
        keep = [p for p in people if _fold(getattr(p, "name", "")) in want]
        missed = sorted(want - {_fold(getattr(p, "name", "")) for p in keep})
        for m in missed:
            log("  asked for %r, who is not on this week's board -- skipped"
                % m)
        log("  running %d of %d on the board, by name" % (len(keep),
                                                          len(people)))
        people = keep
    if not people:
        return _result(monday, status="none", live=live, counted=0)

    # The Social is asked for ONLY when this run is going to type it.
    try:
        hires = BID.for_people(people, keep_ssn=live)
    except Exception as e:  # noqa: BLE001
        return _result(monday, status="error", live=live, counted=len(people),
                       error="Blue Ink: %s: %s" % (type(e).__name__, str(e)[:200]))

    # GENDER, BEFORE THE PLAN. `starters()` builds people from the training
    # calendar, which has no such column, so without this every single person
    # would be held for "no gender". It is guessed from the first name here
    # rather than read off the board (Megan, 2026-11-24) -- `plan` still holds
    # anybody it would not call, which is the point (Megan, 2026-11-13), and a
    # value somebody has already typed is never overwritten.
    # WHAT THE ADMIN CONFIRMED WINS OVER WHAT WAS GUESSED. Megan,
    # 2026-11-24: "when someone pushes the button to send to apex - we should
    # pop up the names and gender we assume - then the admin/icd sending can
    # change if they want before hitting send." So the guess is a DRAFT shown
    # before the send, and whatever comes back in the payload is an answer a
    # person gave. An answer is never re-guessed and never overwritten.
    said = {}
    if genders:
        from automations.icd_onboarding import board as _B
        said = {_B._fold(k): v for k, v in (genders or {}).items() if v}
    guessed = _genders_for(people, log=log)
    from automations.icd_onboarding import board as _B
    byk = {_B._fold(k): v for k, v in (guessed or {}).items()}
    for _p in people:
        if _p.gender:
            continue
        key = _B._fold(_p.name)
        _p.gender = said.get(key) or byk.get(key, "")
    if said:
        log("  %d gender(s) confirmed by the person sending" % len(said))

    # THE POP-UP'S DATA. A preview opens nothing and saves nothing: it is the
    # list the admin is shown before they press Send -- every name in the
    # week, the gender we would use, and whether that came from a person or
    # from the guesser. Built from the SAME people list the send will use, so
    # what is confirmed is what goes in.
    if preview:
        return _result(
            monday, status="preview", live=False, counted=len(people),
            added=[], blocked=[],
            people=[{"name": _p.name,
                     "gender": _p.gender,
                     "from": ("confirmed" if _B._fold(_p.name) in said
                              else ("guessed" if _p.gender else "unknown"))}
                    for _p in people])

    # NAMED ONLY WHEN HANDED IN, for the same reason `plan` does it below:
    # the stand-ins for this call in the tests predate the argument.
    # NAMED ONLY WHEN THERE IS SOMETHING TO NAME, for both of these. The
    # stand-ins for this call in the tests predate the arguments, and passing
    # one unasked turns a stub into a TypeError rather than a test failure
    # that says what changed.
    extra = {}
    if office_settings:
        extra["settings"] = office_settings
    if ssn_i9_ok:
        extra["ssn_i9_ok"] = ssn_i9_ok
    got = plan(people, hires, log=log, office_key=office_key, **extra)
    if not live:
        # AND ASK APEX WHO ACTUALLY NEEDS ANYTHING (2026-11-23). "26 ready"
        # only ever meant "26 have complete data" -- it says nothing about
        # whether Apex already holds them. Alexis Justice and Brandon
        # Aceituno were both ACTIVE and both still sat on the Pending list,
        # so the plan named them as work and the only way to find out
        # otherwise was a supervised run, one person at a time.
        #
        # Read-only: triage opens no record and types nothing. If Apex cannot
        # be reached the dry run still answers with the data half it always
        # had and says the Apex half is unknown -- a plan that quietly
        # dropped back to the old meaning is what made this invisible.
        state = _apex_state([p for p, _ in got["ready"]], log=log)
        return _result(monday, status="dry_run", live=False,
                       counted=len(people),
                       added=[p.name for p, _ in got["ready"]],
                       blocked=got["blocked"], apex=state)

    # THE GATE IS CLEARED (Megan, 2026-11-24: "clear the gate"). It asked
    # for one thing -- somebody watches a record go in -- and that happened:
    # Luis Frias was filled by this code and saved on screen.
    #
    # EVERYTHING BELOW STILL SAVES TO A REAL PAYROLL RECORD, so the checks
    # that matter are the ones further in, not this flag: `plan` holds back
    # anybody with a gap, `fill_one` refuses a box that did not take its
    # value, and `save_tab` refuses a tab that is wrong or incomplete. The
    # flag only ever said "nobody has watched one yet", and now somebody
    # has.

    # NOBODY IS WATCHING THIS ONE -- no window on the owner's screen, so Lucy
    # signs in by herself with the owner's authenticator (auto_login).
    with apex.ApexSession(log=log, visible=False, auto_login=True) as s:
        s.require_login()
        out = fill_week(s.page, got["ready"], hires, monday,
                        genders=genders, log=log, create_new=create_new)
    added = out["added"]
    blocked = list(got["blocked"]) + out["blocked"]
    _tell_the_board(office_key, monday, added, log=log)
    _ask_the_board(office_key, monday,
                   {b["name"]: b["why"] for b in out.get("blocked", ())
                    if b.get("ask")}, log=log)
    return _result(monday, status="filled", live=True, counted=len(people),
                   added=added, blocked=blocked)


def _why_not_active(page, names, log=print) -> Dict:
    """READ-ONLY. What stands between each of these people and ACTIVE.

    WHY THIS EXISTS. A run can say "in Apex but not on Pending -- find them
    on All Employees" for a dozen people at once, and that sentence is the
    end of the line: nobody knows whether the record is terminated, half
    finished or waiting on one box, so nobody can say what would fix it.
    Megan asked for them active, not triaged (2026-12-15), and a guess at
    which control does that on somebody's real payroll record is the one
    guess worth nothing.

    So this OPENS each record and READS it. It presses Edit and nothing
    else: no box is typed, no dropdown opened, no Save pressed. What comes
    back is the Status the record itself shows and the labels of the actions
    it offers, which is what a person would look at.

    The names come from the office's own board by way of triage -- a list
    cannot be posted in from outside, same as the rest of this job.
    """
    from automations.apex_new_starts import drive
    out: Dict = {}
    for name in (names or []):
        parts = [x for x in str(name or "").split() if x]
        if len(parts) < 2:
            out[name] = {"read": "no surname to search on"}
            continue
        given, surname = parts[0], parts[-1]
        try:
            if not drive.open_roster_tab(page, "All Employees", log=log):
                out[name] = {"read": "could not open All Employees"}
                continue
            rows = drive.search_roster(page, surname, given, log=log)
            if rows is None:
                out[name] = {"read": "the search could not be run"}
                continue
            if not rows:
                out[name] = {"read": "no row on All Employees"}
                continue
            says = drive.roster_statuses(page, surname) or []
            if not drive.open_from_roster(page, [{"name": name}], log=log):
                out[name] = {"read": "row found but Edit did not open",
                             "roster_status": sorted(set(says))}
                continue
            # THE RECORD ITSELF, as a person would read it. Labels only --
            # nothing here presses anything.
            seen = page.evaluate(
                r"""() => {
                     const vis = e => e.offsetParent !== null;
                     const txt = e => ((e.innerText || e.value || '')
                       .replace(/\s+/g, ' ').trim());
                     const acts = [...document.querySelectorAll(
                       'button, a[ng-click], input[type=submit], [ng-click]')]
                       .filter(vis).map(txt)
                       .filter(t => t && t.length < 40);
                     const fields = {};
                     [...document.querySelectorAll('select, input')]
                       .filter(vis).forEach(e => {
                         const lab = ((e.getAttribute('name') || '') + ' ' +
                           (e.getAttribute('ng-model') || '')).toLowerCase();
                         if (/status|active|terminat|hire|rehire/.test(lab)) {
                           const v = e.tagName === 'SELECT'
                             ? (e.options[e.selectedIndex] || {}).text
                             : e.value;
                           fields[lab.trim()] = (v || '').trim();
                         }
                       });
                     return {actions: [...new Set(acts)].slice(0, 40),
                             fields: fields,
                             url: location.href}; }""")
            out[name] = {"read": "opened",
                         "roster_status": sorted(set(says)),
                         "actions": (seen or {}).get("actions") or [],
                         "fields": (seen or {}).get("fields") or {},
                         "url": (seen or {}).get("url") or ""}
            log("    %s: %s | actions: %s"
                % (name, ", ".join(sorted(set(says))) or "status unread",
                   "; ".join((seen or {}).get("actions") or [])[:160]))
        except Exception as e:          # noqa: BLE001
            out[name] = {"read": "raised %s" % type(e).__name__}
        # BACK TO THE ROSTER between people, or the next search runs on a
        # record page and finds no filter boxes at all.
        try:
            drive.to_roster(page, log=lambda *a: None)
        except Exception:               # noqa: BLE001
            pass
    return out


def _apex_state(ready, log=print) -> Dict:
    """{verdict: [name, ...]} for the people the data says are ready.

    READS ONLY. It opens Apex, triages, opens the records of the people it
    cannot place, and closes -- nothing is typed and no Save is pressed. The
    point is to answer "who is actually left" without somebody sitting
    through one supervised run per name.

    IT ALSO SAYS WHY. "in Apex but not on Pending" is where a dozen people a
    week stop, and on its own it tells nobody what would move them -- so the
    record itself is read for the ones triage puts aside; see
    _why_not_active.
    """
    names = [p.name for p in (ready or [])]
    if not names:
        return {}
    stuck: Dict = {}
    try:
        with apex.ApexSession(log=log, visible=False, auto_login=True) as s:
            s.require_login()
            from automations.apex_new_starts import drive
            if not drive.to_roster(s.page, log=log):
                return {"unknown": names}
            need = drive.triage(s.page, [{"name": n} for n in names], log=log)
            # EVERYONE WHO IS NOT ALREADY ACTIVE, not just the ones triage
            # could not place. "Added" has never meant active: the run fills
            # the three tabs and saves them, and there is no step anywhere in
            # this package that moves a record from Pending to Active -- so a
            # person can be saved twice over and still read "pending" on the
            # roster, which is exactly what one of this week's people did
            # (Megan, 2026-12-15: "still shows as pending").
            #
            # So the read covers a Pending record too, because the action
            # that moves one is the thing nobody here knows yet.
            aside = [n for n in names
                     if (need.get(n) or {}).get("need") != drive.ALREADY]
            if aside:
                log("  reading the %d record(s) that are not active yet"
                    % len(aside))
                stuck = _why_not_active(s.page, aside, log=log)
    except Exception as e:          # noqa: BLE001
        # NOT A FAILED DRY RUN. The data half is still worth having, and an
        # unreachable Apex is reported as unknown rather than as nobody
        # needing anything.
        log("  could not ask Apex who is left (%s: %s)"
            % (type(e).__name__, str(e)[:120]))
        return {"unknown": names}
    out: Dict[str, List[str]] = {}
    for name in names:
        what = (need.get(name) or {}).get("need") or "unknown"
        out.setdefault(what, []).append(name)
    for what, who in sorted(out.items()):
        log("  Apex says %d %s: %s"
            % (len(who), what,
               ", ".join(who[:6]) + (" ..." if len(who) > 6 else "")))
    if stuck:
        out["_records"] = stuck          # noqa: E501 -- read by the caller
    return out


def _genders_for(people, log=print) -> Dict:
    """{name: Gender}, guessed from each FIRST NAME.

    NOT OFF THE BOARD ANY MORE (Megan, 2026-11-24: "gender now is just assumed
    based on name and does not belong on the OBCL. It'll only come into play on
    the Apex fill"). It was a column somebody had to check on a board where
    nothing waited on it; the only reader was ever this record.

    HERE IS THE RIGHT PLACE FOR A GUESS, and that is the point. Apex is typed
    with a person sitting at it, so a wrong guess is in front of the one human
    who can fix it before the record saves. On the board it was a quiet
    pre-filled cell on a payroll answer that nobody was prompted to look at.

    A NAME IT CANNOT CALL IS LEFT OUT, exactly as a blank column was: the
    engine then leaves that box alone and SAYS it missed it, rather than
    picking one. `gender_suggest` is the same guesser that used to pre-fill the
    column, so the answers do not change -- only where they are produced.
    """
    try:
        from automations.icd_onboarding import gender_suggest as GS
    except Exception as e:      # noqa: BLE001
        # Not fatal: the engine fills everything else and names the box it
        # could not set, which is visible on the record.
        log("  (no genders guessed: %s)" % type(e).__name__)
        return {}
    out, unsure = {}, []
    for p in people or []:
        # A Starter CARRIES ONE `name`. It has no first_name/last_name, and
        # reading those through getattr defaults meant every person fell
        # through the `continue` below -- so the guesser answered "nobody",
        # in silence, for everybody. Found 2026-11-25 on the first real
        # preview of Raf's week: 12 names in, 0 guessed and 0 unsure, which
        # is the giveaway. An empty unsure list next to an empty answer
        # cannot both be true unless nothing was looked at. The test that
        # covered this built its own person with those two attributes, so it
        # passed on a shape production never had.
        whole = str(getattr(p, "name", "") or "").strip()
        first = str(getattr(p, "first_name", "") or "").strip()
        last = str(getattr(p, "last_name", "") or "").strip()
        if whole and not (first or last):
            bits = whole.split()
            first, last = bits[0], " ".join(bits[1:])
        name = ("%s %s" % (first, last)).strip() or whole
        if not name:
            continue
        # EVERY NAME GETS AN ANSWER. Megan, 2026-12-11: "lucy is supposed to
        # pick a gender based on name and then before sending the command to
        # run the admin can change any that need changed."
        #
        # `suggest` was the wrong half to call here. It refuses a name it is
        # not certain of, which on this path means a blank, and a blank HOLDS
        # that person's fill -- so the first real week came back with 17 of 36
        # held and nothing on screen to act on. `best_guess` always answers
        # and says how sure it is, which is what the review before Send is
        # for: the admin reads the list, changes what is wrong, and those
        # answers win over every guess made here.
        #
        # The confidence is the point, not a detail. 'clear' is the curated
        # list; 'leaning' is an ending that carries real signal in US names;
        # 'arbitrary' is no signal at all, and those are the ones a person
        # should look at first.
        value, how = GS.best_guess(first) if first else ("", GS.ARBITRARY)
        if not value:
            unsure.append(name)
            continue
        out[name] = value
        if how != GS.CLEAR:
            unsure.append("%s (%s, %s)" % (name, value, how))
    log("  %d gender(s) from the first name" % len(out))
    if unsure:
        # STILL THE LOAD-BEARING HALF, but it now means "look at this one"
        # rather than "nobody said". A guess lands on a payroll record, so a
        # weak answer has to look different from a confident one.
        log("  %d worth a second look: %s"
            % (len(unsure), ", ".join(sorted(unsure))))
    return out


def _board_rows(office_key: str, monday: dt.date, log=print) -> List[Dict]:
    """This office's OBCL rows for the week, through `rows_anywhere`: a gspread
    read on a Lucy, the relay on the office's own computer (which has no Google
    access at all).

    IT RAISES RATHER THAN ANSWERING "NOBODY" ([[feedback_empty_means_proven_zero]]):
    `rows_anywhere` raises when a board cannot be read, and NO OFFICE KEY IS NOT
    AN OFFICE WITH NOBODY ON IT -- the caller would be told the week is empty
    when nothing was read. An office with no board yet comes back empty, which
    is a real answer.
    """
    from automations.icd_onboarding import fillers as F
    if not office_key:
        raise RuntimeError("no office key, so no board to read")
    return F.rows_anywhere(office_key, monday, log=log)


def _ask_the_board(office_key: str, monday: dt.date, asks, log=print) -> None:
    """Put what a person has to decide into the board's own Apex column.

    Megan, 2026-11-15, on a name the packet and AppStream spell differently:
    "that 'alert' needs to go back to the admin to approve the correct name so
    that you can run it". A refusal that only reaches a log reaches nobody.

    NEVER fails the run, the same reason the tick does not: the people who
    went in are already in.
    """
    if not office_key or not asks:
        return
    try:
        from automations.icd_onboarding import fillers as F
        F.alert(office_key, monday, "apex", asks, dry_run=False, log=log)
    except Exception as e:  # noqa: BLE001
        log("  (the board was not asked: %s: %s)"
            % (type(e).__name__, str(e)[:120]))


def _tell_the_board(office_key: str, monday: dt.date, added, log=print) -> None:
    """Tick 'Added to APEX' for everyone this run actually saved.

    The run knows who it saved at the moment it saves them, so it says so
    rather than something else working it out afterwards — the same shape as
    the contact sync ticking 'Contact Added' (Megan, 2026-11-09).

    NEVER fails the run. The payroll records are already saved by this point;
    raising here would report a failure for work that succeeded, and send
    somebody looking for people who are in fact in Apex. A board that did not
    get ticked is a visible gap on the board, which is the right place for it.
    """
    if not office_key or not added:
        return
    try:
        from automations.icd_onboarding import fillers as F
        F.tick(office_key, monday, "apex", added, dry_run=False, log=log)
    except Exception as e:  # noqa: BLE001
        log("  (the board was not ticked: %s: %s — the records ARE saved)"
            % (type(e).__name__, str(e)[:120]))


# The create form, by ng-model rather than by label. Read off the live page
# 2026-11-08 -- see resources/apex-form-controls.md, which is the only reason
# any of this is not guesswork.
#
# A plain text box takes the value. A "dropdown" is TWO HALVES: a widget the
# person clicks and a separate input carrying the chosen id, which is what the
# form submits -- so its model name ends in ID and typing a LABEL into it puts
# a word where an id belongs. Those are driven through the widget.
BY_MODEL = {
    "first":         "$ctrl.user.FirstName",
    "middle":        "$ctrl.user.MiddleName",
    "last":          "$ctrl.user.LastName",
    "username":      "$ctrl.userName",
    "account_email": "$ctrl.user.EmailAddress",
}

# label -> the id-carrying input beside the widget. Set through the widget.
BY_WIDGET_ID = {
    "position":      "$ctrl.employmentRecord.JobTitleID",
    "pay_frequency": "$ctrl.employmentRecord.PayFrequencyID",
    "pay_basis":     "$ctrl.employmentRecord.BasisOfPayID",
    "pay_state":     "$ctrl.stateWorkingIn",
    "department":    "$ctrl.employmentRecord.CompensationProfileID",
}

# Kendo widgets, driven through their own API.
KENDO = {"hire_date": "k-datepicker", "rate": "k-numerictextbox"}

# Sales Rep is a radio on $ctrl.roleID, value 11 (read off the live form).
ROLE_MODEL, ROLE_VALUE = "$ctrl.roleID", "11"

# NOTHING may write these. The first emails a real person; the second sits
# directly under Rate of Pay and is the wrong box for $10/hr.
NEVER = ("$ctrl.sendUserPassword", "$ctrl.employmentRecord.Salary")


FILL_JS = r"""(spec) => {
  /* THE CREATE FORM, AS IT IS NOW. Apex was rewritten: /employees/new has no
     jQuery, no Kendo and no Angular -- window.jQuery, window.$, window.kendo
     and window.angular are all undefined on it (probe_create, 2026-11-24).
     The `ng-model` attributes are STILL IN THE MARKUP as dead text, which is
     what made the old version look like it worked: every lookup found its
     element, nothing reported a miss, and Apex then refused to save because
     no binding had heard a thing.

     So nothing here goes through a framework. Each control is set on the DOM
     and told about it with the events a plain page listens for.

     THE PAIRED BOXES ARE THE WHOLE BUG. User Name, Account Email, Rate of
     Pay, Salary and Commission Threshold are each TWO inputs in one group: a
     visible one with no id, over the real one that carries the id and the
     value the form posts. Setting one and not the other is what produced a
     form that looked filled and still said "User Name is required"
     (Luis Frias, 2026-11-24). Everything here sets BOTH.

     THE DROPDOWNS ARE A <select> OVER A HIDDEN INPUT. The <select> has no
     name, so it does not post; the hidden input beside it does. Picking an
     option without mirroring its value into that hidden input leaves the
     page showing "Sales Rep" and posting nothing. */
  const norm = s => (s || '').replace(/\s+/g, ' ').trim();
  const done = [], missed = [];

  const group = el => el && el.closest('.form-group, .mb-3, .col, td, .row');

  /* The visible box sitting over a real one, if there is one. Same group, a
     typable input, not hidden, not the element itself, and with no id of its
     own -- the id is what marks the real one. */
  const twin = el => {
    const g = group(el);
    if (!g) return null;
    return [...g.querySelectorAll('input')].find(
      o => o !== el && !o.id && o.type !== 'hidden' && o.type !== 'checkbox'
           && o.type !== 'radio' && o.offsetParent) || null;
  };

  const tell = el => {
    el.dispatchEvent(new Event('input', {bubbles: true}));
    el.dispatchEvent(new Event('change', {bubbles: true}));
    el.dispatchEvent(new Event('blur', {bubbles: true}));
  };

  const put = (el, val) => { el.value = val; tell(el); };

  /* Find a control by the ng-model attribute the spec names. The attribute is
     inert now, but it is still the most stable handle on the page: the ids
     carry a record-number suffix (PayRate_368) that changes per form. */
  const byModel = model =>
    document.querySelector('[ng-model="' + model + '"]');

  const setText = (model, val) => {
    const el = byModel(model);
    if (!el) { missed.push(model + ' (no control)'); return; }
    put(el, val);
    const t = twin(el);
    if (t) put(t, val);
    done.push(model.split('.').pop());
  };

  const setDrop = (idSuffix, wantText) => {
    /* The hidden input the spec names, then the <select> in its group. */
    const idEl = [...document.querySelectorAll('input[ng-model]')]
        .find(e => (e.getAttribute('ng-model') || '').endsWith(idSuffix));
    if (!idEl) { missed.push(idSuffix + ' (no control)'); return; }
    const g = group(idEl);
    const sel = g && g.querySelector('select');
    if (!sel) { missed.push(idSuffix + ' (no select)'); return; }
    const opts = [...sel.options];
    const want = norm(wantText).toLowerCase();
    let o = opts.find(x => norm(x.text).toLowerCase() === want);
    if (!o) o = opts.find(x => norm(x.text).toLowerCase().indexOf(want) === 0);
    if (!o) {
      /* Name every option. A dropdown handed something it does not have stays
         on 'Select' with no error anywhere -- the silent failure this whole
         report keeps meeting. */
      missed.push(idSuffix + ' has no "' + wantText + '" -- it offers: ' +
                  opts.map(x => norm(x.text)).filter(Boolean).join(' | '));
      return;
    }
    sel.value = o.value;
    tell(sel);
    /* THE HIDDEN ONE IS WHAT POSTS. */
    put(idEl, o.value);
    done.push(idSuffix + '=' + norm(o.text));
  };

  for (const [m, v] of Object.entries(spec.text || {})) setText(m, v);
  for (const [k, v] of Object.entries(spec.drops || {})) setDrop(k, v);

  if (spec.hire_date) {
    /* Two boxes again: a type=date that holds yyyy-mm-dd and a visible text
       picker that shows MM/dd/yyyy. */
    const real = byModel('$ctrl.employmentRecord.HireDate');
    if (!real) missed.push('Hire Date (no control)');
    else {
      const [y, m, d] = spec.hire_date.split('-');
      put(real, spec.hire_date);
      const t = twin(real);
      if (t) put(t, m + '/' + d + '/' + y);
      done.push('Hire Date');
    }
  }
  if (spec.rate) {
    const real = byModel('$ctrl.employmentRecord.PayRate');
    if (!real) missed.push('Rate of Pay (no control)');
    else {
      put(real, spec.rate);
      const t = twin(real);
      if (t) put(t, spec.rate);
      done.push('Rate of Pay');
    }
  }
  if (spec.role_value) {
    const r = [...document.querySelectorAll('input[type=radio][ng-model="$ctrl.roleID"]')]
        .find(x => x.value === String(spec.role_value));
    if (r) { r.click(); done.push('Role'); }
    else missed.push('Role (no radio with value ' + spec.role_value + ')');
  }

  /* The password-reset box DEFAULTS TO TICKED on a fresh form: saving would
     email the person. Always set deliberately, never left as found. */
  const pw = document.querySelector('[ng-model="$ctrl.sendUserPassword"]');
  if (pw && pw.checked !== !!spec.email_password_reset) {
    pw.click();
    done.push('password reset ' + (spec.email_password_reset ? 'ON' : 'OFF'));
  }

  /* What the page itself still objects to, read AFTER everything is set.
     These messages are the only honest check: the hidden inputs read back ''
     in some states even when they carry a value. */
  const errors = [...new Set([...document.querySelectorAll('.text-danger, ng-message')]
      .filter(e => e.offsetParent).map(e => norm(e.innerText)).filter(Boolean))];
  const salary = byModel('$ctrl.employmentRecord.Salary');
  /* WHAT IS ACTUALLY IN THE BOXES NOW. The error messages on this page are
     not a reliable verdict -- nothing re-renders them without a framework --
     so the fill reports what it can read back, and the caller can tell a
     value that did not stick from a message that did not clear
     (Luis Frias, 2026-11-24). */
  const readback = {};
  for (const el of document.querySelectorAll('[ng-model]')) {
    const m = el.getAttribute('ng-model');
    if (!m) continue;
    readback[m] = (el.type === 'checkbox' || el.type === 'radio')
      ? (el.checked ? 'checked' : '') : (el.value || '');
  }
  for (const sel of document.querySelectorAll('select')) {
    const g = group(sel);
    const h = g && g.querySelector('input[type=hidden][id]');
    if (h) readback['select:' + h.id] =
      (sel.selectedOptions[0] ? norm(sel.selectedOptions[0].text) : '');
  }
  return {done, missed, errors, readback,
          salaryTouched: !!(salary && salary.value),
          passwordResetTicked: pw ? pw.checked : null};
}"""


def fill_spec(person: Starter, values: Dict) -> Dict:
    """What FILL_JS should put where, for one person. Pure -- no browser."""
    text = {model: values[key] for key, model in BY_MODEL.items() if values.get(key)}
    drops = {BY_WIDGET_ID[k].split(".")[-1]: values[k]
             for k in BY_WIDGET_ID if values.get(k)}
    return {
        "text": text,
        "drops": drops,
        "hire_date": person.hire_date.isoformat() if person.hire_date else "",
        "rate": values.get("rate", ""),
        "role_value": ROLE_VALUE,
        # Deliberate, because the box defaults to ticked. These people are
        # created FOR payroll, not to be invited to sign in, and an unexpected
        # "reset your password" email to a brand new rep is a support call.
        "email_password_reset": False,
    }


def payload_for(ready, hires, week_start: dt.date) -> List[Dict]:
    """The week, in the shape the engine's own `D` array expects.

    Built with filler.rows_for -- the SAME function the bookmarklet uses to
    turn a values dict into per-page labels. Writing a second one here is how
    the two copies of this would start disagreeing about which Apex box a
    value belongs in.
    """
    from automations.apex_new_starts import filler as FL
    out = []
    for person, values in ready:
        hire = hires.get(person.name)
        out.append({
            "name": person.name,
            "pages": FL.rows_for(values),
            "hire": (person.hire_date or week_start).strftime("%m/%d/%Y"),
            # The surname is what the Blue Ink dashboard is searched by, and
            # the only thing about a person that ends up in a URL.
            "find": (person.name.split()[-1] if person.name else ""),
            "doc": (BID.signed_pdf_url(hire.bundle_id, prefer="w4")
                    if hire is not None and getattr(hire, "bundle_id", "") else ""),
        })
    return out


def fill_week(page, ready, hires, week_start: dt.date, *, genders=None,
              log=print, create_new=()) -> Dict:
    """Drive the ENGINE over a whole week, the way the panel's own run does.

    Megan, 2026-11-10: "look at pending and complete if existing or create if
    not on there yet." That is `addMissing` then `runPerson`, which is exactly
    the order the panel's Run button uses -- so this starts them rather than
    re-implementing the loop around them.

    SAVING IS WHAT THIS DOES. `runPerson` saves each of the three tabs and
    `addMissing` saves a new record, which is why the caller holds the gate.

    Returns {"added": [names], "blocked": [{name, why}]} from the engine's own
    REPORT, never from a guess about what happened.
    """
    from automations.apex_new_starts import drive

    people = payload_for(ready, hires, week_start)
    # NOBODY TO FILL IS NOT AN ENGINE FAULT. The engine's `D` array is the
    # week's people; handed an empty one it draws its "No list loaded" panel
    # and defines none of its entry points, so an empty payload came back as
    # "the Apex engine did not load" -- a browser fault, on a run whose real
    # answer was that `plan` held everybody back. That is how the second real
    # send from an office machine read (2026-12-12), and it sent the fix
    # looking at Apex instead of at the gaps.
    #
    # Nothing is opened: the caller already has every reason in `blocked`.
    if not people:
        log("  nobody is ready to go into Apex this week — nothing opened")
        return {"added": [], "blocked": []}
    # GET TO THE ROSTER FIRST. A signed-in Apex session lands on an ASP.NET
    # Identity page that is not the Angular app at all, and the engine cannot
    # install itself there -- `drive.load` evaluates fine and defines nothing,
    # so the run stops with "the engine did not load" on a session that signed
    # in perfectly. That is how the first real send from an office machine
    # ended (2026-12-11): "signed in by Lucy", then nothing.
    #
    # The read path has always done this (`_apex_state` -> `to_roster`); this
    # path never did, because the Hub's own run starts from a person already
    # standing on the right page with the bookmarklet in hand.
    # A TAB THE RUN CANNOT GET OFF IS SWAPPED, NOT ARGUED WITH. Every
    # mechanism works on a fresh page and none works on this one after the
    # engine has driven it for twenty minutes, so the tab is what is wrong.
    if not drive.to_roster(page, log=log):
        nt = drive.fresh_tab(page, log=log)
        if nt is not None:
            page = nt
    if "/roster" not in (page.url or "").lower():
        raise RuntimeError("could not reach Apex's roster — nothing was touched")
    # WHICH ENGINE SOURCE IS THIS, REALLY. The applied-release stamp cannot
    # answer that: selfupdate writes it on its failure paths too, so a box
    # reports a release it may not be running. Two whole afternoons went on
    # inferring the answer from the SHAPE of a message (2026-12-14) -- is
    # that the comma-joined refusal or the piped one, so is this .14.1 or
    # .14.3. A fingerprint of the engine source settles it in one line, and
    # it is the source actually about to be evaluated, not a file read
    # separately and hoped to be the same.
    import hashlib as _hl
    log("  engine source %s (filler.py)"
        % _hl.sha256(drive.F._JS.encode("utf-8")).hexdigest()[:12])
    if not drive.load(page, people, week_start.strftime("%m/%d/%Y"), log=log):
        raise RuntimeError("the Apex engine did not load — nothing was touched")
    if not drive.ready(page):
        raise RuntimeError("the Apex engine loaded only partly — nothing was "
                           "touched")

    # The two things a person used to type into the panel.
    socials = {}
    for person, _values in ready:
        hire = hires.get(person.name)
        sec = getattr(hire, "ssn", None) if hire is not None else None
        if sec is not None:
            socials[person.name] = sec
    # THE GUESS HAS TO TRAVEL TOO. `genders` is only what a PERSON confirmed,
    # and on an ordinary send that is empty -- the guesser's answer was written
    # onto each person back in `run_week` and went no further, so the page was
    # handed 0 gender(s) for a week whose 31 names had all been guessed
    # (2026-12-15). Apex will not complete a profile tab without one, which is
    # how a record that filled fine still sat on Pending.
    #
    # A person's answer still wins: it is applied last.
    say = {p.name: p.gender for p, _v in ready if getattr(p, "gender", "")}
    say.update({str(k): str(v) for k, v in (genders or {}).items()
                if str(v or "").strip()})
    drive.hand_over(page, genders=say, socials=socials, log=log)

    # WHICH OF THE TWO EACH PERSON NEEDS, decided before anything is typed
    # (Megan, 2026-11-11). Completing is the common case: an ICD's people
    # arrive on Pending by themselves once they are in OwnerVille.
    if not drive.to_roster(page, log=log):
        # SAME ESCAPE HERE. This is the call that failed for every person
        # after the first create -- the hand-over leaves the run on a tab
        # the engine has been driving, and that tab is what cannot move.
        nt = drive.fresh_tab(page, log=log)
        if nt is not None:
            page = nt
    if "/roster" not in (page.url or "").lower():
        raise RuntimeError("could not reach Roster -> Employees — nothing was "
                           "touched")
    # The nav link is a full page load; the engine does not survive it.
    if not drive.keep_loaded(page, people, week_start.strftime("%m/%d/%Y"),
                             log=log):
        raise RuntimeError("the Apex engine did not survive the move to the "
                           "roster — nothing was touched")
    need = drive.triage(page, people, log=log, create_new=create_new)

    by_name = {pp.name: vv for pp, vv in ready}
    by_hand = [{"name": n, "why": v["why"]}
               for n, v in need.items() if v["need"] == drive.BY_HAND]
    for b in by_hand:
        log("  %s: %s" % (b["name"], b["why"]))

    # Create only the ones Apex has never heard of. The engine checks All
    # Employees for each one again on its way past, so this cannot make a
    # second payroll record even if the triage were wrong.
    #
    # A NAME THE TWO SOURCES SPELL DIFFERENTLY IS NOT A HOLD ANY MORE
    # (Megan, 2026-12-12: "the packet will be truth since that's what the
    # applicant actully fills out"). The packet's spelling is already what
    # `values` carries -- it is built from `hire.fillable()` -- so there is
    # nothing to choose: it gets typed, and AppStream's copy no longer
    # overwrites it on the way past.
    #
    # Said on every run, for both kinds. Worth seeing: a typo an applicant
    # made on their own packet now reaches a payroll record, and nothing
    # else downstream will say so.
    #
    # The one real cost, so it is written down: next week's triage searches
    # Apex by APPSTREAM's spelling, so a record created under the packet's
    # may not be found by name again. The first-name fallback catches some
    # of those; a name nobody can match comes back as UNKNOWN and is held,
    # never created twice.
    name_alerts = []
    for pp, vv in ready:
        said = (vv or {}).get("_name_note")
        if said:
            log("  %s: %s" % (pp.name, said))

    to_add = [p for p in people
              if need.get(p["name"], {}).get("need") == drive.ADD]
    if to_add:
        # NOT `__ansAddMissing`. Apex's own engine cannot fill Apex's own
        # create form: every run this week ended `created 0 of N`, refused
        # on user name, hire date and rate of pay -- all Kendo pairs, all
        # set with events JavaScript makes, which the Beta rewrite ignores.
        # `drive.create_person` types them the way a person does, which was
        # watched working on the real form (2026-12-16).
        #
        # ONE PERSON AT A TIME, and a refusal does not stop the rest: the
        # engine abandoned the whole batch on the first one it could not
        # save, so six people waited on one duplicate user name.
        n = 0
        for one in to_add:
            nm = one.get("name") or ""
            vals = dict(by_name.get(nm) or {})
            if not vals:
                log("    create: %s: nothing to type -- no packet" % nm)
                continue
            log("    create: %s" % nm)
            try:
                if not drive.open_create_form(page, log=log):
                    log("      could not open the create form")
                    continue
                res = drive.create_person(page, vals, log=log)
            except Exception as e:      # noqa: BLE001 -- one must not stop six
                log("      %s: %s" % (type(e).__name__, str(e)[:120]))
                res = {"saved": False, "id": "", "why": type(e).__name__}
            if res.get("saved"):
                n += 1
                # THE ID APEX JUST GAVE, so they can be completed in this
                # same run instead of waiting for the next one to find them.
                need[nm] = {"need": drive.COMPLETE, "why": "created this run",
                            "id": res.get("id") or ""}
            else:
                log("      not created: %s" % res.get("why", "?"))
        log("  created %s of %d in Apex" % (n, len(to_add)))
        # NO ENGINE DUMP HERE ANY MORE. This used to read the result of
        # `__ansAddMissing`, which filled everybody in one call; the loop
        # above replaced it and reports each refusal in its own words as it
        # happens, so there is nothing left to drain afterwards. The read
        # outlived the thing it read and raised NameError on the first run
        # that did not create everybody -- which is to say, on the first
        # run that needed to say why (2026-12-17).

    # Then complete everybody on Pending -- the ones who were already there,
    # plus the ones just created, which is where a create leaves them. One at
    # a time, carrying on past anybody that could not be finished.
    #
    # NOT `__ansRunPerson`. It walks the three tabs and saves each -- the
    # right shape -- but it fills every dropdown with an in-page click, and
    # the Beta rewrite ignores those, so every starred dropdown would stay
    # empty and Apex would refuse each save (2026-11-12).
    #
    # `drive.complete_person` is the walk that was watched working, and it is
    # the SAME walk the supervised rehearsal runs. The only difference is who
    # presses Save: there a person does, here `drive.save_tab` does -- which
    # is required, not a convenience, because Apex will not let a filled tab
    # be left unsaved and the way past that prompt discards the fill.
    working = [p for p in people
               if need.get(p["name"], {}).get("need") in (drive.COMPLETE, drive.ADD)]
    added, stuck = [], []
    for person in working:
        name = person["name"]
        apex_id = (need.get(name) or {}).get("id") or ""
        if not apex_id:
            # A create leaves them on Pending but the triage ran BEFORE it,
            # so it has no id for them. Re-reading the roster per person is
            # the next piece; until then they are reported, never guessed at.
            stuck.append({"name": name,
                          "why": "no Apex id yet — created this run, so it "
                                 "needs a fresh look at the roster"})
            continue
        hire = hires.get(name)
        try:
            walked = drive.complete_person(
                page, person, apex_id, values=by_name.get(name, {}),
                social=(getattr(hire, "ssn", None) if hire is not None else None),
                save=(lambda _tab, got, _id=apex_id: drive.save_tab(page, _id, got, log=log)),
                log=log)
        except Exception as e:      # noqa: BLE001 -- carry on past one person
            log("  %s: %s" % (name, type(e).__name__))
            stuck.append({"name": name, "why": "%s while filling" % type(e).__name__})
            continue
        # A TAB THAT WAS WALKED IS NOT A TAB THAT SAVED. This read only
        # membership, so a tab whose save came back NOT SAVED still counted
        # and the person landed in `added`. That is how six people were
        # reported added, twice, while their tax tab held nothing -- and why
        # "did it work?" could not be answered from the answer (2026-12-22).
        # supervised.py has always checked `saved`; this now matches it.
        # ACTIVE IS THE POINT OF THE RUN. A record can save every tab and
        # still read Terminated, which is not payable -- so a person whose
        # status did not end Active is held back and named, never counted.
        emp = walked.get("employment record") or {}
        status_now = str(emp.get("status") or "").lower() if emp else ""
        # TERMINATED IS NOT A FAILED SAVE. Apex refuses to save a terminated
        # record at all: on 1/1 a person filled correctly, the form read
        # ng-valid, the right Save was pressed, all three real input routes
        # sent nothing, and she was Terminated in Apex -- visible only under
        # All Employees, on neither Pending nor Active. "saved, but the
        # status is ... not Active" read as our bug and cost live runs. Say
        # what it is, so nobody goes looking for a fault in the filling.
        # AND THAT READING OF IT WAS BACKWARDS. Apex says so on the record
        # itself: "Status is locked as Terminated until you have completed
        # this employee's registration. Please enter all remaining required
        # fields on the next pages." Terminated is this form's placeholder
        # for an UNFINISHED registration, with a termination date stamped
        # two days after the hire date and no reason -- not a firing, and
        # not a refusal to save. Finishing the pages is what clears it, so
        # skipping here guaranteed it never cleared: two people who turned
        # up on 12/28 sat held all day behind a termination nobody made
        # (Megan, 1/1: "if they were marked as showed- we add them").
        if "terminated" in status_now:
            log("  %s: Apex still reads Terminated -- that is its lock on an "
                "unfinished registration, so carrying on with the tabs, "
                "which is what lifts it" % name)
        # THE TABS FIRST, THEN THE STATUS. This status was read while the
        # employment record was being walked -- BEFORE the profile and the
        # tax tab saved. Apex flips a record to Active once all three pages
        # are complete (Megan, 2026-12-31: "once all 3 pages are fullly
        # complete they will go active"), so a status read at the first tab
        # is stale by construction and a person whose three pages all saved
        # was reported "saved, but the status is ..., not Active" and never
        # counted. One person was held that way on 1/1 and was Active
        # in Apex when her record was looked at directly. A week of "did it
        # work?" could not be answered because of this one line.
        short = [t for t, _p, _v in drive.TABS
                 if not (walked.get(t) or {}).get("saved")]
        if short:
            # SILENCE IS NOT A SAVE, and neither is a partial walk.
            stuck.append({"name": name,
                          "why": "did not save " + ", ".join(short)})
            continue
        if status_now and "active" not in status_now:
            # SAY IT WITHOUT CALLING IT A FAILURE. All three pages saved and
            # the read-backs agreed; the status was simply read earlier in
            # the run. Counted, and what was seen is named so nobody reads
            # this as Active-confirmed.
            log("  %s: all three pages saved; status read %s at the first "
                "tab, which Apex flips once the record is complete"
                % (name, emp.get("status") or "unchanged"))
        added.append(name)
    out = {"added": added, "blocked": stuck}
    out["blocked"] = list(out["blocked"]) + by_hand + name_alerts
    return out


def _from_report(report, names: Sequence[str], log=print) -> Dict:
    """The engine's REPORT -> {added, blocked}. A person the report says
    nothing about is BLOCKED, never added: silence is not a save."""
    rows = []
    if isinstance(report, dict):
        rows = report.get("rows") or report.get("report") or []
    elif isinstance(report, list):
        rows = report
    said = {}
    for r in rows or []:
        if isinstance(r, dict) and r.get("name"):
            said[str(r["name"])] = r
    added, blocked = [], []
    for n in names:
        r = said.get(n)
        if r and r.get("ok"):
            added.append(n)
        else:
            why = (r or {}).get("why") or "the run said nothing about them"
            blocked.append({"name": n, "why": str(why)[:160]})
    if blocked:
        log("  %d not finished: %s"
            % (len(blocked), ", ".join(b["name"] for b in blocked)))
    return {"added": added, "blocked": blocked}


READBACK_JS = r"""() => {
  /* What is in the boxes NOW. Separate from FILL_JS so it can be run again
     after the dropdowns are clicked from Python. */
  const norm = s => (s || '').replace(/\s+/g, ' ').trim();
  const out = {};
  for (const el of document.querySelectorAll('[ng-model]')) {
    const m = el.getAttribute('ng-model');
    if (!m) continue;
    out[m] = (el.type === 'checkbox' || el.type === 'radio')
      ? (el.checked ? 'checked' : '') : (el.value || '');
  }
  /* The Kendo boxes show their choice in a span, not a value. */
  for (const w of document.querySelectorAll('.k-dropdown, .k-widget')) {
    const g = w.closest('.form-group, .mb-3, .col, td, .row');
    const h = g && g.querySelector('input[type=hidden][id]');
    const inp = w.querySelector('.k-input');
    if (h && inp) out['shows:' + h.id] = norm(inp.innerText);
  }
  return out;
}"""


def unfilled(spec: Dict, readback: Dict) -> List[str]:
    """What the spec asked for that is NOT in the box afterwards.

    THIS IS THE VERDICT NOW, not the page's red messages. On the rewritten
    create form nothing re-renders validation, so "User Name is required" sat
    over a User Name box holding the right address, and four correct fills in
    a row were refused for it (Luis Frias, 2026-11-24). A message that did not
    clear and a value that did not stick are different problems, and only one
    of them is ours.

    Pure: it compares two dicts and opens nothing.
    """
    out = []
    for model, want in (spec.get("text") or {}).items():
        if want and not str(readback.get(model) or "").strip():
            out.append(model.split(".")[-1])
    for suffix in (spec.get("drops") or {}):
        key = next((k for k in readback if k.endswith(suffix)), "")
        if not key or not str(readback.get(key) or "").strip():
            out.append(suffix)
    if spec.get("hire_date") and not str(
            readback.get("$ctrl.employmentRecord.HireDate") or "").strip():
        out.append("HireDate")
    if spec.get("rate") and not str(
            readback.get("$ctrl.employmentRecord.PayRate") or "").strip():
        out.append("PayRate")
    return out


def fill_one(person: Starter, values: Dict, hire, log=print, *, page=None,
             save: bool = False) -> Dict:
    """Fill one person into the Apex form that is already on screen.

    The only function here that touches Apex, so there is one place to read
    when asking what this machine does to a payroll record.

    FILLING is proven (2026-11-08, filled live; re-proved 2026-11-24 against
    the rewritten create form, which needed driving a different way
    entirely). SAVING was proved on 2026-11-24 -- Luis Frias went in with
    Megan watching -- so `save=True` now presses it, through `save_tab`,
    which refuses a tab that is incomplete, wrong, or still invalid.

    `save` is False by default and the supervised run never passes it.
    """
    import os
    if page is None:
        raise RuntimeError("fill_one needs the Apex page to fill.")
    spec = fill_spec(person, values)
    # THE DROPDOWNS ARE CLICKED, NOT SET. Kendo paints a span over a hidden
    # <select> and Angular holds the model; neither is addressable from a
    # page with no globals, so writing the value left the box reading
    # "Select" (Megan, 2026-11-24: "this isn't filled"). A real click runs
    # Kendo's own handler, which is the only thing that tells Angular.
    drops = dict(spec.get("drops") or {})
    got = page.evaluate(FILL_JS, dict(spec, drops={}))
    for m in got.get("missed") or []:
        log("    missed: %s" % m)
    from automations.apex_new_starts import drive as DR
    stuck = []
    for suffix, want in drops.items():
        if DR.pick_dropdown(page, suffix, want, log=log):
            (got.setdefault("done", [])).append("%s=%s" % (suffix, want))
        else:
            stuck.append("%s (%s)" % (suffix, want))
    if got.get("salaryTouched"):
        raise RuntimeError("Salary was written -- that is the wrong box for an "
                           "hourly rate. Nothing saved.")
    # READ THE PAGE AGAIN. The first readback was taken before the dropdowns
    # were clicked, so it showed every one of them empty in the log even
    # after all five had been chosen -- a report that contradicts itself is
    # worse than none (2026-11-24).
    if drops:
        try:
            got["readback"] = page.evaluate(READBACK_JS)
        except Exception:      # noqa: BLE001
            pass
    short = unfilled(dict(spec, drops={}),
                     got.get("readback") or {}) + stuck
    if short:
        for k in sorted(got.get("readback") or {}):
            log("      %-46s %r" % (k, got["readback"][k]))
        raise RuntimeError("these boxes did not take their value: %s"
                           % ", ".join(short))
    if got.get("errors"):
        # NOT A REFUSAL ANY MORE, because every box the spec asked for has
        # its value -- checked just above. The rewritten form leaves its red
        # messages on screen whatever you type into it.
        log("    the page still shows (every value IS in — these do not "
            "clear on this form): %s" % "; ".join(got["errors"][:6]))
    if not save:
        log("    filled, NOT saved (%d fields)" % len(got.get("done") or []))
        return got
    # THE GATE IS CLEARED (Megan, 2026-11-24: "clear the gate"). What it
    # asked for happened: Luis Frias's create form was filled by this code,
    # read on screen, and saved by a person watching -- the record went in
    # clean. So the Save step is no longer the one thing nobody has seen.
    #
    # WHAT STILL GUARDS IT. Clearing the gate did not make this press Save
    # on anything it is unsure of. `save_tab` refuses outright on a required
    # box with no value, on a box holding something other than what was
    # asked for, and on a form Angular still calls invalid -- and it proves
    # the save by watching for the POST rather than trusting the click. The
    # readback above has already shown every value is in by the time this
    # line runs. And `save` is still False everywhere by default: the
    # supervised run passes nothing and cannot be made to.
    from automations.apex_new_starts import drive as DR
    if not DR.save_tab(page, "", {"missed": [], "absent": []}, log=log):
        raise RuntimeError(
            "the create form was filled correctly but would not save. "
            "Nothing was created.")
    got["saved"] = True
    log("    SAVED.")
    return got


def main(argv=None) -> int:
    """Read-only by default.

        python -m automations.apex_new_starts.eco_run --office 11280
        python -m automations.apex_new_starts.eco_run --office 11280 --week 2026-11-02

    THIS IS ALSO HOW THE OFFICE'S AGENT RUNS THE JOB (office_jobs, apex_week),
    in a process of its own. Run inside the agent, the calendar read died
    every time on Raf's box with "TargetClosedError ... has been closed"
    (2026-12-10: 12:22, 12:52, 13:22, 13:35 -- nobody added): the agent
    already drives Playwright, and a second sync_playwright in one process
    tears the first down. The onboarding pass hit the same wall on 12/01 and
    left the same way (`eco_steps --report`). The agent passes:

        --live      fill AND save. Refused unless office_admin.config says
                    this office's apex_mode is "live" -- the same switch the
                    agent already checked, asked again here so the command
                    line can never be the thing that arms an office.
        --preview   names + the gender that would be used; opens nothing.
        --genders   the admin's confirmed genders, as JSON.
        --answer-job  the relay job to answer when done (`_answer_job`). The
                    agent starts this run DETACHED and does not wait for it.
        --report    where to write the result, as JSON, for a person running
                    it by hand. Never a Social: json.dumps refuses a Secret.
    """
    import argparse
    import json
    ap = argparse.ArgumentParser(description="New starts -> Apex, on this office's computer.")
    ap.add_argument("--office", required=True, help="ApplicantStream office id")
    ap.add_argument("--week", default=None, help="YYYY-MM-DD in the week to run")
    ap.add_argument("--office-key", default="raf",
                    help="whose onboarding board to read and tick (default raf)")
    ap.add_argument("--live", action="store_true",
                    help="fill AND save in Apex -- only for an office switched "
                         "to live in office_admin.config")
    ap.add_argument("--preview", action="store_true",
                    help="just the week's names and genders; opens nothing")
    ap.add_argument("--genders", default="",
                    help='confirmed genders as JSON, e.g. {"Ada Fournier": "Female"}')
    ap.add_argument("--only", default="", dest="only",
                    help='run ONLY these people from the week, as a JSON '
                         'list, e.g. ["Ada Fournier"]. Filters the board; '
                         'never adds anybody to it.')
    ap.add_argument("--create-new", default="", dest="create_new",
                    help='names a person has said are NEW, as a JSON list, '
                         'e.g. ["Ada Fournier"]. Each is created rather than '
                         'matched to whatever record a name search finds. '
                         'Per-name on purpose: this skips the search that '
                         'stops a second payroll record.')
    ap.add_argument("--ssn-i9-ok", default="", dest="ssn_i9_ok",
                    help='names whose packet gives two DIFFERENT socials and '
                         'whom an admin has checked, as a JSON list. Each is '
                         'let through on the I-9\'s number. Per-name on '
                         'purpose: there is no blanket "the I-9 always wins", '
                         'because an I-9 can be the wrong page.')
    ap.add_argument("--showed-up-on", default="", dest="showed_up_on",
                    help="only the people who SHOWED UP on this day "
                         '(YYYY-MM-DD), or "today". This is how the same-day '
                         "add runs: the week is still read off the board, "
                         "then narrowed to that day's arrivals. Left out, the "
                         "whole week goes as before. Not the hire date -- "
                         "that still comes from each person's Start cell.")
    ap.add_argument("--office-settings", default="", dest="office_settings",
                    help="this office's enrolment answers as JSON, for a "
                         "machine with no Google access (see apex_values)")
    ap.add_argument("--probe-roster-row", default="", dest="probe_roster_row",
                    metavar="SURNAME",
                    help="dump the roster rows matching this surname, cell "
                         "by cell, and say which cell the status test sees")
    ap.add_argument("--probe-taxsave", default="", dest="probe_taxsave",
                    metavar="NAME",
                    help="one person: press the tax tab's Save once and "
                         "report every request that leaves the page")
    ap.add_argument("--probe-create", action="store_true", dest="probe_create",
                    help="open the create form, describe every field, and "
                         "report what blocks leaving a half-filled one. "
                         "Saves nothing.")
    ap.add_argument("--roster-status", default="", dest="roster_status",
                    help="JSON list of names: report each one's Apex Status "
                         "cell and nothing else. Saves nothing.")
    ap.add_argument("--report", default="",
                    help="write the result here as JSON")
    ap.add_argument("--answer-job", default="", dest="answer_job",
                    help="the relay job this run answers when it is done "
                         "(how the office's agent starts it)")
    args = ap.parse_args(argv)
    if args.answer_job:
        return _answer_job(args)
    res = _from_args(args)
    if res.get("refused"):
        print(res["error"])
        return 2
    text = json.dumps(res, indent=2)
    if args.report:
        from pathlib import Path
        Path(args.report).write_text(text, encoding="utf-8")
    print(text)
    return 0 if res.get("status") in ("dry_run", "none", "preview",
                                      "filled") else 1


def _from_args(args, log=print) -> Dict:
    """run_week for these command-line arguments, or the refusal, as a result.

    The two refusals open nothing: --live for an office that is not switched
    to live, and genders that are not a JSON object."""
    import json
    if args.live:
        from automations.office_admin import config as OC
        o = OC.office(args.office_key)
        mode = ((o.apex_mode if o else "off") or "off").lower()
        if mode != "live":
            return {"status": "error", "refused": True, "mode": mode,
                    "error": "refused: new starts -> Apex is %r for %s, not "
                             "live. Nothing was opened."
                             % (mode, args.office_key)}
    genders = {}
    if args.genders:
        try:
            genders = {str(k): str(v) for k, v in
                       (json.loads(args.genders) or {}).items()}
        except (ValueError, AttributeError):
            return {"status": "error", "refused": True,
                    "error": "refused: --genders is not a JSON object. "
                             "Nothing was opened."}
    # THE OFFICE'S OWN ANSWERS, handed in because this machine cannot read
    # them. Refused rather than ignored when it is not a JSON object: running
    # on without them holds every person back for a gap the office HAS filled
    # in, which is the fault this argument exists to end.
    settings = {}
    if args.office_settings:
        try:
            settings = {str(k): str(v) for k, v in
                        (json.loads(args.office_settings) or {}).items()}
        except (ValueError, AttributeError):
            return {"status": "error", "refused": True,
                    "error": "refused: --office-settings is not a JSON "
                             "object. Nothing was opened."}
    if args.roster_status:
        import json as _j
        try:
            want = [str(n) for n in (_j.loads(args.roster_status) or [])]
        except ValueError:
            want = [n.strip() for n in args.roster_status.split(",") if n.strip()]
        return roster_status(want, args.office_key or "raf", log=log)
    rrow = str(getattr(args, "probe_roster_row", "") or "").strip()
    if rrow:
        return probe_roster_row(args.office_key or "raf", rrow, log=log)
    taxsave = str(getattr(args, "probe_taxsave", "") or "").strip()
    if taxsave:
        return probe_taxsave(args.office_key or "raf", taxsave, log=log)
    if args.probe_create:
        return probe_create(args.office_key or "raf", log=log)
    start = dt.date.fromisoformat(args.week) if args.week else dt.date.today()
    picked = []
    if args.only:
        try:
            picked = [str(n) for n in (json.loads(args.only) or [])]
        except (ValueError, AttributeError):
            return {"status": "error", "refused": True,
                    "error": "refused: --only is not a JSON list. "
                             "Nothing was opened."}
    fresh = []
    if args.create_new:
        try:
            fresh = [str(n) for n in (json.loads(args.create_new) or [])]
        except (ValueError, AttributeError):
            return {"status": "error", "refused": True,
                    "error": "refused: --create-new is not a JSON list. "
                             "Nothing was opened."}
    ssn_ok = []
    if args.ssn_i9_ok:
        try:
            ssn_ok = [str(n) for n in (json.loads(args.ssn_i9_ok) or [])]
        except (ValueError, AttributeError):
            return {"status": "error", "refused": True,
                    "error": "refused: --ssn-i9-ok is not a JSON list. "
                             "Nothing was opened."}
    showed_up_on = None
    said = str(getattr(args, "showed_up_on", "") or "").strip()
    if said:
        if said.lower() == "today":
            showed_up_on = dt.date.today()
        else:
            try:
                showed_up_on = dt.date.fromisoformat(said)
            except ValueError:
                # REFUSED, NOT GUESSED. A day nobody can read would otherwise
                # narrow the week to NOBODY and report a clean run.
                return {"status": "error", "refused": True,
                        "error": "refused: --showed-up-on is not a date "
                                 "(YYYY-MM-DD) or \"today\". Nothing was "
                                 "opened."}
    return run_week(start, office_appstream=args.office,
                    office_key=args.office_key, live=args.live,
                    genders=genders, preview=args.preview, log=log,
                    office_settings=settings, create_new=fresh,
                    only=picked, ssn_i9_ok=ssn_ok,
                    showed_up_on=showed_up_on)


def roster_status(names, office_key: str = "raf", log=print) -> Dict:
    """WHO IS ACTIVE IN APEX, read and nothing else. Saves NOTHING.

    WHY THIS EXISTS. Until now the only way to ask Apex about a week was to
    run the week -- a two-hour write run -- and read what it said afterwards.
    So "is everyone active?" cost an evening every time it was asked, and on
    2026-12-27 the answer was lost anyway when the run's report came back
    empty: the run itself was fine, the relay would not carry its detail. A
    question that cheap should not ride on a job that expensive.

    It opens no window, presses no Save and creates no record: it filters the
    roster to one person at a time and reads the Status cell. The cell, never
    a row count, and never the tab -- `roster_statuses` says what that cost.
    """
    from automations.apex_new_starts import drive as D
    out: Dict = {"status": "ok", "probe": "roster-status", "people": {}}
    try:
        with apex.ApexSession(log=log, visible=False, auto_login=True) as s:
            page = s.page
            out["signed_in_at"] = page.url
            out["to_roster"] = D.to_roster(page, log=log)
            for nm in list(names or []):
                parts = str(nm).split()
                if not parts:
                    continue
                given, surname = parts[0], parts[-1]
                try:
                    found = D.search_roster(page, surname, given, log=log)
                    if found is None:
                        # None is NOT zero -- search_roster says so itself.
                        out["people"][nm] = "the roster search could not be run"
                        continue
                    # WHOSE ROW, not just what it says. See drive.roster_rows:
                    # the bare words cannot tell our person from a namesake,
                    # and every name came back doubled on 2026-12-28.
                    rows = D.roster_rows(page, surname)
                    if rows:
                        g, sn = given.lower(), surname.lower()
                        mine = [r for r in rows
                                if g in str(r.get("name") or "").lower()
                                and sn in str(r.get("name") or "").lower()]
                        out["people"][nm] = {
                            "mine": [r.get("status") or "" for r in mine],
                            "rows": rows,
                        }
                    else:
                        out["people"][nm] = "no row on the roster"
                except Exception as e:  # noqa: BLE001 -- one name never ends the sweep
                    out["people"][nm] = "error: %s: %s" % (type(e).__name__,
                                                           str(e)[:120])
                log("  %s -> %s" % (nm, out["people"][nm]))
    except Exception as e:  # noqa: BLE001
        out["status"] = "error"
        out["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
    return out


def probe_roster_row(office_key: str = "raf", surname: str = "",
                     log=print) -> Dict:
    """WHAT IS IN THE STATUS CELL? One surname, every cell, verbatim.

    The run prints a matched row reading "... Arlington Pending Edit" and
    then calls the same person "in Apex but not on Pending" -- the row reader
    found ZERO Pending rows on a page that shows one. It is not the duplicate
    rows (ids are de-duplicated) and not the two-records guard (that logs its
    own line), which leaves the status test: it accepts only a cell matching
    exactly active|pending|terminated, so a status sitting in with other text
    is invisible to it.

    This is the same fault as 2026-12-17, when eleven people went to by_hand
    with the evidence printed one line above the verdict. Guessing the
    selector is what cost those releases, so this prints the cells instead.

    Reads only: no click, no type, no save.
    """
    from automations.apex_new_starts import drive as D
    out: Dict = {"status": "ok", "probe": "roster-row", "surname": surname}
    try:
        with apex.ApexSession(log=log, visible=False, auto_login=True) as s:
            page = s.page
            page.wait_for_timeout(1500)
            out["to_roster"] = D.to_roster(page, log=log)
            out["rows"] = page.evaluate(
                r"""(w) => {
                     const want = String(w || '').toLowerCase();
                     const hits = [];
                     for (const r of document.querySelectorAll('table tr')) {
                       const cells = [...r.querySelectorAll('td')]
                         .map(c => (c.innerText || '').trim());
                       if (!cells.length) continue;
                       if (!cells.join(' ').toLowerCase().includes(want))
                         continue;
                       /* THE EXACT TEST THE RUN USES, reported beside the
                          cells it ran against, so the answer is a reading
                          and not another guess. */
                       const exact = cells.find(
                         c => /^(active|pending|terminated)$/i.test(c));
                       const loose = cells.find(
                         c => /(active|pending|terminated)/i.test(c));
                       hits.push({cells: cells.slice(0, 10),
                                  exact_status_cell: exact || null,
                                  loose_status_cell: loose || null,
                                  ids: [...r.querySelectorAll('a[href]')]
                                    .map(a => ((a.getAttribute('href') || '')
                                      .match(/employees\/(\d+)/) || [])[1])
                                    .filter(Boolean),
                                  /* WHERE THE ID REALLY LIVES. The row has
                                     no a[href] carrying employees/<id> --
                                     that is the whole fault -- so report
                                     every control and every attribute that
                                     could hold one, on the row and its
                                     cells, instead of guessing again. */
                                  row_attrs: [...r.attributes]
                                    .map(a => a.name + '=' + String(a.value)
                                      .slice(0, 60)),
                                  controls: [...r.querySelectorAll(
                                      'a, button, [ng-click], [data-id],'
                                      + ' [onclick], input[type=button]')]
                                    .slice(0, 8)
                                    .map(e => ({
                                      tag: e.tagName.toLowerCase(),
                                      text: ((e.innerText || e.value || '')
                                        .replace(/\s+/g, ' ').trim())
                                        .slice(0, 20),
                                      attrs: [...e.attributes].map(
                                        a => a.name + '=' + String(a.value)
                                          .slice(0, 70))})),
                                  digits_in_row: (r.outerHTML.match(
                                      /\b\d{6,8}\b/g) || []).slice(0, 6)});
                       if (hits.length >= 6) break;
                     }
                     return hits; }""", surname)
    except Exception as e:      # noqa: BLE001 -- a probe never fails a run
        out["status"] = "error"
        out["error"] = "%s: %s" % (type(e).__name__, str(e)[:160])
    return out


def probe_taxsave(office_key: str = "raf", person: str = "",
                  log=print) -> Dict:
    """WHY DOES PRESSING SAVE SEND NOTHING? One person, one press, measured.

    The tax tab's own watcher already matches herbjoyent.com on both hosts,
    so "nothing posted" is a reading off the wire and not a guess: on the
    12/29 catch-up the form stood ng-valid, ng-dirty, every box filled, and
    the press produced NO request at all. That is the thing this measures --
    what the Save control actually is, what Angular holds, and every non-GET
    response while it is pressed once.

    FILLS NOTHING AND TYPES NOTHING. The press is the only action, on the tab
    as Apex renders it, so the sole write is the one Apex would have made.
    The record is already Pending either way: a press that posts nothing
    leaves it exactly as it was.
    """
    from automations.apex_new_starts import drive as D
    out: Dict = {"status": "ok", "probe": "tax-save", "person": person}
    who = [{"name": person, "find": (person.split() or [""])[-1], "pages": {}}]
    seen: list = []
    try:
        with apex.ApexSession(log=log, visible=False, auto_login=True) as s:
            page = s.page
            D.guard_unsaved(page, log=log)
            page.on("response", lambda r: seen.append(
                "%s %s %s" % ((r.request.method or "?"), r.status, r.url[:90]))
                if (r.request.method or "GET").upper() != "GET" else None)
            page.wait_for_timeout(1500)
            out["to_roster"] = D.to_roster(page, log=log)
            D.keep_loaded(page, who, log=lambda *x: None)
            pid = page.evaluate(
                "async (p) => { const id = await window.__ansOpen(p);"
                " return id ? String(id) : ''; }", who[0])
            if not pid:
                out["status"] = "not-on-pending"
                return out
            page.wait_for_timeout(2000)
            if not D.go_tab(page, pid, "bank-info", people=who, log=log):
                out["status"] = "no-tax-tab"
                return out
            D.wait_for_all_named(page, ["MaritalStatus_input", "SSN"], log=log)
            out["saves"] = page.evaluate(
                r"""() => [...document.querySelectorAll(
                     'button, a, input[type=submit]')]
                     .filter(e => e.offsetParent)
                     .map(e => ({tag: e.tagName.toLowerCase(),
                                 text: ((e.innerText || e.value || '')
                                   .replace(/\s+/g, ' ').trim()).slice(0, 24),
                                 type: e.getAttribute('type') || '',
                                 click: (e.getAttribute('ng-click')
                                   || '').slice(0, 70),
                                 submit: (e.closest('form') || {})
                                   .getAttribute
                                   ? ((e.closest('form')
                                       .getAttribute('ng-submit')) || '')
                                   : '',
                                 disabled: !!e.disabled}))
                     .filter(e => /save/i.test(e.text)
                                  || /save/i.test(e.click))""")
            out["bindings"] = D.tax_bindings(page, log=log)
            seen.clear()
            hit = page.evaluate(
                r"""() => {
                     document.querySelectorAll('[data-ans-apply]')
                       .forEach(e => e.removeAttribute('data-ans-apply'));
                     const b = [...document.querySelectorAll(
                       'button, a, input[type=submit]')].find(e => {
                         if (!e.offsetParent || e.disabled) return false;
                         const t = ((e.innerText || e.value || '')
                           .replace(/\s+/g, ' ').trim()).toLowerCase();
                         return t === 'save'; });
                     if (!b) return '';
                     b.setAttribute('data-ans-apply', '1');
                     return 'ok'; }""")
            if not hit:
                out["status"] = "no-save-control"
                return out
            try:
                page.click("[data-ans-apply]", timeout=6000)
            except Exception as e:      # noqa: BLE001
                out["click_raised"] = type(e).__name__
            page.wait_for_timeout(4000)
            out["requests"] = list(seen[-12:]) or ["(none at all)"]
            out["after_url"] = page.url
            # AND THE OTHER CONTROL. The tax tab carries a SECOND button,
            # "Saved -> next", that is none of ours -- nothing in this repo
            # writes that text -- with no type=submit and no ng-click, so it
            # is wired by something internal. `find_save` only ever presses a
            # button whose text is exactly "save", so this one has never been
            # touched in any run. If the real persist lives here, that alone
            # explains a Save that sends nothing (2026-12-29).
            seen.clear()
            nxt = page.evaluate(
                r"""() => {
                     document.querySelectorAll('[data-ans-next]')
                       .forEach(e => e.removeAttribute('data-ans-next'));
                     const b = [...document.querySelectorAll(
                       'button, a, input[type=submit]')].find(e => {
                         if (!e.offsetParent || e.disabled) return false;
                         const t = ((e.innerText || e.value || '')
                           .replace(/\s+/g, ' ').trim()).toLowerCase();
                         return t !== 'save' && /saved/.test(t); });
                     if (!b) return '';
                     b.setAttribute('data-ans-next', '1');
                     return ((b.innerText || '')
                       .replace(/\s+/g, ' ').trim()).slice(0, 30); }""")
            out["next_button"] = nxt or "(not on the page)"
            if nxt:
                try:
                    page.click("[data-ans-next]", timeout=6000)
                except Exception as e:      # noqa: BLE001
                    out["next_click_raised"] = type(e).__name__
                page.wait_for_timeout(4000)
                out["next_requests"] = list(seen[-12:]) or ["(none at all)"]
                out["url_after_next"] = page.url
    except Exception as e:      # noqa: BLE001 -- a probe never fails a run
        out["status"] = "error"
        out["error"] = "%s: %s" % (type(e).__name__, str(e)[:160])
    return out


def probe_create(office_key: str = "raf", log=print) -> Dict:
    """ONE RUN THAT ANSWERS THE WHOLE QUESTION, instead of one field a day.

    Five rounds went on one guess each -- the roster search, the <li> tab, the
    leave guard, the disabled Save, the reload -- because the only thing that
    can see Apex's create form is an office box, and every question cost a
    release and a run. This opens the form once and reports ALL of it: every
    control with its type and value, what a dropdown offers, and then the part
    no fake page can answer -- what actually happens when a HALF-FILLED form
    is asked to leave.

    Opens nothing a person sees and SAVES NOTHING: it types into one field to
    make the form dirty, which is the state the real run is stuck in, and
    never presses Save. Read-only in the sense that matters -- no record is
    created, so nothing lands on payroll.
    """
    from automations.apex_new_starts import drive as D
    out: Dict = {"status": "ok", "probe": "create-form"}
    try:
        with apex.ApexSession(log=log, visible=False, auto_login=True) as s:
            page = s.page
            out["signed_in_at"] = page.url
            out["to_roster"] = D.to_roster(page, log=log)
            # the engine needs somebody, or it defines nothing
            D.load(page, [{"first": "A", "last": "B", "name": "A B"}],
                   dt.date.today().isoformat(), log=log)
            try:
                page.goto("https://apex.herbjoyent.com/employees/new",
                          wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(5000)
            except Exception as e:      # noqa: BLE001
                out["open_create"] = "%s: %s" % (type(e).__name__, str(e)[:120])
            out["create_url"] = page.url

            try:
                out["form"] = page.evaluate(
                    "() => window.__ansFormDump ? window.__ansFormDump() : null")
            except Exception as e:      # noqa: BLE001
                out["form"] = "dump failed: %s" % type(e).__name__

            # MAKE IT DIRTY -- the state the stuck runs are in.
            try:
                out["dirty"] = page.evaluate("""() => {
                    const i = [...document.querySelectorAll(
                        'input[type=text], input:not([type])')]
                        .find(x => x.offsetParent);
                    if (!i) return 'no visible text input';
                    i.focus(); i.value = 'ProbeDirty';
                    i.dispatchEvent(new Event('input', {bubbles: true}));
                    i.dispatchEvent(new Event('change', {bubbles: true}));
                    return 'typed into ' + (i.name || i.id || '?');
                }""")
            except Exception as e:      # noqa: BLE001
                out["dirty"] = "could not dirty it: %s" % type(e).__name__
            page.wait_for_timeout(1200)

            # WHAT DIALOGS DOES IT RAISE? Counted, not guessed.
            seen = []
            try:
                page.on("dialog", lambda d: (seen.append(d.type), d.accept()))
            except Exception:           # noqa: BLE001
                pass

            t0 = time.time()
            try:
                page.reload(wait_until="commit", timeout=25000)
                out["reload"] = "ok in %.1fs" % (time.time() - t0)
            except Exception as e:      # noqa: BLE001
                out["reload"] = "FAILED after %.1fs: %s" % (
                    time.time() - t0, type(e).__name__)
            out["dialogs"] = seen
            out["url_after_reload"] = page.url
            out["left_by_to_roster"] = D.to_roster(page, log=log)
            out["url_at_end"] = page.url

            # EVERY ESCAPE, MEASURED, IN ONE RUN. The reload takes 0.1s here
            # and times out in the real run on the same page, so the page the
            # run is standing on is wedged in a way this one is not. Rather
            # than a ninth guess: dirty the form again and try each way out,
            # reporting which actually moves.
            try:
                page.goto("https://apex.herbjoyent.com/employees/new",
                          wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(3000)
                page.evaluate("""() => {
                    const i = [...document.querySelectorAll(
                        'input[type=text], input:not([type])')]
                        .find(x => x.offsetParent);
                    if (i) { i.focus(); i.value = 'ProbeDirty2';
                        i.dispatchEvent(new Event('input', {bubbles: true})); }
                }""")
                page.wait_for_timeout(1000)
            except Exception as e:      # noqa: BLE001
                out["redirty"] = "%s" % type(e).__name__

            t1 = time.time()
            try:
                page.goto("https://apex.herbjoyent.com/roster",
                          wait_until="domcontentloaded", timeout=25000)
                out["escape_goto"] = "ok in %.1fs -> %s" % (
                    time.time() - t1, page.url)
            except Exception as e:      # noqa: BLE001
                out["escape_goto"] = "FAILED after %.1fs: %s" % (
                    time.time() - t1, type(e).__name__)

            # A FRESH TAB CANNOT BE HELD BY ANOTHER TAB'S FORM. Same context,
            # so the same sign-in; the stuck one can simply be abandoned.
            t2 = time.time()
            try:
                ctx = page.context
                nt = ctx.new_page()
                nt.goto("https://apex.herbjoyent.com/roster",
                        wait_until="domcontentloaded", timeout=25000)
                nt.wait_for_timeout(2000)
                out["escape_new_tab"] = "ok in %.1fs -> %s" % (
                    time.time() - t2, nt.url)
                out["new_tab_engine"] = len(D.load(
                    nt, [{"first": "A", "last": "B", "name": "A B"}],
                    dt.date.today().isoformat(), log=log))
                nt.close()
            except Exception as e:      # noqa: BLE001
                out["escape_new_tab"] = "FAILED after %.1fs: %s: %s" % (
                    time.time() - t2, type(e).__name__, str(e)[:90])
    except Exception as e:              # noqa: BLE001
        out["status"] = "error"
        out["error"] = "%s: %s" % (type(e).__name__, str(e)[:300])
    for k, v in out.items():
        log("  %-20s %s" % (k, str(v)[:400]))
    return out


def _drop_our_lock() -> None:
    """Give back the board lock -- ONLY if this process is the one holding it
    (the agent took it under this run's pid). Never someone else's."""
    import os
    try:
        from automations.icd_onboarding import eco_job as EJ
        parts = EJ.lock_path().read_text(encoding="utf-8").split()
        if len(parts) > 1 and int(parts[1]) == os.getpid():
            EJ.drop_board_lock()
    except Exception:       # noqa: BLE001 -- no lock is nothing to give back
        pass


def _answer_job(args) -> int:
    """Run the job and send its answer to the relay -- once, whatever happens.

    HOW THE OFFICE'S AGENT RUNS NEW STARTS -> APEX since 2026-12-10: started
    detached, exactly the way the scheduled board pass is (office_jobs says
    why), so nobody is waiting on the far end of a pipe and this process has
    to say how it went itself. Three ways it can end, and each one answers:
    run_week returns (its result), run_week raises (the error), or it is still
    going after APEX_RUN_MAX_S (stopped, with "check Apex before pressing
    again" -- a save may have happened). The board lock is given back on every
    one of them.
    """
    import json
    import os
    import threading
    from automations.icd_alerts import config as C
    from automations.icd_alerts import office_jobs as OJ
    key = (args.office_key or "").strip().lower()
    rec = next((r for r in C.active_enrollments()
                if str(r.get("office_key") or "").strip().lower() == key
                and r.get("relay_url") and r.get("relay_key")), None)
    if rec is None:
        print("no relay enrolment for %s on this computer -- nothing was "
              "opened and there is nowhere to answer" % key)
        _drop_our_lock()
        return 2
    said: List[str] = []

    def log(*a) -> None:
        line = " ".join(str(x) for x in a)
        said.append(line)
        print(line, flush=True)

    once = threading.Lock()
    sent: List[bool] = []

    def answer(res: Dict) -> bool:
        with once:
            if sent:
                return sent[0]
            res = OJ._stamp(dict(res), bool(args.live))
            if res.get("status") == "error":
                lines = OJ.browser_lines("\n".join(said))
                if lines:
                    res.setdefault("browser_log", lines)
            # A RUN THAT HELD PEOPLE BACK NEEDS ITS LOG TOO, not just one
            # that errored. This runs detached on a computer nobody can
            # reach, so its log file is unreadable from here -- and the
            # 12/12 send came back `filled` with 1 in and 25 held, every one
            # of them "stopped before employment record, user profile, tax &
            # bank", which is `go_tab` failing on the first tab and says
            # nothing about why. Two blind rounds of guessing later, this is
            # the cheaper fix: the tail travels with the answer.
            #
            # A Social cannot be in here -- nothing logs one (see
            # `drive.hand_over`: counts only) -- and names already travel in
            # `added` and the held list beside it.
            held = res.get("needs_hand") or res.get("blocked") or []
            if held and not res.get("log_tail"):
                # BOTH ENDS, NOT JUST THE LAST 120 LINES. The triage runs
                # FIRST and the walk after it, and a week of people is long
                # enough that the walk pushed the triage off the top -- so
                # five "the All Employees search could not be run" verdicts
                # came back with the lines that explain them already gone.
                # THE MIDDLE IS WHERE THE PEOPLE ARE. 60 head + 60 tail kept
                # the triage and the last person and threw away everybody in
                # between -- so three rounds of looking at why one person's
                # tax & bank tab did not stick read the lines of a different
                # person each time (2026-12-15). A week is
                # a few hundred short lines; keep them.
                lines = [str(x)[:600] for x in said]
                if len(lines) > 1500:
                    lines = (lines[:250]
                             + ["… %d line(s) left out …" % (len(lines) - 1500)]
                             + lines[-1250:])
                res["log_tail"] = lines
            ok = OJ.send_result(rec, args.answer_job, res)
            sent.append(bool(ok))
            print("answered job %s: %s (%s)" % (
                args.answer_job, res.get("status"),
                "sent" if ok else "the relay did not take it"), flush=True)
            return bool(ok)

    def ceiling() -> None:
        # CARRY THE LOG OUT WITH IT. A run that hits the ceiling used to
        # answer with one sentence and `os._exit`, so a 110-minute run that
        # really had added people reported NOTHING about which ones -- and
        # "check Apex before pressing again" is not checkable when the run
        # will not say who it touched (2026-12-17). Everything said so far
        # is already in `said`; the tail of it is what names them.
        done = [ln for ln in said
                if ("saved (" in ln or "created" in ln or "ACTIVE" in ln
                    or "triage:" in ln or "added" in ln.lower())]
        # THE START OF THE LOG, NOT JUST THE END. `log_tail` keeps the last
        # 400 lines, and one person's walk is ~25 of them -- so a run that
        # gets through 14 people has already pushed the roster read and the
        # triage off the top, which are the two lines that say whether the
        # run spent its time on lookups or on work (2026-12-18).
        answer({"status": "error",
                "head": said[:60],
                "error": "new starts -> Apex was still going after %d minutes, "
                         "so it was stopped. Some people may already be in "
                         "Apex -- check Apex before pressing again."
                         % (OJ.APEX_RUN_MAX_S // 60),
                "log_tail": said[-400:],
                "got_somewhere": done[-80:]})
        _drop_our_lock()
        os._exit(3)

    timer = threading.Timer(OJ.APEX_RUN_MAX_S, ceiling)
    timer.daemon = True
    timer.start()
    try:
        try:
            res = _from_args(args, log=log)
        except BaseException as e:      # noqa: BLE001 -- every end answers
            res = {"status": "error",
                   "error": "new starts -> Apex: %s: %s"
                            % (type(e).__name__, str(e)[:300])}
    finally:
        timer.cancel()
        _drop_our_lock()
    res.pop("refused", None)
    try:
        print(json.dumps(res, indent=2))
    except (TypeError, ValueError):
        print("(result not printable as JSON)")
    return 0 if answer(res) else 1


if __name__ == "__main__":
    raise SystemExit(main())
