"""The board steps an office's OWN computer does, for itself.

Megan, 2026-11-24: *"we need it to work like lucy eco does"* -- so these are
not jobs handed out by a Lucy. They are features of the office's own agent, the
same shape as every other thing on that machine: `sara_read`, `box_read`,
`optix_read`, `resume_push`. Each reads the office's own source with the
office's own login, on the agent's tick, with nothing on screen.

    python -m automations.icd_onboarding.eco_steps          # one pass, dry
    python -m automations.icd_onboarding.eco_steps --write

WHY THIS FILE AND NOT `icd_onboarding.run`. That module is the HUB's runner and
cannot go on an office Mac: measured 2026-11-24, its import closure is one file
but its RUN closure reaches 90 Hub modules -- `presses` to OwnerVille's Hub
session, `sheet` to gspread. An office computer has no Google access at all.
This file holds only the steps that reach their source the ECO way, and it
grows one step at a time as each one's ECO reader lands; `run.py` delegates to
it, so there is ONE implementation of a step and not a Hub copy and an office
copy drifting apart.

THE BOARD IS REACHED THROUGH THE RELAY, always. `fillers.rows_anywhere` and
`fillers.apply_anywhere` already choose: gspread on a Lucy, the relay on an
office machine (`relay_board`). Nothing here knows the difference, which is
why the same step body is correct on both.

A STEP THAT CANNOT READ ITS SOURCE TICKS NOTHING AND SAYS SO. It never answers
"nobody" on a read that did not happen ([[feedback_empty_means_proven_zero]]):
a machine without the token for this office's reception account is not broken,
it is simply not the one that does that job, and a skipped pass must never be
mistaken for an office where nobody has been contacted.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import pathlib
import sys
from typing import Dict, List, Sequence, Tuple, Optional

from automations.icd_onboarding import board as B
from automations.icd_onboarding import board as BB          # the moved seed's name for it
from automations.icd_onboarding import fillers as F
from automations.shared import campaign as _CAMP


def _page_answers(app, where, log=print, *, unknown: bool = True) -> bool:
    """Ask the page a trivial question and SAY so, naming where we asked.

    The seed's page answers `evaluate` inside the session opener and is dead
    by the time the step reads it, with nothing in between but two context
    managers handing it over (`eco_steps.appstream_here` ->
    `sessions.appstream_anywhere` -> the step). A `sync_playwright` session
    suspended across a generator yield is the one hazard this module has
    already been bitten by -- "in the agent's own process a second Playwright
    context tears the first one down" (2026-12-01) -- so the boundaries get
    measured rather than reasoned about.

    Cheap on purpose: one round trip, and it never raises.

    `unknown` IS WHAT TO ANSWER WHEN THE PAGE CANNOT BE ASKED AT ALL -- a
    `None` page, a half-built driver, an object with no `evaluate`. The
    default is True, which is right for the three call sites that only log:
    instrumentation must never fail a step.

    IT IS WRONG FOR A CALLER DECIDING WHETHER TO OPEN A FRESH SESSION, and
    that cost funnel 11280's whole calendar on Raf's box on 2026-12-07. The
    Retention row read fine, the walk died with TargetClosedError, and the
    retry asked this -- which could not reach the page, answered "fine" and
    SAID NOTHING, so the one recovery that would have fixed it never ran and
    68 people kept the week's Sunday as their Start. A page we cannot even
    ask is a page worth replacing: a fresh session costs one sign-in, and the
    alternative is losing the funnel. Those callers pass `unknown=False`.

    Either way it now logs. A branch that returns silently is a branch nobody
    can find from the far side of a relay.
    """
    # BOTH KINDS OF CALL, because the first measurement (.14) asked the wrong
    # question. `evaluate` answered at all three hand-overs and the step then
    # died on `locator("#searchMC").count()` -- so "the page is alive" was
    # never the thing in doubt. `evaluate` goes to the page; a locator count
    # goes through the FRAME. Asking both says which of the two is gone, which
    # is the difference between a detached frame and a closed target.
    # `app` may be the driver or a bare page -- callers have both. Guarded,
    # because this is INSTRUMENTATION and must not be able to fail a step:
    # reaching for `.page` can itself raise on a half-built driver.
    try:
        page = getattr(app, "page", app)
    except Exception as e:      # noqa: BLE001
        log("  could not even reach the board's page at %s (%s getting .page)"
            % (where, type(e).__name__))
        return unknown

    def _why() -> str:
        """What the page itself said on its way out.

        `appstream_here` already attaches crash/close/context-close listeners
        and parks them on `app._went_away`, and NOTHING has ever read them
        out. A renderer CRASH and a CLOSE are the same TargetClosedError to a
        caller and want completely different fixes -- a crash is a page that
        died under a heavy read, a close is somebody shutting it.
        """
        got = getattr(app, "_went_away", None) or []
        return ("; it said: " + ", ".join(str(g) for g in got)) if got else \
               "; it said nothing (no crash or close event arrived)"

    try:
        page.evaluate("1")
    except AttributeError:
        # NOT A PAGE WE CAN ASK ABOUT -- `None`, or a driver whose page was
        # never built. Said out loud, because this is the branch that went
        # quiet on funnel 11280.
        log("  there is no board page to ask at %s (%s has no evaluate)"
            % (where, type(page).__name__))
        return unknown
    except Exception as e:      # noqa: BLE001
        log("  the board's page was ALREADY GONE at %s (%s, on evaluate)%s"
            % (where, type(e).__name__, _why()))
        return False
    try:
        n = page.locator("#searchMC").count()
        # THE OBJECT'S IDENTITY, because the two remaining explanations are
        # told apart by nothing else. On .15 the identical call -- this exact
        # locator count -- answered "x1" at the hand-over and raised
        # TargetClosedError on the step's very next statement. Either the step
        # is holding a DIFFERENT page, or the `with` itself is the boundary.
        log("  the board's page answers at %s (switcher x%d, page #%x)"
            % (where, n, id(page)))
        return True
    except AttributeError:
        log("  the board page at %s answers evaluate but has no locator (%s)"
            % (where, type(page).__name__))
        return unknown
    except Exception as e:      # noqa: BLE001
        log("  the board's page's FRAME was already gone at %s (%s, on a "
            "locator count -- evaluate had just answered)%s"
            % (where, type(e).__name__, _why()))
        return False


def _trace(limit: int = 1800) -> str:
    """The failing step's traceback, for a caller that is not on this machine.

    A MESSAGE IS NOT A DIAGNOSIS. Every wrong answer about this board in the
    last two days came back as one line -- "Target page, context or browser
    has been closed", "No module named ...", "using Playwright Sync API inside
    the asyncio loop" -- and each cost a guess, a release and a wait, because
    the one thing a line does not say is WHERE. The frames were sitting in the
    subprocess the whole time and nothing carried them out.

    Trimmed from the END, where the cause is; the top frames are always this
    module's own loop.
    """
    import traceback as _tb
    txt = _tb.format_exc()
    return txt[-limit:] if len(txt) > limit else txt


class StepNotHere(Exception):
    """This step's SOURCE is not on this machine, so nothing was read.

    Not an error and not a zero, which is the whole point. The module note
    above already says a step that cannot read its source ticks nothing and
    says so -- but it said so only in the LOG, and answered its caller with
    `return 0`. From the Hub that is indistinguishable from a week where
    nobody has signed anything, and the on-demand prover printed it as
    "ok  0 cell(s)" for Blue Ink and Contact Added on Raf's box on
    2026-12-01, which is how I came to tell Megan two steps were moved when
    neither had read a thing ([[feedback_empty_means_proven_zero]]).

    So it is its own answer. `run_once` records {"skipped": why}, the pass
    log says the same sentence it always did, and nothing is written -- the
    behaviour is unchanged; only the REPORT stops lying.
    """


def reception_account(office_key: str) -> str:
    """The office's OWN reception Gmail, off the second-round roster.

    Megan, 2026-11-11: "each ICD will have their own reception email" -- so
    this is a per-office login like OwnerVille or Blue Ink, not one account
    every office would have to be given a key to.

    ON THIS OFFICE'S OWN COMPUTER the roster is unreachable -- it is a Google
    Sheet -- so the address the ICD gave the installer
    (`icd_alerts.onboarding_setup.reception_email`) is the answer there. Asked
    of the machine FIRST, because a machine that has been told is never wrong
    about its own office, and the roster read costs a Sheets call.
    """
    try:
        from automations.icd_alerts import onboarding_setup as OS
        said = OS.reception_email()
        if said:
            return said
    except Exception:      # noqa: BLE001 -- not an ECO machine
        pass
    # THE ROSTER IS OURS, not theirs: it is a Google Sheet, so this half
    # runs on a Lucy and simply is not available on an office Mac. A
    # machine that has been told its own address never reaches it.
    try:
        from automations.icd_onboarding import run as R
        from automations.second_round_contacts import roster as SR
        want = str(R._appstream_id(office_key) or "").strip()
        if not want:
            return ""
        for o in SR.read():
            if want in [str(x).strip() for x in (o.offices or [o.office])]:
                return str(o.account or "").strip()
    except Exception:          # noqa: BLE001 -- no roster here
        return ""
    return ""


# WHAT A STEP WANTS TO SAY ABOUT AN ANSWER THAT IS NOT AN ERROR.
#
# A step hands back one number, and `0` carries no reason with it. On a Lucy
# that is survivable -- the log is on the machine somebody is reading. On an
# office's own Mac it is not: the Hub sees the answer and nothing else, so
# "nothing left to do" and "read something and recognised none of it" arrive
# identically, which is how `contacts` sat at a clean zero on Raf's box for an
# afternoon (2026-12-07).
#
# Raising was the wrong cure. A person who really is not in the reception book
# is a true zero and must stay one. So a step may leave a line HERE, the runner
# copies it onto that step's row in the report, and `arm --run` prints it. It
# never changes what the step answered.
NOTES: Dict[str, str] = {}


def note(step: str, said: str) -> None:
    """Leave one line for the report about the answer this step is giving."""
    NOTES[str(step)] = str(said).strip()[:900]


def take_note(step: str) -> str:
    """The line that step left, if any, and forget it."""
    return NOTES.pop(str(step), "")


def token_account(svc) -> str:
    """Which Google account the credential in hand actually belongs to.

    Lower-cased, or "" when the account will not say. Used to catch a token
    minted under the wrong sign-in -- see `contacts`.
    """
    try:
        me = svc.people().get(resourceName="people/me",
                              personFields="emailAddresses").execute()
    except Exception:           # noqa: BLE001 -- the read below says it louder
        return ""
    for a in (me.get("emailAddresses") or []):
        got = str(a.get("value") or "").strip().lower()
        if got:
            return got
    return ""


# DIGI DOCS SENT MEANS PHONE AND EMAIL WERE VERIFIED (Megan, 2026-12-07:
# "phone and email verify should also be being checked if digi docs were
# sent"; and on the same day, "our OBCL should be marked that those 2 columns
# were done if they've been sent their digital documents").
#
# A bundle cannot go out to a number and an address nobody has confirmed, so
# the send IS the evidence. `digi_docs.run` already ticks the two the moment
# it adds a Spectrum rep to OwnerVille -- but only for Spectrum, and only on
# the pass that did the adding. Somebody sent on an earlier run, or onboarded
# for anything else, kept two blank cells on a board whose whole job is to
# show what is outstanding. On Raf's week of 12/06 that was eleven people with
# a Digi Docs tick and two empty boxes each.
#
# A DERIVATION, NOT A SECOND SOURCE. It writes nothing OwnerVille disagrees
# with: `plan` already leaves an answered cell alone, so a real reading from
# the Charter page always wins and this only ever fills a blank. It runs in
# the ownerville step because that step already owns all three columns
# (`fillers.SOURCES`), so no new source and no new permission.
#
# CHARTER ROWS ONLY. Phone Verify and Email Verify are Charter's own boxes
# (`shared.campaign.CHARTER_STEPS`): an AT&T rep never does them, and on the
# D2D OBCL the cells read "doesn't apply" rather than sitting blank. Nothing
# writes that NA into the sheet -- `board._printed_steps` supplies it for the
# printout -- so an unscoped derivation finds a blank cell and ticks it, which
# on Raf's board (campaign att, a few Charter classrooms) would have stamped
# a date into two columns most of his week does not have. `plan` has no
# campaign filter of its own; the scoping has to happen here.
VERIFIED_BY_DIGI_DOCS: Sequence[str] = ("Phone Verify", "Email Verify")


def verify_from_digi_docs(rows: List[Dict], verdicts: Dict) -> int:
    """Mark Phone/Email Verify for anybody whose Digi Docs is answered.

    `rows` is the week's board; `verdicts` is this pass's answers, which is
    edited in place. Counts the people touched, not the cells.

    BOTH SOURCES OF "SENT", because they disagree by one pass: the bundle this
    run just recorded is in `verdicts` and not yet on the board, and the one
    sent last Tuesday is on the board and not in `verdicts`.
    """
    # WHOSE ROW HAS THESE BOXES AT ALL, by the row's own Campaign cell. A
    # name nobody can find a row for is left out: it is somebody on another
    # week, and guessing their campaign is how an AT&T rep gets a Charter tick.
    charter = set()
    for r in rows or []:
        name = ("%s %s" % (r.get("Name", ""), r.get("Last Name", ""))).strip()
        if not name:
            continue
        if set(VERIFIED_BY_DIGI_DOCS) <= set(B.steps_for(r)):
            charter.add(B._fold(name))

    sent = set()
    for r in rows or []:
        if str(r.get(B.TERMINATED_AT) or "").strip():
            continue                    # marked off -- not ours to tick
        if B.answered(r.get("Digi Docs")):
            name = ("%s %s" % (r.get("Name", ""), r.get("Last Name", ""))).strip()
            if name:
                sent.add(name)
    for who, answers in (verdicts or {}).items():
        got = (answers or {}).get("Digi Docs")
        # True, or a date/word a reading put there -- but never an ASK, which
        # is the step saying it is still waiting.
        if got is True or (isinstance(got, str) and B.answered(got)):
            sent.add(str(who))
    touched = 0
    for who in sorted(sent):
        if B._fold(who) not in charter:
            continue                    # AT&T row: these boxes are not theirs
        answers = verdicts.setdefault(who, {})
        for col in VERIFIED_BY_DIGI_DOCS:
            answers.setdefault(col, True)
        touched += 1
    return touched


def contacts(office_key: str, week_start: dt.date, *,
             dry_run: bool = True, log=print) -> int:
    """Contact Added, read off the office's reception Google Contacts.

    Megan, 2026-11-09: "we need to connect to Eve's already built automation
    that's adding 2nd round contacts." Her job puts every second-round
    applicant into that owner's reception account; this asks the account
    whether the contact is there.

    IT ASKS THE ACCOUNT, NOT THE JOB'S NOTES. This used to read
    `second_round_contacts`'s state file, which records what the sync BELIEVES
    it did -- a different thing from what is in the account, and where they
    disagree the account is right. That file held 98 contacts and matched 0 of
    Raf's 21 for the week of 11/08, with no way to tell a sync that had not
    run from one whose notes were about other offices. A contact either exists
    or it does not.

    IT ALSO COVERS THE PEOPLE ADDED BEFORE THE BOARD EXISTED, which an
    as-it-happens tick cannot: somebody contacted at their second round three
    weeks ago is never re-added, so a tick that only fired on creation would
    leave them blank for ever. On the real OBCL Contact Added is true for
    nearly everybody, and that is why this is a LOOKUP.

    PHONE, THEN EMAIL. NEVER THE NAME. An applicant types their own name into
    ApplicantStream, so the two sides disagree over Mike/Michael, a middle
    name, a married name or an accent -- and a name match that is wrong ticks
    a step for somebody nobody ever rang. The ten digits of the phone are the
    same in both.

    SKIPPED, NOT FAILED, where this machine holds no token for that account --
    the Sterling inbox's rule. A box without the token is not broken; it is
    simply not the one that does this job. Nothing is ticked on the way past,
    so a skipped pass can never be mistaken for "nobody has been contacted"
    ([[feedback_empty_means_proven_zero]]).
    """
    from automations.second_round_contacts import contacts as K
    from automations.applicant_contacts.extract import phone10

    account = reception_account(office_key)
    if not account:
        raise StepNotHere(
            "%s has no reception account -- not on the second-round roster "
            "and none given to the installer -- so Google Contacts was never "
            "opened. Nothing was read." % office_key)
    if not K.has_token(account):
        raise StepNotHere(
            "no Google Contacts token for %s on this machine (%s), so "
            "nothing was read. This step runs where that token is."
            % (account, K.token_file(account)))

    # THE BOARD FIRST, AND OFTEN NOTHING AFTER IT. Reading this account means
    # paging the WHOLE of it -- Alphalete's reception Gmail holds 16,000-odd
    # contacts (Megan, 2026-11-11: "ours will be much larger than anyone
    # else's"), which is 17 pages, 29 times a day on the half-hourly run. A
    # tick never comes off, so once everybody on the week is ticked the answer
    # cannot change and the whole read is wasted work.
    rows = F.rows_anywhere(office_key, week_start, log=log)
    # A BOARD WITH NOBODY ON IT IS A FAILED READ, NOT A FINISHED WEEK.
    #
    # The two used to come out the same way. With no rows, `want` is empty, so
    # the "everybody is already ticked" line below fired -- and the step
    # answered "0 cells" exactly as it does on a genuinely finished week. On an
    # office's own Mac the board is read through the Apps Script relay, which
    # can answer nothing for reasons that have nothing to do with the week (an
    # undeployed script, the wrong tab, a Date where a label was expected --
    # that last one cost Raf's box 2026-12-07), and every one of those came
    # back to the Hub as a clean zero.
    #
    # So an empty read says so and the pass fails on it. There is always at
    # least one person on a week this step is asked about: the seed put them
    # there ([[feedback_empty_means_proven_zero]]).
    if not rows:
        raise RuntimeError(
            "%s's board came back with nobody on the week of %s, so there was "
            "nothing to look up and nothing was ticked. The week's people are "
            "what the seed writes, so an empty read is the board read failing, "
            "not a week with no starts."
            % (office_key, B.week_label(week_start)))
    live = [r for r in rows if not str(r.get(B.TERMINATED_AT) or "").strip()]
    want = [r for r in live if not str(r.get("Contact Added") or "").strip()]
    if not want:
        log("  contacts: all %d on the board are already ticked -- not reading "
            "%s" % (len(live), account))
        return 0

    try:
        svc = K.service(account)
        signed_in = token_account(svc)
        # WHOSE ACCOUNT IS THIS, REALLY? `has_token` only says a file with
        # that name is on the disk, and the name is made from the address we
        # MEANT -- `contacts-rw-token-alphaletereception.json` -- while what
        # is inside it is whichever Google account somebody actually picked in
        # the chooser when they ran the one-time flow at that Mac.
        #
        # Get that wrong and nothing fails. The read succeeds, against the
        # wrong account, and comes back with a few hundred of somebody's own
        # contacts instead of the office's reception book -- so every person
        # on the week matches nobody and the step answers a clean zero. On
        # Raf's box on 2026-12-07 that zero would have taken Contact Added
        # from 97% of the office to none of it, and there was nothing in the
        # answer to say why ([[feedback_dont_explain_away_a_zero]]).
        #
        # One call, before the 17-page read, and it is the cheapest call in
        # the step.
        if signed_in and signed_in != account.strip().lower():
            raise RuntimeError(
                "the Google Contacts token on this machine is signed in as "
                "%s, not %s. The lookup would have read the wrong account's "
                "contacts and matched nobody, so nothing was ticked. "
                "Re-authorise on that Mac and pick %s in the account chooser."
                % (signed_in, account, account))
        by_phone, by_email = K.existing_index(svc)
    except Exception as e:      # noqa: BLE001 -- re-raised with the reason
        # AN ACCOUNT THAT COULD NOT BE READ IS NOT AN ACCOUNT WITH NOBODY IN
        # IT -- and until 2026-12-07 this said so to the LOG and then answered
        # "0 cells" to whoever asked. On a Lucy that log is on the same
        # machine as the person reading it; on an office's own Mac it is not,
        # and the Hub only ever gets the step's answer. So the one branch that
        # meant "this is broken" was indistinguishable from the one that meant
        # "there was nothing to do" -- which is how `contacts` sat at a clean
        # zero on Raf's box with no way to see why.
        #
        # It raises now. The pass reports the reason per step, the box's log
        # still has the line, and a step that could not read its source can
        # never again be mistaken for a step with nothing to tick
        # ([[feedback_dont_explain_away_a_zero]]).
        log("  contacts: could not read %s: %s: %s -- nothing ticked"
            % (account, type(e).__name__, str(e)[:160]))
        raise RuntimeError(
            "could not read %s's Google Contacts on this machine, so nothing "
            "was ticked: %s: %s" % (account, type(e).__name__, str(e)[:400]))
    log("  contacts: %s holds %d contact(s) with a phone, %d with an email "
        "(looking for %d of %d)"
        % (account, len(by_phone), len(by_email), len(want), len(live)))
    # AN ACCOUNT WITH NOTHING IN IT IS A READ THAT CAME BACK EMPTY.
    #
    # The reception book is where the second-round sync puts every applicant
    # it rings; Alphalete's holds 16,000-odd. A call that answers "no
    # connections" and does not raise is the People API saying it looked
    # somewhere else -- the wrong project's credential, a scope that carries
    # no data, an account somebody has never actually used. Whatever the
    # cause, matching 80 people against nothing is not a lookup, and every
    # one of those 80 would come back unticked.
    if not by_phone and not by_email:
        raise RuntimeError(
            "%s answered with no contacts at all -- not one phone and not one "
            "email -- so the %d people on the week of %s were matched against "
            "nothing and none of them was ticked. That is the read failing, "
            "not an empty reception book."
            % (account, len(want), B.week_label(week_start)))

    verdicts = {}
    how = {"phone": 0, "email": 0}
    # only the ones still missing the tick -- the rest cannot change.
    for r in want:
        name = ("%s %s" % (r.get("Name", ""), r.get("Last Name", ""))).strip()
        ph = phone10(str(r.get("Phone") or ""))
        em = str(r.get("Email") or "").strip().lower()
        if ph and ph in by_phone:
            hit = "phone"
        elif em and em in by_email:
            hit = "email"
        else:
            continue
        how[hit] += 1
        verdicts[name] = {"Contact Added": True}
    if verdicts:
        log("    matched %d: %s"
            % (len(verdicts), ", ".join("%d by %s" % (v, k)
                                        for k, v in how.items() if v)))
    else:
        askable = sum(1 for r in want
                      if str(r.get("Phone") or "").strip()
                      or str(r.get("Email") or "").strip())
        log("    matched 0 of the %d still missing a tick (%d of them had a "
            "phone or an email to match on)" % (len(want), askable))
        # AND IT SAYS SO TO WHOEVER ASKED, not only to the log on that desk.
        #
        # A person who is genuinely not in the book is a real zero and must
        # stay one -- unread and not-done are the same blank cell here, so a
        # step that failed rather than returning 0 would be refusing to
        # answer the one thing it is right about. But the numbers that tell a
        # real zero from a broken read (how many the account holds, how many
        # had something to match on) were only ever printed on the office's
        # own Mac, and the Hub got "ok, 0 cell(s)" -- which is also what a
        # finished week looks like.
        #
        # So the numbers travel with the answer instead of replacing it, and
        # whoever reads a zero from the Hub can see which zero it is
        # ([[feedback_dont_explain_away_a_zero]]).
        note("contacts",
             "none of the %d on the week of %s matched anything in %s, which "
             "holds %d contact(s) with a phone and %d with an email; %d of "
             "the %d had a phone or an email to match on"
             % (len(want), B.week_label(week_start), account, len(by_phone),
                len(by_email), askable, len(want)))
    return F.apply_anywhere(office_key, week_start, "contacts",
                            verdicts, dry_run=dry_run, log=log)


# --- ApplicantStream, on this office's own computer ---------------------------
# Set the first time a pass starts the board's browser in this process --
# see `appstream_here`.
_BOARD_CHROME_FRESH = False


def forget_board_chrome() -> None:
    """Let the next `appstream_here` quit and relaunch the board's Chrome.

    REATTACHING IS NOT A RECOVERY when the profile's context has gone.
    Measured on Raf's box, release 2026.12.05.1, after the first funnel's work:

        SAME CHROME; context pages=0; browser connected=False contexts=0;
        chrome pids at the start [63161 ... 63206], now [the same nine]

    Chrome is alive and its processes are untouched, and it has NO contexts
    left -- something closed the persistent context, which takes the profile's
    only window with it. A fresh `connect_over_cdp` to that Chrome gets the
    same nothing, which is exactly what the first revive did.

    `_BOARD_CHROME_FRESH` exists so a pass quits the old Chrome ONCE rather
    than once per step; clearing it says "the browser you were given is gone,
    start another one" without weakening that.
    """
    global _BOARD_CHROME_FRESH
    _BOARD_CHROME_FRESH = False


@contextlib.contextmanager
def appstream_here(log=print):
    """An `ApplicantStream` driver bound to THIS office's own Chrome.

    WHY THIS EXISTS. `applicant_tracker.applicantstream.session` binds to the
    warm console `shared.tableau_patchright` keeps alive on OUR machines, and
    that module cannot ship -- it imports `recruiting_report.opt_phase` and
    the Hub behind it. The DRIVER can: measured 2026-11-24, the only
    `automations` import in applicantstream.py is inside `session()`, and the
    class itself needs nothing but a Playwright page.

    ITS OWN CHROME, NOT THE PUSH'S (`icd_onboarding.board_chrome`), since
    2026-12-03. It used to share the push's browser, on the reasoning that
    `as_signin` gives: that one already holds this office's sign-in, and a
    sign-in proven in some other browser proves nothing about the one the
    scheduled reads use. True of the LOGIN and wrong about the BROWSER --
    `_connect` keeps `ctx.pages[0]` and closes every other tab, so the two
    owners took each other's page and the loser reported a dead browser that
    every probe showed healthy. Thirteen fixes and the symptom never moved;
    `board_chrome` has the whole account of it. The board's profile signs
    itself in on its first read, unattended, so nothing is owed to a person.

    BACKGROUND, ALWAYS. A scheduled read on somebody's office computer opens
    nothing they can see ([[feedback_eco_runs_in_background]]). `_connect`
    hides the window and keeps focus where it was; this is not in
    `icd_alerts.visible_windows` and must never be.

    It does NOT close the browser. One pass runs several steps and each opens
    a session, so closing it here would cost a cold start -- and a warm
    browser on its own profile costs nobody anything.
    """
    from automations.applicant_tracker.applicantstream import (
        ApplicantStream, DEFAULT_TIMEOUT_MS, NAV_TIMEOUT_MS)
    from automations.icd_onboarding import board_chrome as BC
    try:
        from patchright.sync_api import sync_playwright
    except ImportError:                 # noqa: F401 -- a box without patchright
        from playwright.sync_api import sync_playwright

    # A BROWSER OF THIS PASS'S OWN, not whatever is already open.
    #
    # MEASURED, after four releases of guessing (Raf's box, 2026-12-03, on
    # release .10). The seed attached fine and then its very first page read
    # found everything shut:
    #
    #   SAME CHROME; page closed=True; context pages=0;
    #   browser connected=False contexts=0;
    #   and it said why: the page was CLOSED; the browser context was CLOSED;
    #   chrome pids at the start [55266, 55274, ...], now [the same eight]
    #
    # Chrome never moved -- same eight processes before and after -- so nothing
    # crashed and nothing was killed. Playwright was handed explicit close
    # events for the page AND the context. Something else's teardown closed
    # the context we had just joined, which is what this module's own comment
    # predicted: a pass holds the session through `hold_appstream`, and
    # closing it exits that pass's `sync_playwright` block, which closes the
    # context -- and the board lock frees when that PROCESS exits, while its
    # teardown is still in flight.
    #
    # A LOCK CANNOT FIX THAT, which is the lesson of the thirteen attempts
    # before it: the window is after the owner is gone. Giving the board its
    # own browser (release .7) removed the push from the picture and was
    # right, and it left the board's two passes sharing one.
    #
    # So a pass starts the board's browser fresh and owns it alone. A browser
    # with exactly one client cannot have another client's teardown close its
    # context. It costs one cold start per pass on a profile nobody looks at,
    # in the background ([[feedback_eco_runs_in_background]]), against a step
    # that has not completed on this box in three days.
    #
    # ONCE PER PROCESS, not once per step: a pass runs several steps and
    # `hold_appstream` already keeps one session across them, but a step
    # called on its own must not inherit a browser either.
    global _BOARD_CHROME_FRESH
    if not _BOARD_CHROME_FRESH:
        _BOARD_CHROME_FRESH = True
        try:
            n = BC.quit_it()
            if n:
                log("  closed the board's own Chrome (%d process(es)) so this "
                    "pass has it to itself" % n)
        except Exception as e:      # noqa: BLE001 -- connect launches one anyway
            log("  (could not close the board's old Chrome: %s)"
                % type(e).__name__)

    with sync_playwright() as p:
        # ATTACH, AND CHECK THE ATTACH SURVIVED ITSELF.
        #
        # The failure this step keeps hitting reports, at its very FIRST call:
        #
        #     page closed=True; context pages=0; browser connected=False
        #
        # `browser connected=False` is the whole CDP connection gone, not a
        # dead page -- so it is not the renderer, and it is not any of the
        # eleven things already ruled out, every one of which leaves the
        # browser connected.
        #
        # THERE IS PRIOR ART ON THIS EXACT MAC. `_trim_tabs` exists because on
        # 2026-11-30 `connect_over_cdp` there "hung 180s nine times -- 'ws
        # connected', then nothing -- and every crash quit Chrome". That is
        # this, one symptom further on: the socket is accepted and then drops.
        # The probes miss it because they attach once and ask immediately; a
        # step attaches and then works for minutes.
        #
        # So a dropped attach is RETRIED ONCE rather than failing the step.
        # Not a guess about why the socket drops -- a bounded answer to a
        # documented flakiness, and it says when it happens so the frequency
        # is visible instead of showing up as "the step is broken".
        browser = ctx = page = None
        for attempt in (1, 2):
            # A CONNECT THAT RAISES IS A DROPPED ATTACH TOO. The retry below
            # only ever covered a connection that came back dead; on
            # 2026-12-03 the thing that actually happens on this Mac turned
            # out to be
            #
            #     TimeoutError: BrowserType.connect_over_cdp: Timeout 180000ms
            #       - <ws connected> ws://127.0.0.1:9247/devtools/browser/...
            #
            # -- the websocket is accepted and then nothing answers, for three
            # minutes. That is VERBATIM the failure `_trim_tabs` was written
            # for ("hung 180s nine times -- 'ws connected', then nothing",
            # 2026-11-30, this same machine). Twelve explanations were tested
            # for this symptom and the answer was in our own docstring.
            try:
                browser, ctx, page = BC.connect(p, log=log)
            except Exception as e:      # noqa: BLE001
                if attempt == 1:
                    log("  attaching to the board's own Chrome did not "
                        "answer (%s) -- %s; trying once more"
                        % (type(e).__name__, _chrome_targets()))
                    continue
                raise RuntimeError(
                    "attaching to the board's own Chrome did not answer "
                    "twice in a row (%s). The port is open and the websocket "
                    "is accepted -- nothing replies on it. At that moment: "
                    "%s. Nothing was read."
                    % (type(e).__name__, _chrome_targets())) from None
            if page is None:
                raise RuntimeError(
                    "the board's own Chrome would not open, so "
                    "ApplicantStream was never read. Nothing was seeded.")
            # THE SAME FLAG PROBLEM AS `sessions.appstream_anywhere`.
            # `is_connected()` and `is_closed()` are local values, set when an
            # event arrives; a target that is already gone answers "connected,
            # not closed" until one does. So the attach is proved by asking
            # the page a trivial question, which is the only answer that comes
            # back FROM the browser.
            try:
                alive = bool(browser.is_connected()) and not page.is_closed()
                if alive:
                    try:
                        page.evaluate("1")
                    except AttributeError:
                        # NOT A PAGE WE CAN ASK ABOUT is not evidence of
                        # death -- same rule as `sessions.appstream_anywhere`.
                        pass
            except Exception:           # noqa: BLE001 -- unreadable is dead
                alive = False
            if alive:
                break
            if attempt == 1:
                log("  the attach to the board's own Chrome dropped as soon "
                    "as it was made -- connecting once more")
        else:
            raise RuntimeError(
                "the attach to the board's own Chrome dropped twice in a row "
                "as soon as it was made. Chrome is answering on its port; it "
                "is the CDP connection that will not hold. Nothing was "
                "read.")
        app = ApplicantStream(headless=True)
        app.page = page
        # WHY THE PAGE WENT, FROM THE PAGE ITSELF.
        #
        # Eleven explanations for `TargetClosedError` on this step have been
        # tested and eliminated: session sharing, a dead browser, a closed
        # tab, the scheduled pass racing, the push quitting Chrome, two
        # Playwright lifetimes, two sessions at once, the CDP attach,
        # `_connect`, `minimize`, and the new-tab handler. Every probe of that
        # browser succeeds, before and after.
        #
        # WHAT NONE OF THEM COVERS IS THE RENDERER CRASHING. A crashed tab is
        # exactly `TargetClosedError` on the next call, with Chrome itself
        # perfectly alive -- which is why a probe a minute later connects fine
        # and reads the same selector. And it fits what actually fails: the
        # Retention Report (seconds) is fine and the training-calendar walk
        # (10s + 15s of waiting per day, seven days, re-rendering a heavy
        # ColdFusion table each time) is not, in both the seed and the
        # no-shows walk. It also explains `pages[0]` being a different page
        # between probes.
        #
        # Playwright will say so if asked, so ask. A listener costs nothing
        # and turns a symptom into a cause -- and if it never fires, that
        # rules the twelfth explanation out as cheaply as the measurements
        # ruled out the other two.
        _gone: list = []
        try:
            _pids_at_start = sorted(BC.pids())
        except Exception:               # noqa: BLE001
            _pids_at_start = []
        try:
            page.on("crash", lambda _p: _gone.append("the page's renderer CRASHED"))
            page.on("close", lambda _p: _gone.append("the page was CLOSED"))
            ctx.on("close", lambda _c: _gone.append("the browser context was CLOSED"))
        except Exception:               # noqa: BLE001 -- older driver
            pass
        app._went_away = _gone
        try:
            page.set_default_timeout(DEFAULT_TIMEOUT_MS)
            page.set_default_navigation_timeout(NAV_TIMEOUT_MS)
        except Exception:               # noqa: BLE001 -- still runs without them
            pass
        # THE OFFICE SWITCHER IS THE PROOF, not a page that loaded. A logged-out
        # console answers every office select with a timeout, which reads as a
        # broken office instead of an expired login (applicantstream.session
        # checks the same thing, for the same reason).
        # SAY WHAT THE BROWSER WAS DOING WHEN IT WENT, not just that it went.
        # This check answered "Target page, context or browser has been closed"
        # five times on Raf's box while a probe showed Chrome alive with the
        # right page open, and every theory about WHO closed it -- the two
        # steps sharing a session, a dead browser, the scheduled pass racing
        # this one -- was wrong. A caller cannot tell a closed page from a
        # closed context from a closed browser, and the difference is the
        # whole diagnosis, so it is read off the objects at the moment it
        # fails rather than guessed afterwards.
        # CLOSED UNDER US IS A DROPPED ATTACH TOO, and the third shape of it.
        # The loop above catches a connect that hangs and one that comes back
        # dead; this is the one where `is_connected()` and `is_closed()` both
        # answer happily and the very next call finds the page and the context
        # gone.
        #
        # IT IS OUR OWN TEARDOWN, on the timing. A pass holds this session
        # through `hold_appstream`, and closing it exits the `sync_playwright`
        # block -- which closes the browser Playwright connected to, and that
        # browser IS Lucy's real Chrome. The lock frees the moment that
        # process exits, but its teardown is still in flight, so the next pass
        # attaches to a context being destroyed. Raf's box, 2026-12-03: the
        # scheduled pass had the Chrome nine minutes before this one, and the
        # page was CLOSED and the context was CLOSED.
        #
        # So the attach is simply made again, once. Thirteen explanations have
        # been offered for this symptom and this is the first that is about
        # our own shutdown rather than somebody else's browser.
        gone = None
        for read_try in (1, 2):
            try:
                gone = page.locator("#searchMC").count() == 0
                break
            except Exception as e:      # noqa: BLE001
                if read_try == 1:
                    log("  the page went while it was being read (%s) -- the "
                        "last pass's browser was probably still shutting "
                        "down; attaching again" % type(e).__name__)
                    try:
                        browser, ctx, page = BC.connect(p, log=log)
                    except Exception:   # noqa: BLE001 -- reported below
                        page = None
                    if page is not None:
                        app.page = page
                        continue
                state = []
                for what, obj in (("page", page), ("context", ctx),
                                  ("browser", browser)):
                    try:
                        if what == "page":
                            state.append("page closed=%s url=%s"
                                         % (obj.is_closed(), (obj.url or "")[:80]))
                        elif what == "context":
                            state.append("context pages=%d" % len(obj.pages))
                        else:
                            state.append("browser connected=%s contexts=%d"
                                         % (obj.is_connected(), len(obj.contexts)))
                    except Exception as e2:  # noqa: BLE001
                        state.append("%s unreadable (%s)" % (what, type(e2).__name__))
                if _gone:
                    state.append("and it said why: %s" % "; ".join(_gone))
                # CLOSED, NOT CRASHED -- so SOMETHING closed it. The one thing
                # that separates the candidates is whether Chrome is still the
                # same Chrome: `_quit_lucy_chrome(force=True)` on the push's hang
                # path bypasses the board lock, and a quit-and-relaunch shows up
                # here as different pids. Same pids means the browser lived
                # through it and only our context was taken, which points at a
                # Playwright teardown rather than at the process being killed.
                # THE VERDICT FIRST, and the pid lists after it. Written the
                # other way round the answer was the last thing in the sentence
                # and the step's 400-character cap cut it off mid-list -- a
                # measurement that reached the Hub with its conclusion removed.
                try:
                    now_pids = sorted(BC.pids())
                    state.insert(0, "SAME CHROME" if now_pids == _pids_at_start
                                 else "CHROME WAS RESTARTED")
                    state.append("chrome pids at the start %s, now %s"
                                 % (_pids_at_start, now_pids))
                except Exception:           # noqa: BLE001
                    pass
                raise RuntimeError(
                    "ApplicantStream went away mid-read (%s). At that moment: %s"
                    % (type(e).__name__, "; ".join(state))) from None
        if gone:
            # SIGN IN, DO NOT ASK SOMEBODY TO. This used to raise "Sign in
            # again with `python -m automations.icd_alerts.as_signin`" -- an
            # instruction to a human, which is the one thing
            # `resources/lucy-login-standard.md` says never to write: logging
            # in never needs a person, the Cloudflare box clears itself given
            # the 20-30s waits, and `resume_push.sign_in` already does it
            # unattended every push. Where the code and that doc disagree the
            # CODE is the stale one (Megan, 2026-09-03).
            #
            # It cost two steps a whole day. Raf's box, 2026-12-03: the seed
            # and the no-shows walk both answered "the session has gone" and
            # sat there, while the thing that fixes it runs on that same
            # machine, on that same browser, several times an hour.
            log("  this computer's ApplicantStream session has gone -- "
                "signing in again (nobody needs to do this by hand)")
            if not BC.sign_in(page, ctx, log=log):
                raise RuntimeError(
                    "this computer's ApplicantStream session has gone and "
                    "signing in again did not take. Nothing was read. The "
                    "login saved here is the office's own "
                    "(`lucy set_appstream_username`), and `as_signin` shows "
                    "the same attempt on screen if somebody wants to watch "
                    "it fail.")
            try:
                gone = page.locator("#searchMC").count() == 0
            except Exception as e:      # noqa: BLE001
                raise RuntimeError(
                    "signing ApplicantStream in again left the page "
                    "unusable (%s). Nothing was read." % type(e).__name__
                ) from None
            if gone:
                raise RuntimeError(
                    "signed ApplicantStream in again and the console STILL "
                    "came back without the office switcher, so no office "
                    "could be selected. Nothing was read -- this is the "
                    "console rendering without a token, which "
                    "`lucy-login-standard.md` ties to a misspelled user "
                    "name.")
        app._capture_token()
        _page_answers(app, "the end of appstream_here, before hand-over", log)
        yield app

# --- THE SEED, AND THE WALK THAT SAYS WHO DID NOT COME -----------------------
#
# Moved here from `icd_onboarding.run` on 2026-11-24. Both read
# ApplicantStream, both are the OFFICE's own sources -- their recruiting
# calendar, their Retention Report, their login -- and `run.py` cannot ship:
# its siblings reach OwnerVille's Hub session and gspread. `run.seed`,
# `run.seed_names` and `run.from_no_shows` are thin delegates now, so there is
# ONE of each body and not a Hub copy drifting from an office copy.
#
# THE SESSION IS `sessions.appstream_anywhere`, so the same body reads the warm
# console on a Lucy and the office's own Chrome on an office machine. The board
# writes already went through `fillers.seed_anywhere` / `apply_anywhere`, which
# is gspread on a Lucy and the relay on an office box -- so nothing in here
# knows or cares which machine it is.

def _chrome_targets() -> str:
    """What Chrome says it has open, BY TYPE, over plain HTTP.

    `connect_over_cdp` attaches to every TARGET, not just the tabs, and
    `_trim_tabs` only ever counted `type == "page"` -- so a browser with one
    tab and a pile of extension or service-worker targets looks tidy to it and
    still hangs the attach. Raf's Mac hangs with a single page open, which is
    exactly that shape.

    Read over HTTP on purpose: this runs when the CDP attach is the thing that
    failed, so it cannot be asked through the driver.
    """
    try:
        import json as _j
        import urllib.request as _ur
        from automations.icd_onboarding import board_chrome as BC
        with _ur.urlopen("http://127.0.0.1:%d/json/list" % BC.PORT,
                         timeout=5) as r:
            targets = _j.loads(r.read())
    except Exception as e:      # noqa: BLE001
        return "could not ask the port what it has open (%s)" % type(e).__name__
    counts: Dict[str, int] = {}
    for t in targets:
        counts[str(t.get("type") or "?")] = counts.get(
            str(t.get("type") or "?"), 0) + 1
    return "chrome targets: %s" % (", ".join(
        "%d %s" % (n, k) for k, n in sorted(counts.items())) or "none at all")


def _why_it_went(app, e: Exception) -> str:
    """What the page itself said, appended to whatever the caller caught.

    `appstream_here` registers crash/close listeners and hangs the result on
    the session (`_went_away`). The failures happen DOWN IN THE WALK, not in
    that function, so the sentence has to be picked up where the error is
    actually caught or it never reaches anybody.
    """
    said = list(getattr(app, "_went_away", None) or ())
    base = str(e).strip() or type(e).__name__
    if not said:
        return base
    return "%s -- and the page said why: %s" % (base, "; ".join(said))


def _appstream_id(office_key: str) -> str:
    from automations.office_admin import config as OC
    o = OC.office(office_key)
    return (o.appstream_id if o else "") or ""


def _appstream_ids(office_key: str) -> List[str]:
    """Every ApplicantStream account whose new starts onboard in this office.

    The office's own first, then any funnel that onboards here -- a new launch
    recruits on its own account and its people land in the host's OwnerVille
    (config.Office.extra_appstream_ids). ONLY THE SEED uses this; everything
    keyed to the office itself still uses `_appstream_id`.
    """
    from automations.office_admin import config as OC
    o = OC.office(office_key)
    if not o:
        return []
    ids = [str(o.appstream_id or "").strip()]
    for extra in (getattr(o, "extra_appstream_ids", ()) or ()):
        got = _id_and_label(extra)[0]
        if got and got not in ids:
            ids.append(got)
    return [i for i in ids if i]


def _id_and_label(entry) -> tuple:
    """An extra-funnel entry -> (id, label). Accepts a bare id or a pair."""
    if isinstance(entry, (tuple, list)):
        got = list(entry) + ["", ""]
        return str(got[0] or "").strip(), str(got[1] or "").strip()
    return str(entry or "").strip(), ""


def _funnel_labels(office_key: str) -> dict:
    """{account id: what to call it on the board}. The office's own account
    gets no label -- its people are the board's default, and a divider over
    everybody says nothing."""
    from automations.office_admin import config as OC
    o = OC.office(office_key)
    out = {}
    if not o:
        return out
    for extra in (getattr(o, "extra_appstream_ids", ()) or ()):
        got, label = _id_and_label(extra)
        if got:
            out[got] = label or got
    return out


def _person_key(person) -> str:
    """Who this row is, for de-duping across funnels: email if there is one,
    else the folded name. Email first because two funnels spell a name two
    ways far more often than they hold two addresses."""
    get = person.get if hasattr(person, "get") else (lambda k, d="": d)
    email = str(get("email", "") or "").strip().lower()
    if email:
        return email
    return _name_key(person)


def _name_key(person) -> str:
    """The folded name, as a SECOND way to recognise the same person.

    AN EMAIL CAN BE MISTYPED AND AN ADDRESS IS NOT AN IDENTITY. Carmen Lopez
    is on both of Raf's funnels as `Carmenlopezcr@icloud.co` and
    `carmenlopezcr@icloud.com` -- one letter apart -- so keying on the
    address alone made her two people and put her on the board twice, one
    row carrying eight finished steps and the other none (2026-11-20).

    Used as a fallback, never instead of the email: two different people
    genuinely sharing a name is rarer than a typo, but it is not impossible,
    so a name-only match is reported rather than taken quietly.
    """
    get = person.get if hasattr(person, "get") else (lambda k, d="": d)
    name = ("%s %s" % (get("first_name", "") or "",
                       get("last_name", "") or "")).strip()
    return B._fold(name) if name else ""


def seed(office_key: str, week_start: dt.date, *, dry_run: bool = True,
         log=print, names_only: bool = False) -> int:
    """Everybody SCHEDULED to start in the office that week, onto the board.

    Megan, 2026-11-15: *"we would want this extension to live off of the
    applicant stream for that current week that are scheduled to start ... when
    they're brought on board, even though they're brought on board Monday, they
    could have a 2 week out start date. So we want to actually see the new
    starts on our onboarding list because those are the ones that are actually
    starting in the office that week that we're going to be onboarded."*

    So the WEEK A ROW LANDS ON IS THE WEEK THEY START, never the week they were
    brought on board, and the row is there before Monday rather than appearing
    the morning they walk in.

    TWO READS, ONE SESSION. The scheduled row makes the rows; the showed-up row
    then ticks `Showed Up` on them. Opening the session is the slow part, so the
    second read is two more page loads rather than another job.

    names_only=True IS THE 15-MINUTE PASS (`seed_names`, step 7). It does the
    first read and nothing else. Measured on Raf's two funnels 2026-11-22: the
    whole step took 7m01s, and the Showed Up half is where it goes -- the
    scheduled row is 2 page loads per account, the showed-up row 2 more, and
    the training calendar walk SEVEN, which this function's own comment below
    already prices. 22 page loads for two funnels, 18 of them about a column
    that changes when somebody ticks a radio once a day.

    So the two halves get the clocks they deserve. A NAME is urgent: until the
    row is there the office cannot see the person at all, which is why Megan
    asked for 15 minutes on 2026-11-22. Showed Up is not, and it stays on the
    hourly run, where nothing about it got slower.
    """
    from automations.icd_onboarding import sessions as SES
    from automations.office_admin import fdot

    from automations.office_admin import retention

    accounts = _appstream_ids(office_key)
    if not accounts:
        log("  seed: %s has no ApplicantStream id" % office_key)
        return 0
    if len(accounts) > 1:
        log("  seed: %d funnels onboard here -- %s"
            % (len(accounts), ", ".join(accounts)))
    people: List[dict] = []
    showed = None
    seen = set()
    by_name: Dict[str, str] = {}
    labels = _funnel_labels(office_key)
    # FUNNELS THIS LOGIN CANNOT OPEN. Kept rather than raised, because one
    # funnel must never cost the next -- `sessions` says so in those words
    # and the seed was the one place that did not honour it. On 2026-12-07
    # Raf's board was pointed at 11280 + 24226 and 24226 is not in the
    # picker of the login on his box: `select_office` raised, the exception
    # left the loop, and `people` -- which accumulates across funnels and is
    # written only after it -- went out of scope with 11280's whole roster
    # still in it. Every pass failed and the board gained nobody, from a
    # funnel that was never readable in the first place.
    #
    # SAFE TO SKIP, and only because of what the seed does NOT do: it adds
    # rows and never takes one away, so a funnel left unread means people
    # not added yet, never people wrongly removed. It is still said out loud
    # on every pass and carried into the step's own report -- an unreadable
    # funnel is not an empty one ([[feedback_empty_means_proven_zero]]).
    unreadable: Dict[str, str] = {}
    # WHICHEVER APPLICANTSTREAM THIS MACHINE HAS (`sessions`). On a Lucy that
    # is the warm console everybody shares; on the office's own computer it is
    # the Chrome `resume_push` already signs in, with THEIR login -- which is
    # the whole point of the seed running there (Megan, 2026-11-23: "I want to
    # move it to the ECO machines once it's all built out").
    with SES.appstream_anywhere(office_key, log=log) as app:
        # FROM INSIDE THE STEP, which is the one place that has never asked.
        # Everything up to and including the hand-over answers; this is the
        # first statement on the other side of the `with`.
        _page_answers(app, "the seed, first statement inside the with", log)
        for n_acct, account in enumerate(accounts, start=1):
            # PER ACCOUNT, because .16 ruled out everything before the loop.
            # The same page object answered this exact locator count from
            # inside the step, as the first statement -- so the page is fine
            # when the loop STARTS. Raf's office onboards through TWO funnels,
            # the probe ran once, and the failure is on `select_office`: the
            # first account's own work is the only thing left that can be
            # taking the page out from under the second.
            # AND IF IT HAS GONE, OPEN ANOTHER ONE. The first funnel's work
            # ends with this page explicitly closed -- page CLOSED, context
            # CLOSED, Chrome still alive, this pass the browser's only client
            # (measured on Raf's box, releases .17-.19). Who closes it is
            # still open; the second funnel does not have to wait for that
            # answer. Reopening is a thing `sessions` already does well, and
            # it costs one cold start on a profile nobody looks at against a
            # funnel that has never been seeded on this box.
            if not _page_answers(app, "the seed, before select_office on "
                                 "funnel %s (%d of %d)"
                                 % (account, n_acct, len(accounts)), log,
                                 unknown=False):
                log("  opening a fresh ApplicantStream for funnel %s -- the "
                    "last one was closed under us" % account)
                app = SES.revive_appstream(office_key, log=log)
            # ACCESS, NOT A HICCUP. `OfficeNotAvailable` means the picker
            # ANSWERED and holds no row for this id, so it will never come
            # right by waiting or retrying -- the login has to be given the
            # funnel. Anything else still raises: a picker that never
            # responded is transient and the caller's retry is the cure.
            try:
                app.select_office(account)
            except Exception as e:      # noqa: BLE001 -- re-raised below
                if type(e).__name__ != "OfficeNotAvailable":
                    raise
                unreadable[account] = str(e)
                log("  seed: funnel %s is NOT in this login's office picker "
                    "-- skipped, and nobody from it is on the board. The "
                    "login on this machine has to be given access to %s; "
                    "waiting will not fix it. The other funnel(s) still "
                    "seed." % (account, account))
                continue
            # WHO IS DUE IN. The Retention Report answers this in TWO page
            # loads where the calendar walk takes seven (Megan, 2026-11-09:
            # "you should just look at the retention details report and not
            # walk the calendar as this would be faster").
            #
            # NO FALLBACK HERE, on purpose. The calendar walk answers who
            # SHOWED UP, which is a different question -- standing in for this
            # one it would quietly seed a different set of people, and a week
            # that could not be read must never be seeded from the nearest
            # thing to hand ([[feedback_empty_means_proven_zero]]).
            mine = retention.read_scheduled_week(app, account, week_start,
                                                 log=log)
            # ONE PERSON, ONE ROW. Two funnels can hold the same candidate --
            # a rep re-entered on the new launch's account is still one new
            # start -- and seeding them twice puts two rows on the board for
            # one human, which every later tick then has to choose between.
            label = labels.get(account, "")
            for person in (mine or []):
                key = _person_key(person)
                nkey = _name_key(person)
                # A name we already hold under a DIFFERENT address is the
                # typo case: same person, one row. Said out loud, because
                # the alternative reading -- two people of one name -- is
                # rare but real, and this is the line that would be wrong.
                if key and key not in seen and nkey and nkey in by_name:
                    log("    %s: already here as %s — treating the two "
                        "addresses as one person" % (nkey, by_name[nkey]))
                    key = by_name[nkey]
                if key and key in seen:
                    # ALREADY HELD FROM ANOTHER FUNNEL -- keep the LABELLED
                    # one. The office's own account is read first and carries
                    # no label, so first-wins quietly threw away the only copy
                    # that said where the person came from: Aalya Vasquez and
                    # Zachary Murphy are on 11280 AND 23965, landed as Raf's,
                    # and ended up on the board with a blank Funnel
                    # (2026-11-20). A funnel that names itself beats one that
                    # does not; two that both name themselves keep the first,
                    # because then it is a real ambiguity and not a default.
                    if label:
                        for held in people:
                            if _person_key(held) == key and not str(
                                    held.get(B.FUNNEL) or "").strip():
                                try:
                                    held[B.FUNNEL] = label
                                except TypeError:
                                    pass
                                break
                    continue
                if key:
                    seen.add(key)
                if nkey:
                    by_name.setdefault(nkey, key)
                # WHICH FUNNEL THIS ROW CAME FROM. The board draws a labelled
                # divider per funnel because they all land in ONE OwnerVille
                # and a leader reading the week has no other way to tell whose
                # new start is whose (Megan 2026-11-20). Blank for the
                # office's own account: its people are the default and a
                # divider over everybody says nothing.
                if label:
                    try:
                        person[B.FUNNEL] = label
                    except TypeError:       # not a dict -- leave it alone
                        pass
                people.append(person)
            if len(accounts) > 1:
                log("    %s: %d scheduled" % (account, len(mine or [])))

            # AND WHO TURNED UP, of those. Read in the same session; the walk
            # IS the fallback for this one, because it answers exactly this.
            #
            # Not on the 15-minute pass: see names_only in the docstring. The
            # rows still land; nothing here adds a row, it only ticks one.
            if names_only:
                continue
            try:
                got = retention.read_week(app, account, week_start, log=log)
            except Exception as e:  # noqa: BLE001 — fall back, never give up
                log("  showed-up row unavailable (%s: %s) — walking the "
                    "calendar" % (type(e).__name__, str(e)[:120]))
                try:
                    got = fdot.read_week(app, account, week_start, log=log)
                except Exception as e2:  # noqa: BLE001 — the seed still stands
                    log("  (nobody could be ticked as shown up on %s: %s — "
                        "the rows ARE on the board)"
                        % (account, type(e2).__name__))
                    got = None
            # None means "could not read", which is NOT the same as "nobody
            # showed" -- so it must never wipe what another funnel answered.
            if got is not None:
                showed = list(showed or []) + list(got)

            # AND THE TRAINING CALENDAR, as well as the Retention row rather
            # than instead of it (Megan 2026-11-21: "we can mark this yes if
            # they show up to day one on the applicant stream calendar").
            #
            # IT ALSO CARRIES THE ONE THING THE SCHEDULED ROW CANNOT: which
            # DAY each person starts. The Retention Report's date column is
            # the apply timestamp, so every seeded row fell back to the
            # week's Sunday -- all 31 on Raf's OBCL 11.23 read Start = 11/22
            # (2026-11-22). Blue Ink goes two days before each person's own
            # start and the welcome email names their day in words, so that
            # placeholder mails a real person the wrong date. `week_rows`
            # returns both answers off this same walk rather than a second
            # one.
            # The two disagree: on the week of 11/16 the calendar had Jaime
            # Molina and Carmen Lopez showing up and the board had their
            # Showed Up empty, so the extension said "not in yet" about two
            # people who were in. A union, because each only ever ADDS a name
            # and ticking is on-only anyway.
            #
            # It costs seven page loads per account against the Retention
            # row's two. Worth it for the one column somebody reads to decide
            # whether a person is actually here.
            # A PAGE THAT DIES MID-FUNNEL COSTS THE WHOLE CALENDAR READ,
            # and the recovery was only at the funnel boundary. Raf's box,
            # 2026-12-07: the Retention row for funnel 11280 read fine, the
            # page went between it and the calendar, and the walk came back
            # "unreadable (TargetClosedError)" -- so all 68 of that funnel's
            # people kept the week's Sunday as their Start. The next funnel
            # noticed and revived; the funnel it happened to never retried.
            #
            # SAME RECOVERY, ONE STATEMENT EARLIER. `_page_answers` plus
            # `revive_appstream` is what the boundary already does, and a
            # fresh session is on no funnel, so the office is selected again
            # before the walk.
            if not _page_answers(app, "the seed, before the training calendar "
                                 "on funnel %s" % account, log,
                                 unknown=False):
                log("  opening a fresh ApplicantStream for funnel %s -- the "
                    "last one was closed before the training calendar"
                    % account)
                app = SES.revive_appstream(office_key, log=log)
                app.select_office(account)
            try:
                try:
                    turned_up, first_day = fdot.week_rows(app, account,
                                                          week_start, log=log)
                except Exception:       # noqa: BLE001 -- see just below
                    # ONE RETRY, AND ONLY WHERE THE PAGE IS WHAT BROKE. A
                    # walk that failed on its own terms (a missing day, a
                    # changed table) fails again on a fresh page, so retrying
                    # it would cost seven more page loads for the same
                    # answer. A closed page is the one cause a new session
                    # fixes, and `_page_answers` is how that is told apart.
                    if _page_answers(app, "the training calendar on funnel %s"
                                     % account, log, unknown=False):
                        raise
                    log("  the page went during the training calendar on "
                        "funnel %s -- opening a fresh one and reading it "
                        "again" % account)
                    app = SES.revive_appstream(office_key, log=log)
                    app.select_office(account)
                    turned_up, first_day = fdot.week_rows(app, account,
                                                          week_start, log=log)
                showed = list(showed or []) + list(turned_up)
                # The calendar's day beats the week's Sunday, and ONLY the
                # Sunday: a day the scheduled row did read is a real answer
                # off the page we asked, so it is left alone.
                fixed = 0
                for person in people:
                    if person.get("started"):
                        continue
                    name = ("%s %s" % (person.get("first_name", ""),
                                       person.get("last_name", ""))).strip()
                    day = first_day.get(" ".join(name.lower().split()))
                    if day:
                        person["started"] = day
                        fixed += 1
                if fixed:
                    log("    %d start day(s) off the training calendar"
                        % fixed)
                # AND WHICH SITTING, off the same walk. Campaign, Classroom
                # and Location all hang off this one value through the
                # office's own orientation table, and a blank Campaign gives
                # a Spectrum rep the AT&T ten -- so his seven Charter boxes
                # are never asked, not merely asked late.
                timed = 0
                try:
                    sched = fdot.times_for_week()
                except Exception:       # noqa: BLE001 -- older copy
                    sched = {}
                for person in people:
                    if str(person.get("start_time") or "").strip():
                        continue
                    name = ("%s %s" % (person.get("first_name", ""),
                                       person.get("last_name", ""))).strip()
                    t = sched.get(" ".join(name.lower().split()))
                    if t:
                        person["start_time"] = t
                        timed += 1
                if timed:
                    log("    %d scheduled time(s) off the training calendar"
                        % timed)
                # AND ONTO THE PEOPLE ALREADY ON THE BOARD. `people` is only
                # what this seed is ADDING, so without this the sitting lands
                # for next week's intake and never for the 81 rows already
                # there -- a board that can only ever be right going
                # forwards. Write-once, so a value somebody typed wins.
                if sched:
                    try:
                        from automations.icd_onboarding import orientation as _O
                        _O.backfill(office_key, week_start, sched,
                                    dry_run=dry_run, log=log)
                    except Exception as e:      # noqa: BLE001 -- never fail
                        log("  could not backfill the sitting onto the rows "
                            "already on the board (%s: %s) -- the seed's own "
                            "rows still carry it"
                            % (type(e).__name__, str(e)[:160]))
            except Exception as e:                          # noqa: BLE001
                # THE MESSAGE, NOT JUST THE CLASS. This printed
                # "unreadable (Error)" on both of Raf's funnels -- `Error` is
                # patchright's base class, so the line said a browser call
                # failed and threw away which one and why. The fallback is
                # sound and the people still land on the board, which is
                # exactly why nobody would notice this read never works.
                log("  calendar for %s unreadable (%s: %s) -- the Retention "
                    "row stands alone for this funnel, so its people keep "
                    "the week's Sunday as their Start"
                    % (account, type(e).__name__,
                       " ".join(_why_it_went(app, e).split())[:260]
                       or "no message"))
    # EVERY FUNNEL UNREADABLE IS A FAILED READ, not a week with nobody on
    # it. Skipping one funnel is safe because the others still answer; when
    # none of them did, there is no answer at all, and seeding from that
    # would say "nobody is due in" about a week nobody could look at
    # ([[feedback_empty_means_proven_zero]]).
    if unreadable and len(unreadable) == len(accounts):
        raise RuntimeError(
            "none of %s's funnels could be opened -- %s. The login on this "
            "machine has no access to any of them, so nothing was read and "
            "nothing was seeded. This is an access gap, not a hiccup: "
            "waiting will not fix it."
            % (office_key, "; ".join("%s (%s)" % (a, w.split(" -- ")[0])
                                     for a, w in sorted(unreadable.items()))))
    if unreadable:
        note("seed", "funnel(s) %s are not in this login's office picker, so "
                     "nobody from them is on the board -- the other %d "
                     "seeded normally. The login needs access; waiting will "
                     "not fix it."
                     % (", ".join(sorted(unreadable)),
                        len(accounts) - len(unreadable)))
    got = F.seed_anywhere(office_key, week_start, people,
                          dry_run=dry_run, log=log)
    if not names_only:
        _tick_showed_up(office_key, week_start, showed, dry_run=dry_run, log=log)
    # A step this office does not do is not an outstanding step. Marked at
    # seed time so the office never reads as behind on work that does not
    # exist (Megan, 2026-11-09: "if they don't then they can't enroll in apex
    # and so we would skip that part").
    from automations.icd_onboarding import office_steps as OS
    OS.mark_not_applicable(office_key, week_start, dry_run=dry_run, log=log)
    # NO GENDER SUGGESTION ANY MORE (Megan, 2026-11-24: "gender now is just
    # assumed based on name and does not belong on the OBCL. It'll only come
    # into play on the Apex fill"). The guess still happens -- at the moment it
    # is typed into Apex, where a person is sitting there and can correct it --
    # so `gender_suggest` is still the one guesser, just called from there
    # rather than written onto a column the office had to check.
    return len(got.get("add") or [])


def seed_names(office_key: str, week_start: dt.date, *, dry_run: bool = True,
               log=print) -> int:
    """STEP 7, on its own 15-minute clock: the names, and nothing else.

    "Their name appears on the OBCL extension" is the step the office actually
    waits on -- until the row is there the person does not exist to them --
    and Megan asked for it every 15 minutes rather than hourly (2026-11-22):
    somebody brought on board at 2:05 should be on the extension at 2:15.

    It is the same seed with the Showed Up half left off, NOT a second reader
    of the same thing. One function, one set of de-duplication rules, one
    place where a funnel label is decided; a copy of this that drifted would
    put a second row on the board for one person, which is the mistake the
    rules in `seed` exist to prevent.

    What it still does, because both are Sheets-only and belong with a row the
    moment it appears: marks the steps this office does not do, and suggests a
    gender on the new rows. What it does not do is read whether anybody turned
    up -- 18 of the 22 page loads, and an answer that changes when a recruiter
    ticks a radio, so it stays on the hourly run.

    Its LaunchAgent is com.alphalete.icd-onboarding-seed (:00, :15, :45).
    """
    return seed(office_key, week_start, dry_run=dry_run, log=log,
                names_only=True)


def from_no_shows(office_key: str, week_start: dt.date, *,
                  dry_run: bool = True, log=print) -> int:
    """Who ApplicantStream says did NOT turn up, onto `Showed Up`.

    Megan, 2026-11-16, asked what should stop a send off this board: *"1 would
    be if they are marked no show in app stream"*.

    AN EXPLICIT NO, NEVER AN ABSENCE. The training calendar's Show Up control
    is a radio; a recruiter checking No is a person stating they did not come.
    Nothing checked means nobody has said yet, and that is left alone -- the
    board has never marked anybody off for a blank and must not start.

    A YES ANYWHERE IN THE WEEK WINS. Somebody rescheduled is on the calendar
    twice, so a later Yes beats an earlier No: the Tuesday walk-in. The column
    advances (blank -> No Show -> a date) rather than ticking, so a date
    written later replaces a No Show and never the other way round.

    WHY IT IS ITS OWN STEP and not part of the seed: this is the SEVEN-page
    calendar walk, which the seed deliberately stopped doing when the two-page
    Retention Report turned out to answer the seed's question (Megan,
    2026-11-09). Running it hourly would put that cost back. Whether the
    Retention Report also carries a no-show row -- which would make this cheap
    enough for the hourly run -- is a question for somebody with an
    ApplicantStream session in front of them; the row labels this reads are
    the calendar's, which are known.
    """
    from automations.icd_onboarding import sessions as SES
    from automations.office_admin import fdot

    account = _appstream_id(office_key)
    if not account:
        log("  no_shows: %s has no ApplicantStream id" % office_key)
        return 0
    with SES.appstream_anywhere(office_key, log=log) as app:
        try:
            app.select_office(account)
            people = fdot.no_shows_week(app, account, week_start, log=log)
        except Exception as e:      # noqa: BLE001 -- re-raised with the reason
            raise RuntimeError(_why_it_went(app, e)) from None
    if not people:
        log("  no_shows: nobody was marked No this week")
        return 0
    verdicts = {}
    for p in people:
        name = ("%s %s" % (p.get("first_name") or "",
                           p.get("last_name") or "")).strip()
        if name:
            verdicts[name] = {B.SHOWED_UP: B.NO_SHOW}
    wrote = F.apply_anywhere(office_key, week_start, "appstream", verdicts,
                             dry_run=dry_run, log=log)

    # AND INTO THE REMOVED SECTION, with the reason filled in for them (Megan,
    # 2026-11-24: "if they're checked no, it'll still appear on the OBCL, but
    # it'll be in the show removal section, and then it should just say no show
    # to first day").
    #
    # THE ROW STAYS ON THE BOARD. The removed section is part of it; this is
    # where the row goes, not something that happens to it. The office could
    # already click somebody in there and pick a reason by hand -- all that is
    # new is that a No they have already ticked in ApplicantStream does it, so
    # nobody enters the same fact twice.
    #
    # EVERY NAME, EVERY PASS, on purpose: both the relay and the gspread twin
    # leave a row that is already removed alone, so this writes nothing the
    # second night and cannot pile stamps up on one row.
    try:
        F.mark_removed_anywhere(office_key, week_start, list(verdicts),
                                reason=B.NO_SHOW_REASON, dry_run=dry_run,
                                log=log)
    except Exception as e:      # noqa: BLE001 -- the column still matters more
        # The Showed Up answer is the load-bearing half and it is already
        # written. A removal that could not be made is said out loud rather
        # than losing the pass that recorded who did not come.
        log("  (could not mark the no-shows removed: %s: %s)"
            % (type(e).__name__, str(e)[:140]))
    return wrote


def _tick_showed_up(office_key: str, week_start: dt.date, showed,
                    *, dry_run: bool, log=print) -> int:
    """Tick `Showed Up` for the scheduled people who turned up.

    ON ONLY, like every other tick: an absence is not a tick off and is never
    a removal -- somebody missing on Monday may walk in on the Tuesday. An
    unread showed-up row ticks nobody rather than emptying the column.

    AND THE TUESDAY WALK-IN IS PUT BACK. Since 2026-11-24 a No ticked in
    ApplicantStream also lands the row in the board's removed section, so this
    is the pass that has to undo it: somebody who turns up after being marked
    absent is exactly the case the board exists to survive, and a removal left
    standing would keep them out of every step below it. The date already
    outranks No Show in the column (`showed_up_rank`); this makes the removed
    section agree with the column instead of contradicting it.

    ONLY A REMOVAL THE MACHINE MADE IS LIFTED. A person who clicked somebody
    off and typed their own reason has decided something this does not know
    about, and a walk-in does not undo it ([[feedback_dont_touch_user_data]]).

    Never fails the seed: the rows are already on the board, and a column that
    did not tick is a visible gap in the right place.
    """
    if showed is None:
        return 0
    from automations.icd_onboarding import board as BB
    verdicts = {}
    for p in showed:
        name = ("%s %s" % (p.get("first_name") or "",
                           p.get("last_name") or "")).strip()
        if name:
            verdicts[name] = {BB.SHOWED_UP: True}
    if not verdicts:
        log("  showed up: nobody yet this week")
        return 0
    try:
        wrote = F.apply_anywhere(office_key, week_start, "appstream",
                                 verdicts, dry_run=dry_run, log=log)
    except Exception as e:      # noqa: BLE001
        log("  (Showed Up was not ticked: %s: %s)"
            % (type(e).__name__, str(e)[:120]))
        return 0
    try:
        back = _walked_in_after_a_no_show(office_key, week_start,
                                          list(verdicts), log=log)
        if back:
            log("  %d turned up after being marked a no show -- putting them "
                "back on the board" % len(back))
            F.mark_removed_anywhere(office_key, week_start, back, restore=True,
                                    dry_run=dry_run, log=log)
    except Exception as e:      # noqa: BLE001 -- the tick is the load-bearing half
        log("  (could not put a walk-in back: %s: %s)"
            % (type(e).__name__, str(e)[:140]))
    return wrote


def _walked_in_after_a_no_show(office_key: str, week_start: dt.date,
                               turned_up: Sequence[str], log=print) -> List[str]:
    """Of the people who turned up, which are sitting in the removed section
    for OUR no-show reason?

    Read off the board rather than assumed, because the answer has to be both
    halves: they are removed AND the reason is the one the machine writes. A
    person's own reason is left exactly where it is.
    """
    want = {B._fold(n) for n in turned_up}
    out = []
    for r in F.rows_anywhere(office_key, week_start, log=log):
        who = "%s %s" % (r.get("Name", ""), r.get("Last Name", ""))
        if B._fold(who) not in want:
            continue
        if not str(r.get(B.TERMINATED_AT) or "").strip():
            continue
        if str(r.get(B.REMOVED_WHY) or "").strip() != B.NO_SHOW_REASON:
            continue
        out.append(who.strip())
    return out


# --- THE FIVE OWNERVILLE COLUMNS ---------------------------------------------
#
# Moved here from `icd_onboarding.run` on 2026-11-24. One read of OwnerVille's
# View Progress answers five boxes at once, and it is the office's OWN
# OwnerVille -- their login, their campaign, their roster. The session comes
# from `sessions.session_anywhere`, so this same body reads the Hub's
# one-per-box session on a Lucy and the office's own on an office machine,
# where nothing queues behind another office.
#
# `run.from_ownerville` is a delegate now. One body, as with the seed.

def _ov_program(office_key: str) -> str:
    """This office's OwnerVille campaign: the config dict, else its own answer.

    `office_admin.config.OFFICES` is hand-written and held two offices, so
    until 2026-12-09 this returned "" for everybody else and their OwnerVille
    pass skipped -- right, but unanswerable. The enrolment form now asks it as
    a dropdown (Megan: "program should be a dropdown just like the eco
    enrollment form") and the answer lands on the Office Settings tab.

    THE DICT STILL WINS where it has an entry: Alphalete's own campaign is
    there, and an office somebody has deliberately pinned in code should not
    be overridden by a form. "" still means nobody has said, and the pass
    still skips rather than guessing.
    """
    from automations.office_admin import config as OC
    o = OC.office(office_key)
    said = (getattr(o, "ov_program", "") if o else "") or ""
    if said.strip():
        return said
    try:
        from automations.icd_onboarding import office_steps as OS
        return (OS.ov_program(office_key) or "").strip()
    except Exception:          # noqa: BLE001 -- a sheet we cannot read is not
        return ""              # an answer; the caller skips and says so


def _board_names(office_key: str, week_start: dt.date,
                 columns: Sequence[str] = ()) -> List[str]:
    """Who on this week's board is still worth looking up.

    Not everybody: the search is one request per person against a slow server
    (~23s each, measured), so asking about people who cannot gain anything is
    how a run spends its whole budget and still leaves somebody out.

    Left out:
      * anybody MARKED OFF — they are never ticked, so an answer about them is
        thrown away;
      * anybody who already has every column this source fills — there is
        nothing left to learn, and each run then has fewer to ask about than
        the last.
    """
    def _done(r, c):
        said = str(r.get(c) or "").strip()
        if not said:
            return False
        return B.status_settled(said, c) if c in B.STATUS_STEPS else True

    out = []
    for r in F.rows_anywhere(office_key, week_start):
        if not (r.get("Name") or r.get("Last Name")):
            continue
        if str(r.get(B.TERMINATED_AT) or "").strip():
            continue
        if columns and all(_done(r, c) for c in columns):
            continue
        out.append(("%s %s" % (r.get("Name", ""), r.get("Last Name", ""))).strip())
    return out


def _pair_ov(wanted, reps, *, log=None):
    """{board name: OwnerVille's name} for everyone pinned to exactly one row.

    THE BOARD'S SPELLING IS THE KEY, because that is what the write pairs on:
    `fillers.plan` looks a verdict up by the folded board name, so a verdict
    filed under OwnerVille's spelling is dropped at the write even when the
    read found the person. Keying this by `wanted` makes the two ends agree.

    IT USED TO BE AN EXACT FOLD both here and after the search -- a name was
    "not in the roster" unless it folded character for character onto an
    OwnerVille row. That is the matcher `lookup_person` was written to get
    away from; its own docstring says every row it sees is kept "so a name
    spelled differently in OwnerVille can still be matched by namematch", and
    nothing on this path ever called namematch. So the search could find
    somebody and the answer still be thrown away one line later. A middle
    initial was enough: "Justin A Garcia" folds to justinagarcia and
    OwnerVille's row to justingarcia.

    `namematch` is the same judge `obcl_ov_sweep.run.match` uses against this
    same table -- the path whose Charter boxes were all TRUE for the 14 this
    one reported missing (2026-12-06). Exact normalised name first, then its
    strict rule (surname plus the first four letters of the first name), then
    a unique near-miss. It REFUSES on ambiguity rather than guessing, which is
    the right default when the cost of being wrong is one person's tick
    landing on another person's row.

    TWO BOARD ROWS CLAIMING ONE OWNERVILLE ROW IS A REFUSAL TOO, and both go.
    Whichever of them is the real match, the other one is wrong, and a wrong
    tick here attests somebody else's background check.
    """
    from automations.digi_docs import namematch

    options = list(reps)
    by_norm = {}
    for o in options:
        by_norm.setdefault(namematch.norm(o), o)
    out = {}
    for n in wanted:
        hit = by_norm.get(namematch.norm(n)) or namematch.resolve(n, options)[0]
        if hit:
            out[n] = hit
    taken = {}
    for board_name, ov_name in out.items():
        taken.setdefault(ov_name, []).append(board_name)
    for ov_name, claimants in sorted(taken.items()):
        if len(claimants) > 1:
            for c in claimants:
                out.pop(c, None)
            if log:
                log("    %s: %s both match this one OwnerVille row -- "
                    "neither ticked; settle the spelling on the board"
                    % (ov_name, " and ".join(sorted(claimants))))

    # A REFUSAL THAT IS NEARLY A MATCH IS NOT EVIDENCE OF ABSENCE, and it is
    # the one kind a person can settle in a few seconds. Somebody who shares a
    # surname with exactly one person on the roster, and whose first name is
    # merely too far from theirs to pair, is almost certainly that person under
    # a name namematch is RIGHT to refuse: nicknames are unguessable from the
    # letters ("Katie Harvey" on Raf's board, "Katelin Harvey" in OwnerVille,
    # 2026-12-06), and a ratio loose enough to catch them also pairs people who
    # are not each other.
    #
    # So it is not guessed -- it is NAMED. Without this line she is one of a
    # dozen "did not match" names and reads as somebody nobody enrolled. The
    # ICD Aliases sheet is not the route: that list is ICDs, never applicants
    # ([[feedback_alias_list]]), so the fix is the spelling on the board.
    if log:
        for n in wanted:
            if n in out:
                continue
            first, last = namematch.parts(n)
            if not last:
                continue
            mates = [o for o in options if namematch.parts(o)[1] == last]
            if len(mates) == 1:
                log("    %s: not paired, but %s is the only %s on the roster "
                    "-- check the first name, it is probably the same person"
                    % (n, mates[0], last.title()))
    return out


def from_ownerville(office_key: str, week_start: dt.date, *,
                    dry_run: bool = True, log=print,
                    budget_s: Optional[float] = None) -> int:
    """Five columns off one View Progress read.

    IT USED TO ONLY GIVE PAGE ONE. The table was read as rendered, which
    served a couple of dozen rows out of a hundred-odd, so the people on the
    later pages came back unread — on Raf's office that was 24 of 127, and
    only 3 of the week's 29 got their five columns. Unread is never "not
    done", so nothing was wrongly ticked; they simply never got an answer.
    The answer then was to ask the server's own search about each missing
    person, one at a time.

    Since 2026-11-21 read_table reads the request that fills the table, so one
    call returns the WHOLE roster and `complete` says so.

    WHETHER A SEARCH CAN FIND SOMEBODY A COMPLETE READ MISSED IS UNSETTLED,
    and this module used to answer it with a flat no -- the search ran only
    when the read fell short. Two measurements disagree:

      * the week of 11/15 here: 22 of 39 missing, 7 searched over 203s, 22
        still missing afterwards -- searching found nobody
      * `ov_table.lookup_person`: 15 of 15 found by probing the surname, a
        four-letter prefix and the first name, where a bulk search found none
        (2026-09-21), and its docstring is explicit that it is for "a name
        spelled differently in OwnerVille"

    They are not actually in conflict about the PAGE, only about the NAME. A
    complete read holds every row the table has; what it does not hold is a
    guarantee that a name we carry folds to one of those rows -- the bulk read
    pairs on an exact folded name, the search probes substrings. So a miss on
    a complete read means "did not match", which is either "not enrolled" or
    "enrolled under a different spelling", and the two look identical here.

    Since 2026-12-06 the search therefore runs either way, under the same
    budget and cooldown, so the distinction is MEASURED rather than assumed.
    The case that forced it: 14 of Raf's 31 Spectrum reps for the week of
    11/29 were reported "not in the Charter roster" without one of them being
    looked up, while the OBCL chart -- whose Charter boxes are written from
    that same table -- had all seven of their boxes TRUE. If they really are
    not enrolled the search finds nothing and the answer is unchanged.

    AND RUNNING THE SEARCH WAS ONLY HALF OF IT. The pairing either side of it
    was an exact fold, so a search could FIND somebody and the answer still be
    thrown away one line later -- and a verdict that survived was filed under
    OwnerVille's spelling, which `fillers.plan` then failed to pair to a board
    row for the same reason. `_pair_ov` now does both ends through `namematch`,
    the judge `obcl_ov_sweep.run.match` already uses against this same table,
    and keys every verdict by the BOARD's spelling. A middle initial was
    enough to lose somebody: "Justin A Garcia" folds to justinagarcia and
    OwnerVille's row to justingarcia.
    """
    import time

    from automations.icd_onboarding import sessions as OVA
    from automations.icd_onboarding import ov_misses as OVM
    from automations.obcl_ov_sweep import config as OVC
    from automations.obcl_ov_sweep import ov_table
    # `config`, NOT `run`: the path moved there on 2026-11-24 precisely so
    # that wanting it does not import the sweep and gspread with it -- which
    # an office machine has neither of. The shipped-closure test caught this
    # line on the first pass.
    from automations.obcl_ov_sweep.config import PROFILE_DIR

    programme = _ov_program(office_key)
    if not programme:
        # A guess here reads an empty table, which looks exactly like nobody
        # having done anything ([[reference_campaign_picks_the_workbook]]).
        log("  ownerville: %s has no ov_program set — skipped rather than "
            "guessing at Alphalete's" % office_key)
        return 0

    def _pass(prog: str, wanted: List[str], charter: bool) -> Dict[str, Dict]:
        """One programme's roster, read once: {name: {board column: verdict}}.

        CALLED TWICE SINCE 2026-12-05, once per campaign, because a Spectrum
        rep's answers are on CHARTER's View Progress and nowhere on AT&T's.
        Reading them off RES-AT&T was not a near miss: Digi Docs adds Charter
        reps to that programme too, so they are FOUND there, with AT&T's
        quizzes and UID request that they will never do -- which read as a rep
        who is behind rather than one on another campaign.

        `charter` picks the judge, not the roster: the columns Charter answers
        for are its own (`ov_table.CHARTER_TABLE_COLUMNS`), and a column it
        has not got comes back None and is left alone.
        """
        verdicts: Dict[str, Dict] = {}
        budget = OVC.SEARCH_BUDGET_S if budget_s is None else budget_s


        # WHICHEVER SESSION THIS MACHINE HAS (`sessions`). On a Lucy that is the
        # Hub's one-per-box OwnerVille, which every office's read queues behind --
        # the 8am sweep waited its whole 30 minutes behind three other jobs on
        # 2026-11-24 and refused rather than guess whose rows it had. On the
        # office's own computer it is THEIR OwnerVille, with their login, and
        # nothing queues at all (Megan, same day: "the OV sweep would happen on
        # the ECO machine").
        with OVA.session_anywhere(office_key, campaign=prog,
                                  profile_dir=PROFILE_DIR, log=log) as page:
            heads, reps, complete = ov_table.read_table(page, verbose=False,
                                                        campaign=prog)
            paired = _pair_ov(wanted, reps, log=log)
            missing = [n for n in wanted if n not in paired]
            if missing:
                # HOW BIG THE ROSTER WAS, and who is in it. "90 of this week's
                # 90 are not in the RES-AT&T roster" is the right answer for a
                # week of brand-new starts nobody has enrolled yet, AND the right
                # answer for a read that returned four people off the wrong
                # campaign -- and the line could not tell them apart, so neither
                # could I ([[feedback_dont_explain_away_a_zero]]).
                log("  ownerville: %d of this week's %d did not match the %s "
                    "roster%s: %s"
                    % (len(missing), len(wanted), prog,
                       "" if complete else " (and the read FELL SHORT)",
                       ", ".join(missing[:8])
                       + (" ..." if len(missing) > 8 else "")))
                log("    the roster it looked in holds %d rep(s)%s"
                    % (len(reps),
                       ": " + ", ".join(list(reps)[:6]) + (
                           " ..." if len(reps) > 6 else "") if reps else
                       " -- EMPTY, which is a read that found nothing rather "
                       "than a roster nobody is on"))

                # A COMPLETE READ IS NOT A COMPLETE ROSTER, and this branch used
                # to run only when the read fell short. `complete` means we read
                # every ROW the table claims -- it says nothing about whether a
                # name we hold FOLDS to one of those rows. The old branch stated
                # the opposite as settled fact in its own log line, which is how
                # it survived: `lookup_person` probes the surname, a four-letter
                # prefix and the first name, and is written for exactly the case
                # of a name spelled differently in OwnerVille.
                #
                # WHAT IT COST: 14 of Raf's 31 Spectrum reps for the week of
                # 11/29 were reported "not in the Charter roster" and never
                # looked up, while the OBCL chart -- whose Charter boxes are
                # written FROM that same table, by the sweep, which looks each
                # person up by search -- had all seven of their boxes TRUE
                # (2026-12-06). Nothing was wrong with the read; the two paths
                # just matched names differently and only one of them searched.
                #
                # Searching costs ~27s a name, so it keeps the budget and the
                # cooldown exactly as the short-read path had them. If somebody
                # really has not been enrolled the search finds nothing and the
                # answer is unchanged -- but it is now a MEASURED absence rather
                # than an assumed one, and the log says which.
                # DON'T ASK AGAIN ABOUT SOMEBODY OWNERVILLE ALREADY SAID IT HAS
                # NOT GOT. Measured 2026-11-19: 21 of 29 were not there, each
                # search costs ~27s, and the budget then ran out with 10 names
                # never asked about -- so the wasted time was also crowding out
                # the searches that would have found somebody. A miss goes stale
                # after ov_misses.COOLDOWN_MIN, so anyone added during the day is
                # still picked up; until then the budget goes to new names.
                # AND NOW IT HAS BEEN MEASURED, so a COMPLETE read stops
                # paying for it. The 12/06 change above ran the search either
                # way on purpose, to settle whether a search can find somebody
                # a complete read missed. Three runs since say no:
                #
                #   * 11/15 here: 7 searched, none found
                #   * 12/09 raf AT&T: 15 searched in 492s, none found
                #   * 12/09 raf Charter: 10 searched in 336s, none found
                #
                # 0 of 32. The one measurement that said otherwise
                # (`ov_table.lookup_person`, 15 of 15) is from 2026-09-21 --
                # BEFORE read_table started reading the request that fills the
                # table (2026-11-21). Back then a bulk read served page one
                # only, so the rows it missed were really there to be found;
                # now `complete` means we hold every row the table claims, and
                # the search fires that same server-side request, so it can
                # only re-confirm an absence. That reconciles the two numbers
                # instead of picking one.
                #
                # WHAT IT COST TO RE-PROVE EVERY PASS: raf's 12/09 run was
                # 14m36s, 828s of it searching, and the AT&T budget still ran
                # out with 18 names never asked -- on a step whose clock is 15
                # minutes. A fell-short read still searches, because there the
                # missing rows genuinely were not read.
                if complete:
                    log("    not searching: the read was COMPLETE, so every row "
                        "the table claims is already in hand and OwnerVille's "
                        "search fires the same request -- it can only "
                        "re-confirm these %d are absent (measured 0 found in 32 "
                        "searches over three runs). They are reported, not "
                        "ticked." % len(missing))
                    OVM.remember(office_key, week_start, missing)
                else:
                    ask = OVM.fresh(office_key, week_start, missing)
                    skipped = len(missing) - len(ask)
                    log("    asking OwnerVille's own search for the %d that "
                        "did not match (the read fell short)" % len(missing))
                    if skipped:
                        log("    skipping %d OwnerVille said it has not got in "
                            "the last %d min — they are re-asked after that, "
                            "not ticked" % (skipped, OVM.COOLDOWN_MIN))
                    t0 = time.monotonic()
                    got = 0
                    for name in ask:
                        if time.monotonic() - t0 >= budget:
                            log("    time budget reached; %d not searched this "
                                "run" % (len(ask) - got))
                            break
                        try:
                            ov_table.lookup_person(page, name, heads, reps)
                        except Exception as e:  # noqa: BLE001 — one name, not the run
                            log("    %s: search failed (%s)"
                                % (name, type(e).__name__))
                        got += 1
                    paired = _pair_ov(wanted, reps, log=log)
                    still = [n for n in wanted if n not in paired]
                # Remember only the ones we ACTUALLY asked about and did not find;
                # a name the budget never reached has not been answered, and
                # recording it would stop it being asked next time either.
                    asked = ask[:got]
                    OVM.remember(office_key, week_start,
                                 [n for n in asked if n not in paired])
                    log("    searched %d in %.0fs — %d still not found in "
                        "OwnerVille"
                        % (got, time.monotonic() - t0, len(still)))
                # A name that DID turn up stops being treated as absent the
                # moment it appears, however it appeared -- and on the complete
                # path `paired` is the bulk read's own answer, so this still
                # clears anybody who came back since the last pass.
                OVM.forget(office_key, week_start,
                           [n for n in wanted if n in paired])

        # ONLY THE PEOPLE THIS PASS WAS ASKED ABOUT, and that is now the
        # SHAPE of the loop rather than a filter inside it. `read_table`
        # returns the WHOLE roster -- 178 on RES-AT&T, 77 on Charter -- and
        # this used to walk all of it and skip the rows it did not recognise.
        # That is how the Charter pass wrote Charter's seven boxes onto two
        # rows whose Campaign cell says AT&T, purely because those people are
        # also on Charter's roster (Can Gecdogan, Justin Garcia, 2026-12-05).
        # `paired` is built FROM `wanted`, so a row nobody asked about cannot
        # reach a verdict at all -- the row's own cell decides which
        # campaign's columns it has.
        #
        # AND THE KEY IS THE BOARD'S SPELLING, not OwnerVille's, because
        # `fillers.plan` pairs a verdict to a row by the folded board name. A
        # verdict filed under OwnerVille's spelling was dropped at the write
        # even on a read that found the person -- the second half of the same
        # exact-fold bug as the missing check above.
        for name, ov_name in paired.items():
            cells = reps[ov_name]
            v = (ov_table.charter_done_columns(heads, cells) if charter
                 else ov_table.done_columns(heads, cells))
            # WHAT OWNERVILLE SAYS ABOUT THE BACKGROUND CHECK, beside what
            # Sterling says (Megan, 2026-11-11: "the BGstatus is the BG check
            # column and what it says"). A STATE, not a tick: it advances, and a
            # blank means the cell could not be read -- never "nothing happened".
            #
            # ON CHARTER ITS GREEN CHECK ONLY MEANS STARTED, so Passed waits on
            # the uploaded Sterling report (Megan, 2026-12-01: "Ownerville will
            # not pass if there's no Sterling report").
            said = ov_table.bg_status_text(heads, cells, charter=charter)
            if said:
                v[OVC.OV_BG_COL] = said
            if charter:
                # CHARTER SENT IT BACK, IN THEIR WORDS (Megan, 2026-12-02:
                # "put what they say in the 'final Status' column and not do
                # anything more for them"). The one cell that says STOP: a row
                # carrying a send-back is not behind, it is waiting on a
                # person, and without it the office keeps chasing a dead row.
                note = ov_table.sent_back_note(heads, cells)
                if note:
                    # IN OWNER SUBMIT'S OWN CELL, as an ask -- the board has
                    # no Final Status column and is not getting one (Megan,
                    # 2026-11-08). An ask is the right shape anyway: it is a
                    # person's job, it blocks exactly this step, a later note
                    # replaces it, and the real date writes over it when the
                    # rep is finally submitted.
                    v["Owner Submit"] = (B.ASK_PREFIX
                                         + _CAMP.SENT_BACK_PREFIX + note)
            verdicts[name] = v
        return verdicts

    # WHO IS ON WHICH ROSTER. A row nobody has picked a campaign for goes with
    # AT&T, which is exactly where it went before the column existed -- the
    # read is harmless either way, and leaving it out would stop a board that
    # has no Campaign column at all from being filled.
    att, spectrum = [], []
    for r in F.rows_anywhere(office_key, week_start):
        if not (r.get("Name") or r.get("Last Name")):
            continue
        if str(r.get(B.TERMINATED_AT) or "").strip():
            continue
        name = ("%s %s" % (r.get("Name", ""), r.get("Last Name", ""))).strip()
        (spectrum if B.is_spectrum(r) is True else att).append((name, r))

    def _worth_asking(pairs, columns):
        """Anybody who could still gain a column off this read.

        The same rule `_board_names` has always applied -- somebody with every
        column already filled is not asked about, because each search costs
        ~23s and a run that asks about them leaves somebody else out -- only
        now the column list is the one THIS campaign answers for.

        A STATUS COLUMN IS DONE WHEN IT CAN NO LONGER ADVANCE, not when it
        holds something (Megan, 2026-12-10: people who were owner submitted
        still showed a pending OwnerVille check). "Taken - Pending" is the
        FIRST thing a background check says, so counting it as filled stopped
        the read asking about precisely the people whose answer had not come
        back yet -- their cell froze on the least informative value it would
        ever hold. OwnerVille gates Owner Submit on its own check, so a row
        that reached Owner Submit had certainly moved on; the board just
        never looked again.
        """
        def done(r, c):
            said = str(r.get(c) or "").strip()
            if not said:
                return False
            if c in B.STATUS_STEPS:
                return B.status_settled(said, c)
            return True

        return [n for n, r in pairs
                if not (columns and all(done(r, c) for c in columns))]

    verdicts: Dict[str, Dict] = {}
    # WHAT THIS STEP SAYS WHEN IT WRITES NOTHING. `wrote` is the only number
    # that reaches the Hub, and 0 reads the same whether every column was
    # already filled, nobody matched the roster, or the Charter pass never ran
    # because no row says Spectrum -- which is precisely the question Digi
    # Docs being 41 short raised, and the log that answers it is on the
    # office's own Mac (2026-12-07). So each pass leaves its census here and
    # `note` carries it back. It never changes what the step answered.
    census: List[str] = []
    # EACH PASS JUDGES "already finished" BY ITS OWN COLUMNS. Handing the AT&T
    # pass the whole ownerville list would include Charter's seven, which an
    # AT&T row can never fill -- so every AT&T row would look unfinished for
    # ever and the "don't ask about people with nothing left to learn" saving
    # (~23s a search) would quietly stop working.
    att_cols = [c for c in F.columns_for("ownerville")
                if c not in B.CHARTER_STEPS]
    ask_att = _worth_asking(att, att_cols)
    if ask_att:
        before = len(verdicts)
        verdicts.update(_pass(programme, ask_att, False))
        census.append("%s: asked about %d of %d AT&T row(s), matched %d"
                      % (programme, len(ask_att), len(att),
                         len(verdicts) - before))
    elif att:
        log("  ownerville: all %d AT&T row(s) already have every column this "
            "read fills" % len(att))
        census.append("%s: all %d AT&T row(s) already full, nothing asked"
                      % (programme, len(att)))

    # CHARTER'S OWN PASS. Its own campaign, its own columns, its own session --
    # and skipped entirely when no row says Spectrum, so an office that has
    # never onboarded for Charter pays nothing for this.
    charter = getattr(OVC, "CHARTER_CAMPAIGN", "")
    if spectrum and charter:
        charter_cols = [c for c in ov_table.CHARTER_TABLE_COLUMNS
                        if c in B.COLUMNS] + [OVC.OV_BG_COL]
        ask = _worth_asking(spectrum, charter_cols)
        if ask:
            log("  ownerville: %d Spectrum row(s) -> a second read on %s"
                % (len(ask), charter))
            before = len(verdicts)
            verdicts.update(_pass(charter, ask, True))
            census.append("%s: asked about %d of %d Spectrum row(s), "
                          "matched %d" % (charter, len(ask), len(spectrum),
                                          len(verdicts) - before))
        else:
            census.append("%s: all %d Spectrum row(s) already full, nothing "
                          "asked" % (charter, len(spectrum)))
    elif spectrum:
        log("  ownerville: %d Spectrum row(s) and no CHARTER_CAMPAIGN set — "
            "left alone rather than read off %s" % (len(spectrum), programme))

    # THE OLDER TAB GETS THE SAME ANSWER. Megan, 2026-11-25: "if we had
    # someone start this last monday and not be owner submitted until this
    # coming tuesday, I could go to the OBCL ext for this week and they would
    # show they did get ownersubmitted?" -- and until now, no.
    #
    # The hourly run only ever processes THIS week (run.main defaults the week
    # to today), so a tab stopped being updated the moment its week ended. An
    # Owner Submit pressed a fortnight late landed on the current week's board
    # and never on the one that actually carries that person. The week-3 check
    # then read a frozen column and would have marked them "Onboarding Not
    # Completed" when the office had finished them days before.
    #
    # ONE OWNERVILLE READ, TWO BOARDS. `read_table` already returns the WHOLE
    # roster in one call, so a second week costs a Sheets write and no extra
    # page load. The week-3 week is the one that matters because it is the one
    # being judged; `wk3.start_week_for` owns that arithmetic so the refresh
    # and the judgement can never disagree about which week they mean.
    from automations.office_admin import wk3 as _W
    weeks = [week_start]
    older = _W.start_week_for(week_start)
    if older != week_start:
        weeks.append(older)
    # Their phone and their email were confirmed before anything was sent to
    # them, so the send says both -- see `verify_from_digi_docs`. Done once,
    # against THIS week's board, and the same verdicts go to both weeks below.
    try:
        _sent_to = verify_from_digi_docs(
            F.rows_anywhere(office_key, week_start, log=lambda *a: None),
            verdicts)
        if _sent_to:
            log("  ownerville: %d Charter person/people have had their digi "
                "docs, so Phone Verify and Email Verify go in with them"
                % _sent_to)
    except Exception as e:      # noqa: BLE001 -- never fail the step over it
        log("  ownerville: could not read the board to carry Phone/Email "
            "Verify across from Digi Docs (%s) -- the rest still writes"
            % type(e).__name__)

    wrote = 0
    for wk in weeks:
        n = F.apply_anywhere(office_key, wk, "ownerville",
                             verdicts, dry_run=dry_run, log=log)
        if wk != week_start and n:
            log("  ownerville: %d cell(s) also refreshed on the week-3 board "
                "(%s), so a late Owner Submit reaches the tab that carries "
                "that person" % (n, wk))
        wrote += n
    if not spectrum:
        # THE ONE THAT EXPLAINS A WHOLE CAMPAIGN'S WORTH OF BLANKS. No row
        # says Spectrum, so Charter's View Progress is never opened and its
        # seven boxes are never answered for anybody -- and on a board whose
        # Campaign column is empty that is every Spectrum rep in the office.
        census.append("no row says Spectrum, so %s was not read at all"
                      % (getattr(OVC, "CHARTER_CAMPAIGN", "") or "Charter"))
    if census:
        note("ownerville", "; ".join(census))
    return wrote


def owner_submit(office_key: str, week_start: dt.date, *,
                 dry_run: bool = True, log=print, budget_s=None) -> int:
    """Owner-submit anyone this week's board says OwnerVille is ready for.

    THE ONE STEP THAT ACTS. Everything else here reads a source and writes a
    cell; this presses a button on somebody's behalf, and the box it ticks
    attests that a criminal background check was reviewed AND PASSED. There is
    no unsubmit.

    SO IT IS ARMED PER OFFICE, by name, in `obcl_ov_sweep.config`
    (`owner_submit_live`), and not by the switch that turned it on for
    Alphalete's own board in September. Until an office is named there, a
    READY person is walked all the way up to the confirm box and NOBODY is
    submitted -- they stay blue and the log says WOULD SUBMIT, which is how
    anybody checks it is finding the right people before it acts for them.

    THE BODY IS `presses.press_owner_submit` and stays there: it is shared
    with the Hub side, the session it opens is already routed by
    `sessions.session_anywhere`, and moving a hundred lines to gain nothing
    would just be a second place for the press to live.
    """
    from automations.icd_onboarding import presses as P
    return P.press_owner_submit(office_key, week_start, dry_run=dry_run,
                                log=log, budget_s=budget_s)


# --- BLUE INK: WHO HAS SIGNED --------------------------------------------
#
# Moved here from `icd_onboarding.run` on 2026-11-24. The packet is in the
# OFFICE's own Blue Ink account -- each ICD got their own on 2026-11-09,
# because an office falling back to Alphalete's sends its new starts'
# documents out of somebody else's account and the send SUCCEEDS.
#
# THE WEB APP, NOT THE API. On this Blue Ink plan anything the API creates
# bills as a Bulk Envelope -- fifty a year, already spent -- so reading is the
# only thing an API key is good for here, and a machine without one reads the
# same screens a person does (`recent_ui`). Both routes are kept because a key
# IS faster where one exists.

def _has_blueink(office_key: str, log=print) -> bool:
    """Does this office do Blue Ink at all?

    ASKED OF THIS MACHINE FIRST, and that is the point: on the office's own
    computer the answer is sitting in their home folder -- a Blue Ink login or
    key saved by their own installer (`icd_alerts.blueink_setup`). No Sheets
    read, no relay call, and no doubt.

    THE RELAY WORKBOOK IS THE HUB'S ANSWER, and `office_steps._rows` returns
    [] off the Hub rather than raising -- which reads as "nobody has asked",
    not as "no". That is right for a Lucy and useless on an office box, where
    it would have every office read Blue Ink whether they have it or not.

    NONE STILL MEANS NOBODY HAS ASKED, and nobody-has-asked proceeds: an
    office that has not answered yet is not an office that said no, and
    skipping them would leave the column blank for ever with nothing saying
    why.
    """
    from automations.icd_onboarding import fillers as F
    from automations.icd_onboarding import office_steps as _OS

    # NOT THIS MACHINE'S STEP AT ALL when the packets come from Alphalete's
    # own Blue Ink account (Megan, 2026-12-10, after the column stopped
    # filling the day Raf's box went live). The office box has no login for
    # an account that is not the office's, and giving it one is the
    # cross-account overlap we do not do -- so this says so out loud instead
    # of looking like an install somebody forgot. The read runs Hub-side on a
    # Lucy that holds the session; see deploy/blueink_completed_sweep.sh.
    if F.on_office_machine(office_key) and _OS.on_our_blueink_account(office_key):
        raise StepNotHere(
            "%s's packets come from Alphalete's own Blue Ink account, which "
            "this computer has no login for and should not have one for. "
            "This step runs Hub-side, not here." % office_key)

    if F.on_office_machine(office_key):
        try:
            from automations.icd_alerts import blueink_setup as BS
            if BS.have_login() or BS.have_key():
                return True
        except Exception:      # noqa: BLE001 -- older copy: fall through
            pass
        from automations.blueink_docs import config as BC
        if BC.ECO_CREDS_PATH.exists():
            return True
        # NOT "they do not do Blue Ink". Nobody can tell an office with no
        # account from an office whose box has not had the login set up yet,
        # and Raf's box -- an office the Hub records as HAVING Blue Ink --
        # answered this branch and reported a clean zero (2026-12-01).
        raise StepNotHere(
            "no Blue Ink login or key is saved on this computer, so nothing "
            "was read. If %s has an account, set it up here with "
            "`python -m automations.icd_alerts.blueink_setup`; if they have "
            "no Blue Ink at all, record that on Office Settings and the "
            "column is written n/a instead." % office_key)

    from automations.icd_onboarding import office_steps as OS
    if OS.uses_blueink(office_key) is False:
        log("  blueink: %s has no Blue Ink account — nothing to read"
            % office_key)
        return False
    return True


def from_blueink(office_key: str, week_start: dt.date, *,
                 dry_run: bool = True, log=print) -> int:
    """Who has a signed packet."""
    from automations.apex_new_starts import blueink_data as BID
    from automations.apex_new_starts import eco_run as ECO
    from automations.icd_onboarding import fillers as _F

    if not _has_blueink(office_key, log=log):
        return 0

    rows = F.rows_anywhere(office_key, week_start, log=log)
    if not rows:
        log("  blueink: nobody on the board for that week")
        return 0
    people = [ECO.Starter(name=("%s %s" % (r.get("Name", ""),
                                           r.get("Last Name", ""))).strip(),
                          email=r.get("Email", ""))
              for r in rows if r.get("Name") or r.get("Last Name")]
    if not people:
        log("  blueink: nobody on the board for that week")
        return 0
    # THE API ONLY IF THIS MACHINE HAS A KEY. API Access is an Enterprise-only
    # feature on this Blue Ink plan, which is why no machine in the fleet had a
    # key on 2026-08-24 and recent_ui exists at all. An ICD on a normal plan
    # may not be able to create one even if asked, so the web session -- the
    # same screen a person reads -- is the route that always works.
    from automations.blueink_docs import config as BC
    verdicts = {}
    if str(BC._creds().get("blueink_api_key") or "").strip():
        hires = BID.for_people(people, keep_ssn=False)
        for p in people:
            h = hires.get(p.name)
            if h is not None and not h.missing_packet:
                verdicts[p.name] = {"Blue Ink": True}
    else:
        from automations.blueink_docs import recent_ui as RU
        log("  blueink: no API key on this machine — reading the web app")
        done = RU.signed(people, headless=True)
        for p in people:
            if (p.email or "").strip().lower() in done:
                verdicts[p.name] = {"Blue Ink": True}
    return F.apply_anywhere(office_key, week_start, "blueink", verdicts,
                            dry_run=dry_run, log=log)


# THE STEPS THIS MACHINE CAN DO ITSELF, in the order a pass runs them.
#
# A STEP EARNS ITS PLACE HERE by being able to run on an office Mac at all --
# its source read with the office's own login, its board write through the
# relay. One in this tuple that cannot is a pass that fails every hour.
#
#   seed       first, because nothing below it has anybody to be about. It
#              reads ApplicantStream's Retention Report for who is SCHEDULED
#              to start this week, through `sessions.appstream_anywhere` --
#              the office's own Chrome here, the warm console on a Lucy.
#   ownerville five boxes from ONE read of OwnerVille's View Progress -- Digi
#              Docs, the quizzes, the headshot, the UID and the BG status,
#              plus the three gates that hold Owner Submit. The office's own
#              OwnerVille, their login and their campaign, through
#              `sessions.session_anywhere`.
#   contacts   Contact Added, off the office's OWN reception Google Contacts
#              (Megan, 2026-11-11: "each ICD will have their own reception
#              email"). The first step that ever ran here.
#   no_shows   who was marked No in ApplicantStream. Its own slot at 21:15,
#              not this list's order -- `eco_job` runs it alone, because it is
#              the seven-page calendar walk and it must land before the next
#              morning's Blue Ink send.
#
#   owner_submit LAST in the pass, and the only step that ACTS. It presses
#              nothing for an office that has not been armed BY NAME in
#              `obcl_ov_sweep.config.OWNER_SUBMIT_LIVE_OFFICES`, which is
#              empty -- it walks up to the confirm box and stops. `ownerville`
#              running before it is what makes the press work off what
#              OwnerVille says this minute rather than an hour-old board.
#
#   blueink    who has SIGNED, out of the office's own Blue Ink account.
#              Whether they do Blue Ink at all is answered by this machine --
#              their own login, saved by their own installer -- and not by a
#              Sheets read that returns "nobody has asked" off the Hub.
#
# STILL TO COME: Sterling and Apex.
#
# NOTHING HERE IS SWITCHED ON BY BEING LISTED. `eco_job` runs nothing until a
# machine is armed (`eco_job.switch_on`), and no machine is
# ([[feedback_onboarding_nothing_live_till_built]]).
STEPS: Sequence[Tuple[str, object]] = (
    ("seed", seed),
    ("ownerville", from_ownerville),
    ("blueink", from_blueink),
    ("contacts", contacts),
    ("owner_submit", owner_submit),
    ("no_shows", from_no_shows),
)


# WHICH BROWSER SESSION EACH STEP NEEDS, because two cannot be open at once.
#
# A SYNC PLAYWRIGHT IS PER THREAD AND THERE IS ONE OF IT. `hold_appstream`
# holds the AppStream session -- and with it an open `sync_playwright()` --
# for the whole pass, which was right when the seed and the no-shows walk were
# the only steps that needed a browser. The moment a step that opens its OWN
# Playwright ran inside that hold, it got:
#
#     Error: It looks like you are using Playwright Sync API inside the
#     asyncio loop. Please use the Async API instead.
#
# which is Playwright saying "there is already one of me here", not anything
# about asyncio. Raf's box, 2026-12-02, 10:22: the seed opened AppStream, and
# `ownerville` -- the very next step -- raised that before it touched a page.
# Proven, not guessed: the attach probe in the same minute connected to that
# same Chrome in 0.4s and ran evaluate, title and the seed's own locator
# count, all fine.
#
# So steps are RUN IN SESSION GROUPS: everything that needs no shared session
# first, each opening and closing its own; then the AppStream steps together
# inside one hold. At no point is one session held open while another is
# opened. The saving `hold_appstream` exists for is kept -- the seed and the
# walk still share one browser -- and the collision is structurally gone
# rather than ordered around.
APPSTREAM_STEPS = ("seed", "no_shows")

# AND WHICH STEPS OPEN NO BROWSER AT ALL. `contacts` is a Google People read
# and a Sheets write: no Chrome, no profile, no ApplicantStream login.
#
# WHY ANYTHING OUTSIDE THIS FILE CARES. The on-demand pass refuses the moment
# this box's board lock is held, because what a pass and the resume push share
# is the office's ONE AppStream login and nothing can see the far side of two
# sessions on it. On Raf's box the push holds that lock from 05:30 to 22:00,
# so an on-demand pass of ANY step was unanswerable all day -- which is how
# "prove the Contacts step works on that box" became "wait until ten at
# night" (2026-12-07). A step that opens no browser shares nothing with the
# push, so the lock has nothing to say about it.
#
# DELIBERATELY NOT "everything that is not an AppStream step". `ownerville`,
# `owner_submit` and `blueink` each drive their own browser on their own
# profile, and a second session on one of those profiles is exactly the
# collision the lock was built for -- the scheduled pass runs them under it.
NO_BROWSER_STEPS = ("contacts",)


def _in_session_groups(steps):
    """[(needs_appstream, [(name, fn), ...]), ...] in the order to run them.

    Non-AppStream first: the AppStream hold is the one that lasts, so it goes
    last and nothing opens a browser inside it.
    """
    own = [(n, f) for n, f in steps if n not in APPSTREAM_STEPS]
    app = [(n, f) for n, f in steps if n in APPSTREAM_STEPS]
    out = []
    if own:
        out.append((False, own))
    if app:
        out.append((True, app))
    return out


def run_once(office_key: str, week_start: dt.date, *, dry_run: bool = True,
             log=print, results: Optional[Dict] = None) -> int:
    """Every step this machine can do, for one office and one week.

    ONE STEP NEVER COSTS THE OTHERS. An office needing two things done and
    getting one would look done, and the second would be found the slow way --
    the same rule `finish_setup` keeps for its own steps.
    """
    from automations.icd_onboarding import sessions as SES
    total = 0

    def _one(name, fn):
        total = 0
        try:
            wrote = int(fn(office_key, week_start, dry_run=dry_run, log=log) or 0)
            total += wrote
            if results is not None:
                results[name] = {"wrote": wrote}
                said = take_note(name)
                if said:
                    results[name]["note"] = said
        except StepNotHere as e:
            # NOT an error row and NOT a zero: the source was never read.
            log("  %s: %s" % (name, str(e).strip()))
            if results is not None:
                results[name] = {"skipped": str(e).strip()[:900]}
        except Exception as e:      # noqa: BLE001 -- said in full, never swallowed
            log("  %s stopped: %s" % (name, str(e).strip() or type(e).__name__))
            if results is not None:
                results[name] = {"error": "%s: %s" % (type(e).__name__,
                                                      str(e).strip()[:900]),
                                 "trace": _trace()}
        return total

    # IN SESSION GROUPS (`_in_session_groups`): nothing opens a browser inside
    # the AppStream hold, because a sync Playwright is per thread and there is
    # one of it.
    for needs_appstream, group in _in_session_groups(STEPS):
        if needs_appstream:
            with SES.hold_appstream(office_key, log=log):
                for name, fn in group:
                    total += _one(name, fn)
        else:
            for name, fn in group:
                total += _one(name, fn)
    return total


def offices() -> List[str]:
    """The offices this machine works, off its own ECO enrolment.

    `config.base_office_key` is the ONE definition of which office a campaign
    key belongs to: an office running AT&T and Box has one board, and a new
    start is on it whichever campaign hired them.
    """
    try:
        from automations.icd_alerts import config as C
        out = []
        for rec in C.enrollments():
            key = C.base_office_key(rec.get("office_key") or "")
            if key and key not in out:
                out.append(key)
        return out
    except Exception:               # noqa: BLE001 -- not an enrolled machine
        return []


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--office", action="append", default=[],
                    help="office key; default is this machine's own")
    ap.add_argument("--week", default=None, help="any date in the week (YYYY-MM-DD)")
    ap.add_argument("--only", action="append", default=[],
                    help="run only these steps")
    ap.add_argument("--write", action="store_true",
                    help="really tick the board (default is a dry run)")
    ap.add_argument("--report", default=None, metavar="PATH",
                    help="write {step: result} as JSON here -- how the "
                         "on-demand pass gets a per-step answer out of a "
                         "subprocess (icd_alerts.office_jobs)")
    a = ap.parse_args(argv)

    day = dt.date.fromisoformat(a.week) if a.week else dt.date.today()
    week = B.week_start_of(day)
    keys = [str(k).strip().lower() for k in a.office] or offices()
    if not keys:
        print("this computer is not enrolled for an office.")
        return 1

    steps = [(n, f) for n, f in STEPS if not a.only or n in a.only]
    if a.only and not steps:
        print("no such step: %s (have: %s)"
              % (", ".join(a.only), ", ".join(n for n, _ in STEPS)))
        return 2

    total = 0
    # PER STEP, FOR A CALLER THAT IS NOT A PERSON. The on-demand pass runs
    # this as a SUBPROCESS -- in the agent's own process a second Playwright
    # context tears the first one down, which cost a night of "the step is
    # broken" when the step was fine (2026-12-01) -- and a subprocess can
    # only hand back text and an exit code, so the answers go in a file.
    report: Dict[str, Dict] = {}
    from automations.icd_onboarding import sessions as SES
    def _one(key, name, fn):
        try:
            wrote = int(fn(key, week, dry_run=not a.write, log=print) or 0)
            report[name] = {"wrote": wrote}
            said = take_note(name)
            if said:
                report[name]["note"] = said
            return wrote
        except StepNotHere as e:
            # The source is not on this machine, so the zero means nothing.
            # Reported as itself, never as "ok, 0 cells".
            print("  %s: %s" % (name, str(e).strip()))
            report[name] = {"skipped": str(e).strip()[:900]}
        except Exception as e:      # noqa: BLE001
            print("  %s stopped: %s" % (name, str(e).strip() or type(e).__name__))
            import traceback as _tb
            _tb.print_exc()
            report[name] = {"error": "%s: %s"
                            % (type(e).__name__, str(e).strip()[:900]),
                            "trace": _trace()}
        return 0

    for key in keys:
        print("%s · week of %s%s"
              % (key, B.week_label(week), "" if a.write else "  (DRY RUN)"))
        # IN SESSION GROUPS. This is the loop the box actually runs -- the
        # scheduled pass and the on-demand one both come through here -- and
        # it is where `ownerville` raised "using Playwright Sync API inside
        # the asyncio loop" inside the seed's AppStream hold (Raf, 2026-12-02).
        for needs_appstream, group in _in_session_groups(steps):
            if needs_appstream:
                with SES.hold_appstream(key, log=print):
                    for name, fn in group:
                        total += _one(key, name, fn)
            else:
                for name, fn in group:
                    total += _one(key, name, fn)
    print("%d cell(s)%s" % (total, "" if a.write else " would be written"))
    if a.report:
        try:
            import json as _json
            pathlib.Path(a.report).write_text(_json.dumps(report),
                                              encoding="utf-8")
        except Exception as e:  # noqa: BLE001 -- the run still happened
            print("(could not write the report: %s)" % type(e).__name__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
