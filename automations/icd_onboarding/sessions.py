"""The logins a step needs, opened whichever way THIS machine can.

Named for the job rather than for one site: it started as OwnerVille only
(`ov_anywhere`, 2026-11-24) and ApplicantStream arrived the same day with the
same shape, so a module called after one of the two would have been a small
lie that cost somebody a search later.

The board already has this shape for the sheet: `fillers.rows_anywhere` reads
with gspread on a Lucy and through the relay on an office's own computer, and
the step bodies know no difference. This is the same idea for the OwnerVille
SESSION, and the reason is Megan's, 2026-11-24, when the contention on Lucy 3
came up: *"the OV sweep would happen on the ECO machine."*

THAT IS WHY THE CONTENTION DISSOLVES RATHER THAN BEING MANAGED. One Lucy holds
ONE OwnerVille session, deliberately -- two runs on one session read each
other's offices -- so every office's read queues behind every other, and on
2026-11-24 the 8am sweep waited its whole 30 minutes behind three other jobs
and refused rather than guess whose rows it had. Forty offices reading their
own OwnerVille on forty machines, each with its own login, never queue at all.

WHICH BRANCH IS NOT A GUESS. `fillers.on_office_machine` answers it the one way
that is true: a LucyEco enrolment for that office is installed, which is
exactly the machine that has the office's own login and no Google access. A
Lucy and a dev checkout both answer False and keep the Hub session.

EACH IMPORT LIVES INSIDE ITS OWN BRANCH. `shared.tableau_patchright` cannot
ship -- it pulls in `recruiting_report.opt_phase` and the Hub behind it -- so an
office machine must never reach the line that imports it.
"""
from __future__ import annotations

import contextlib
from typing import Dict, Optional

# ONE SESSION FOR A WHOLE PASS, not one per step. See `hold_appstream`.
_HELD: Dict[str, Dict] = {}


@contextlib.contextmanager
def session_anywhere(office_key: str = "", *, campaign: str = "",
                     profile_dir=None, headless: bool = True, log=print):
    """Yield an OwnerVille page, from whichever session this machine has.

    `campaign` is only read on the office-machine branch, where the office's
    own config decides it; on a Lucy the campaign is pinned by the caller the
    way it always was, because one machine serves many offices and the pin is
    the only thing that says which.

    THE REASON A CALLER CANNOT TELL THE TWO APART is the point: a step that
    behaved differently depending on where it ran would be two steps, and the
    one nobody watches is the one that breaks.
    """
    from automations.icd_onboarding import fillers as F

    if F.on_office_machine(office_key):
        # `headless` IS IGNORED HERE, on purpose. On an office's own computer
        # whether a window opens is never a caller's or a flag's call: the
        # session opens one only when a sign-in genuinely needs it, and hides
        # it ([[feedback_eco_runs_in_background]]). A debugging flag must not
        # be able to put a browser on an owner's screen.
        from automations.icd_alerts.ov_session import ownerville_here
        with ownerville_here(headless=True, campaign=campaign, log=log) as page:
            yield page
        return

    # GUARDED, THOUGH THE BRANCH ABOVE IS THE REAL PROTECTION. An office box
    # returns before this line; this is what happens when it does not --
    # `on_office_machine` answering False on a machine that IS one, because an
    # enrolment did not read. A sentence names the branch that was supposed to
    # be taken, where ModuleNotFoundError names a module nobody has heard of.
    try:
        from automations.shared.tableau_patchright import ownerville_session
    except ImportError as e:
        raise RuntimeError(
            "the Hub's shared OwnerVille session is not on this computer, and "
            "this call took the Hub branch anyway -- so "
            "`fillers.on_office_machine` said this is not an office machine. "
            "If it is one, its LucyEco enrolment is what did not read. The "
            "office-side session is `icd_alerts.ov_session.ownerville_here`. "
            "(%s)" % e) from None
    with ownerville_session(headless=headless, verbose=False,
                            profile_dir=profile_dir) as page:
        yield page


def unavailable():
    """The exception classes that mean NOTHING WAS LOOKED AT, for a caller that
    has to tell that from a read which went wrong half way.

    A tuple rather than one class because the two branches raise their own:
    `OwnervilleUnavailable` on an office machine (a held sign-in, a campaign
    that would not select) and `OwnervilleBusy` on a Lucy (another run held the
    one session for the whole wait). Either way the answer is the same -- no
    rows were seen, so no step may record an answer
    ([[feedback_empty_means_proven_zero]]).
    """
    out = []
    try:
        from automations.icd_alerts.ov_session import OwnervilleUnavailable
        out.append(OwnervilleUnavailable)
    except Exception:       # noqa: BLE001 -- not shipped here
        pass
    try:
        from automations.shared.tableau_patchright import OwnervilleBusy
        out.append(OwnervilleBusy)
    except Exception:       # noqa: BLE001 -- not on an office machine
        pass
    return tuple(out) or (RuntimeError,)


@contextlib.contextmanager
def hold_appstream(office_key: str = "", *, log=print):
    """Hold ONE ApplicantStream session for everything inside this block.

    THE SEED AND THE NO-SHOWS WALK BOTH READ APPLICANTSTREAM, and a pass runs
    them one after the other. Each used to open its own `sync_playwright()`
    and connect over CDP to the Chrome `resume_push` owns -- and when the
    first block exited, Playwright closed the browser it had connected to,
    which is the real Chrome. The second step then got a page that died under
    it:

        TargetClosedError: Locator.count: Target page, context or browser
        has been closed

    Both steps failed that way on Raf's box on 2026-12-01, after the import
    errors ahead of them were fixed and they could finally reach a browser at
    all.

    SO THE PASS OWNS THE SESSION AND THE STEPS BORROW IT. Inside this block
    `appstream_anywhere` yields the same driver to every caller and closes
    nothing; the session is opened at the first step that asks for one -- a
    pass with no ApplicantStream step opens no browser -- and closed once,
    here, when the block ends.

    Nested or not held at all, the old behaviour stands: a step called on its
    own still opens and closes its own session, which is what a hand run and
    every test does.
    """
    key = (office_key or "").strip().lower()
    if key in _HELD:                    # already held by an outer block
        yield
        return
    _HELD[key] = {}
    try:
        yield
    finally:
        rec = _HELD.pop(key, None) or {}
        close = rec.get("close")
        if close:
            try:
                close()
            except Exception as e:      # noqa: BLE001 -- a pass must not fail
                log("  (could not close the ApplicantStream session: %s)"
                    % type(e).__name__)


@contextlib.contextmanager
def appstream_anywhere(office_key: str = "", *, log=print):
    """Yield an `ApplicantStream` driver, from whichever session this machine
    has.

    THE SEED AND THE NO-SHOWS WALK both read ApplicantStream, and both are
    steps whose source is the OFFICE's -- their recruiting calendar, their
    Retention Report, their login. On a Lucy that is the warm console
    `tableau_patchright` keeps for everybody; on an office's own computer it is
    the board's OWN Chrome (`eco_steps.appstream_here` ->
    `icd_onboarding.board_chrome`), signed in with that office's own login.
    It used to be the Chrome `resume_push` signs in, for the reason
    `as_signin` gives -- a sign-in proven in some other browser proves nothing
    about the one the scheduled reads use. That holds for the login and not
    for the browser: two owners in one Chrome close each other's tabs, and
    `board_chrome` carries the three days of evidence.

    Same branch and same reason as `session_anywhere` above, and the Hub import
    sits inside its own branch because `shared.tableau_patchright` cannot ship.
    """
    from automations.icd_onboarding import fillers as F

    key = (office_key or "").strip().lower()
    held = _HELD.get(key)
    if held is not None and "app" in held:
        # Borrowed from the pass that holds it (`hold_appstream`) -- BUT ONLY
        # IF IT IS STILL USABLE.
        #
        # A held session that has already died was handed to the next step
        # regardless, which is why these two always failed as a PAIR and the
        # second one failed instantly: the seed's page went, and the no-shows
        # walk then borrowed that same dead page and reported the same
        # sentence about it (Raf's box, 2026-12-03). One broken step was
        # quietly making the next one broken too, and the shared session --
        # which exists to save a browser open -- was the thing doing it.
        #
        # ONE STEP NEVER COSTS THE OTHERS is the rule `run_once` already keeps
        # for exceptions; this is the same rule for the session they share.
        app = held["app"]
        # ONLY AN EXPLICIT "YES, CLOSED" COUNTS. Written as
        # `not app.page.is_closed()` this threw away a perfectly good session
        # whenever that call answered with anything other than a bool, and the
        # two tests that pin the sharing caught it at once: a shared browser
        # was being reopened for every step, which is the cost `hold_appstream`
        # exists to avoid. Borrowing is the default and dead has to be proven.
        # ASK THE BROWSER, DO NOT ASK THE FLAG.
        #
        # `is_closed()` is a LOCAL value. Playwright sets it when a close
        # event arrives, so a page whose target is already gone -- the CDP
        # connection dropped, the tab went with a browser we quit, the
        # renderer went away without the event being delivered -- still
        # answers False. This check then called it usable, handed it over,
        # and the step died on its very first real call with
        #
        #     TargetClosedError: Locator.count: Target page, context or
        #     browser has been closed
        #
        # which is precisely the shape of it: an attach that every probe
        # showed healthy, failing instantly on the first thing that actually
        # needed the browser (Raf's box, three days; measured on release .12,
        # where the pass provably owned its browser alone and this still
        # happened, which ruled out every sharing explanation).
        #
        # One round trip is the whole fix: a page that cannot answer a
        # trivial question is not a page, whatever its flag says. It costs
        # milliseconds against a step that reopens the session anyway.
        # BOTH, not one instead of the other: an explicitly closed page is
        # still dead (the guards in `test_held_session_dies` pin that), and a
        # page whose flag says open has to prove it.
        try:
            if app.page.is_closed() is True:
                usable = False
            else:
                app.page.evaluate("1")
                usable = True
        except AttributeError:
            # NOT A PAGE WE CAN ASK ABOUT, which is not evidence of death --
            # a session object that does not expose one is a different kind
            # of thing, not a broken one. Borrowing stays the default.
            usable = True
        except Exception:       # noqa: BLE001 -- asking FAILED: the target is gone
            usable = False
        if usable:
            yield app
            return
        log("  the held ApplicantStream session is no longer usable -- "
            "opening a fresh one for this step")
        close = held.pop("close", None)
        held.pop("app", None)
        if close:
            try:
                close()
            except Exception as e:      # noqa: BLE001 -- it is already gone
                log("  (the dead session would not close: %s)"
                    % type(e).__name__)
        # and fall through to open one, which re-fills `held` below

    if F.on_office_machine(office_key):
        from automations.icd_onboarding.eco_steps import appstream_here
        opened = appstream_here(log=log)
    else:
        from automations.applicant_tracker.applicantstream import session
        opened = session()

    if held is None:
        with opened as app:
            yield app
        return

    # HELD: open it once and leave it open. The block that holds it closes it,
    # so the next step in the pass gets this same browser rather than
    # reconnecting to one the last step's teardown has just shut.
    app = opened.__enter__()
    from automations.icd_onboarding.eco_steps import _page_answers
    _page_answers(app, "appstream_anywhere, just after __enter__", log)
    held["app"] = app
    held["close"] = lambda: opened.__exit__(None, None, None)
    _page_answers(app, "appstream_anywhere, handing over to the step", log)
    yield app


def revive_appstream(office_key: str = "", *, log=print):
    """Forget the held ApplicantStream session and open a fresh one, held.

    ONE FUNNEL NEVER COSTS THE NEXT, which is the same rule `run_once` keeps
    for exceptions and `appstream_anywhere` keeps for a dead borrowed session.
    Raf's office onboards through TWO funnels, and measured on his box over
    releases .17 to .19 the first funnel's own work ends with

        the board's page was ALREADY GONE at the seed, before select_office on
        funnel 23965 (2 of 2) (TargetClosedError, on evaluate);
        it said: the page was CLOSED, the browser context was CLOSED

    -- an explicit close, not a renderer crash, with Chrome itself still alive
    and the pass provably owning that browser alone (release .11 onwards). Who
    closes it is still open; the second funnel does not have to wait for that
    answer, because reopening a session is a thing this module already does
    well and costs one cold start on a profile nobody looks at.

    Returns the fresh driver. The held record carries its close, so the
    `hold_appstream` block that owns the pass still closes exactly one
    session at the end.
    """
    from automations.icd_onboarding import fillers as F

    key = (office_key or "").strip().lower()
    held = _HELD.get(key)
    if held is not None:
        close = held.pop("close", None)
        held.pop("app", None)
        if close:
            try:
                close()
            except Exception as e:      # noqa: BLE001 -- it is already gone
                log("  (the closed session would not close: %s)"
                    % type(e).__name__)
    # QUIT AND RELAUNCH, do not reattach. The page did not merely close --
    # the profile's whole context went with it, so that Chrome has no window
    # to attach to and a fresh connect gets `contexts=0` (measured on Raf's
    # box, 2026.12.05.1). See `eco_steps.forget_board_chrome`.
    if F.on_office_machine(office_key):
        try:
            from automations.icd_onboarding.eco_steps import (
                forget_board_chrome)
            forget_board_chrome()
        except Exception as e:      # noqa: BLE001 -- connect launches one anyway
            log("  (could not ask for a fresh board Chrome: %s)"
                % type(e).__name__)
    cm = appstream_anywhere(office_key, log=log)
    app = cm.__enter__()
    if held is not None:
        # KEPT REFERENCED so it is not collected while the step is using it;
        # `held["close"]` (set by the call above) is what actually closes it.
        held.setdefault("reopened", []).append(cm)
    return app
