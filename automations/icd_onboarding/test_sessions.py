"""The OwnerVille session, whichever way this machine has one.

Megan, 2026-11-24: "the OV sweep would happen on the ECO machine."

    python -m pytest automations/icd_onboarding/test_sessions.py -q
"""
import contextlib
from unittest import mock

import pytest

from automations.icd_onboarding import fillers as F
from automations.icd_onboarding import sessions as OVA


@contextlib.contextmanager
def _fake(label, seen):
    seen.append(label)
    yield label


def test_an_office_machine_uses_its_own_ownerville(monkeypatch):
    """Its own login, its own session -- nothing queues behind another
    office, which is the whole reason the contention dissolves."""
    seen = []
    monkeypatch.setattr(F, "on_office_machine", lambda k="": True)
    import automations.icd_alerts.ov_session as OVS
    monkeypatch.setattr(OVS, "ownerville_here",
                        lambda **kw: _fake("office", seen))
    with OVA.session_anywhere("raf", log=lambda *a: None) as page:
        assert page == "office"
    assert seen == ["office"]


def test_a_lucy_keeps_the_hub_session(monkeypatch):
    """One machine serves many offices there, and the Hub session is the thing
    that stops two runs reading each other's rows."""
    seen = []
    monkeypatch.setattr(F, "on_office_machine", lambda k="": False)
    import automations.shared.tableau_patchright as TP
    monkeypatch.setattr(TP, "ownerville_session",
                        lambda **kw: _fake("hub", seen))
    with OVA.session_anywhere("raf", log=lambda *a: None) as page:
        assert page == "hub"
    assert seen == ["hub"]


def test_the_branch_is_not_a_guess():
    """`on_office_machine` answers it the one way that is true: a LucyEco
    enrolment for that office is installed, which is exactly the machine with
    the office's own login and no Google access."""
    import inspect
    src = inspect.getsource(OVA.session_anywhere)
    assert "on_office_machine" in src
    for guess in ("platform.", "hostname", "getenv"):
        assert guess not in src, guess


def test_the_hub_import_is_inside_its_own_branch():
    """`shared.tableau_patchright` cannot ship, so an office machine must never
    reach the line that imports it."""
    import inspect
    src = inspect.getsource(OVA.session_anywhere)
    at_office = src.index("ownerville_here")
    at_hub = src.index("tableau_patchright")
    assert at_office < at_hub, "the office branch returns before the Hub import"
    assert "return" in src[at_office:at_hub]


def test_nothing_was_looked_at_has_one_answer_on_both_machines():
    """A held sign-in on an office box and a busy session on a Lucy mean the
    same thing -- no rows were seen -- so no step may record an answer."""
    names = {c.__name__ for c in OVA.unavailable()}
    assert "OwnervilleUnavailable" in names
    assert "OwnervilleBusy" in names


def test_the_presses_go_through_it():
    """The press was the thing queueing behind three other jobs on Lucy 3."""
    import inspect
    from automations.icd_onboarding import presses as P
    # `_press` is the shared body both presses delegate to -- it is where the
    # session is opened, so that is where this looks. Asserting on
    # `press_owner_submit` itself passed on nothing but a delegation line.
    for fn in (P._press, P.uid_reasons):
        src = inspect.getsource(fn)
        assert "session_anywhere" in src, fn.__name__
    whole = inspect.getsource(P)
    assert "from automations.shared.tableau_patchright import ownerville_session" \
        not in whole, "nothing here opens the Hub session directly any more"


def test_the_campaign_still_comes_from_the_office(monkeypatch):
    """The campaign IS the roster: falling back to Alphalete's would look an
    ICD's new start up on somebody else's campaign and find nobody."""
    seen = {}
    monkeypatch.setattr(F, "on_office_machine", lambda k="": True)
    import automations.icd_alerts.ov_session as OVS

    @contextlib.contextmanager
    def fake(**kw):
        seen.update(kw)
        yield "page"
    monkeypatch.setattr(OVS, "ownerville_here", fake)
    with OVA.session_anywhere("raf", campaign="RES-AT&T",
                              log=lambda *a: None):
        pass
    assert seen.get("campaign") == "RES-AT&T"


def test_every_ownerville_opening_on_the_board_goes_through_it():
    """The three that queued behind each other on Lucy 3: the five-column read
    and both presses. An opening that still reaches for the Hub session
    directly is one office still waiting for another's turn -- and it would
    also be the line that breaks the moment this ships to an office machine,
    because `tableau_patchright` is not there.
    """
    import ast
    import pathlib as _p

    root = _p.Path(__file__).resolve().parent
    offenders = []
    for path in sorted(root.glob("*.py")):
        if path.name.startswith("test_") or path.name == "sessions.py":
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom):
                continue
            if node.module == "automations.shared.tableau_patchright" and any(
                    a.name == "ownerville_session" for a in node.names):
                offenders.append("%s:%d" % (path.name, node.lineno))
    assert not offenders, (
        "these open the Hub's OwnerVille session directly instead of "
        "sessions.session_anywhere: " + ", ".join(offenders))


def test_a_debugging_flag_cannot_put_a_browser_on_an_owners_screen(monkeypatch):
    """`--show` is a flag for looking at a Lucy. On an office's own computer
    whether a window opens is the session's call and nobody else's -- it opens
    one only when a sign-in genuinely needs it, and hides it."""
    seen = {}
    monkeypatch.setattr(F, "on_office_machine", lambda k="": True)
    import automations.icd_alerts.ov_session as OVS

    @contextlib.contextmanager
    def fake(**kw):
        seen.update(kw)
        yield "page"
    monkeypatch.setattr(OVS, "ownerville_here", fake)
    with OVA.session_anywhere("raf", headless=False, log=lambda *a: None):
        pass
    assert seen.get("headless") is True, \
        "headless=False from a caller must not reach an office machine"


def test_show_still_works_on_a_lucy(monkeypatch):
    seen = {}
    monkeypatch.setattr(F, "on_office_machine", lambda k="": False)
    import automations.shared.tableau_patchright as TP

    @contextlib.contextmanager
    def fake(**kw):
        seen.update(kw)
        yield "page"
    monkeypatch.setattr(TP, "ownerville_session", fake)
    with OVA.session_anywhere("", headless=False, log=lambda *a: None):
        pass
    assert seen.get("headless") is False


def test_the_sweep_opens_no_ownerville_of_its_own():
    """The job that lost its whole 30-minute wait at 08:00 on 2026-11-24,
    behind focus_office_att, captainship_drafts and a second copy of itself."""
    import ast
    import pathlib as _p
    path = (_p.Path(__file__).resolve().parents[1] / "obcl_ov_sweep" / "run.py")
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and any(
                a.name == "ownerville_session" for a in node.names):
            raise AssertionError(
                "obcl_ov_sweep/run.py:%d still opens the Hub session directly"
                % node.lineno)


# ----------------------------------------------- ApplicantStream, same shape

def test_an_office_machine_reads_its_own_applicantstream(monkeypatch):
    """Their recruiting calendar, their Retention Report, their login -- read
    in the Chrome the push already signs in, because a sign-in proven in some
    other browser proves nothing about the one the scheduled reads use."""
    seen = []
    monkeypatch.setattr(F, "on_office_machine", lambda k="": True)
    import automations.icd_onboarding.eco_steps as ES
    monkeypatch.setattr(ES, "appstream_here", lambda **kw: _fake("office", seen))
    with OVA.appstream_anywhere("raf", log=lambda *a: None) as app:
        assert app == "office"
    assert seen == ["office"]


def test_a_lucy_keeps_the_warm_console(monkeypatch):
    seen = []
    monkeypatch.setattr(F, "on_office_machine", lambda k="": False)
    import automations.applicant_tracker.applicantstream as AS
    monkeypatch.setattr(AS, "session", lambda: _fake("hub", seen))
    with OVA.appstream_anywhere("raf", log=lambda *a: None) as app:
        assert app == "hub"
    assert seen == ["hub"]


def test_the_hub_applicantstream_import_is_inside_its_branch():
    """`shared.tableau_patchright` is what `applicantstream.session` reaches
    for, and it cannot ship -- so an office machine must never get there."""
    import inspect
    src = inspect.getsource(OVA.appstream_anywhere)
    at_office = src.index("appstream_here")
    at_hub = src.index("applicant_tracker.applicantstream")
    assert at_office < at_hub
    assert "return" in src[at_office:at_hub]


def test_the_seed_and_the_no_shows_walk_both_go_through_it():
    """Both read ApplicantStream, and both are steps whose source is the
    office's own."""
    import inspect
    # Both bodies live in `eco_steps` -- `run`'s names are delegates.
    from automations.icd_onboarding import eco_steps as ES
    for fn in (ES.seed, ES.from_no_shows):
        src = inspect.getsource(fn)
        assert "appstream_anywhere" in src, fn.__name__


def test_nothing_on_the_board_opens_the_warm_console_directly():
    """The same invariant the OwnerVille side has: an opening that reaches for
    the Hub session is a line that breaks outright on an office machine."""
    import ast
    import pathlib as _p
    root = _p.Path(__file__).resolve().parent
    offenders = []
    for path in sorted(root.glob("*.py")):
        if path.name.startswith("test_") or path.name == "sessions.py":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and \
                    node.module == "automations.applicant_tracker.applicantstream" \
                    and any(a.name == "session" for a in node.names):
                offenders.append("%s:%d" % (path.name, node.lineno))
    assert not offenders, (
        "these open the Hub's ApplicantStream console directly instead of "
        "sessions.appstream_anywhere: " + ", ".join(offenders))


def test_the_apex_job_reads_the_calendar_through_it_too():
    """`apex_week` runs on the OFFICE's machine (Megan, 2026-11-11: "apex has
    to run on the ECO machine since it's that ICDs independent login"), so the
    warm console was the one line in that job which could not resolve where it
    actually runs."""
    import inspect
    from automations.apex_new_starts import eco_run as ECO
    src = inspect.getsource(ECO.run_week)
    assert "appstream_anywhere" in src
    assert "from automations.applicant_tracker.applicantstream import session" \
        not in src


def test_nothing_that_runs_on_an_office_machine_opens_the_warm_console():
    """The invariant now covers the Apex job as well as the board -- it ships
    to those machines, so a direct reach there is a line that breaks outright.
    """
    import ast
    import pathlib as _p
    root = _p.Path(__file__).resolve().parents[1]
    offenders = []
    for rel in ("icd_onboarding", "apex_new_starts"):
        for path in sorted((root / rel).glob("*.py")):
            if path.name.startswith("test_") or path.name == "sessions.py":
                continue
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.ImportFrom) and node.module == \
                        "automations.applicant_tracker.applicantstream" and any(
                            a.name == "session" for a in node.names):
                    offenders.append("%s/%s:%d" % (rel, path.name, node.lineno))
    assert not offenders, (
        "these open the Hub's warm ApplicantStream console directly instead "
        "of sessions.appstream_anywhere: " + ", ".join(offenders))


# --- a held session is PROVED, not assumed ----------------------------------
# `page.is_closed()` is a local value Playwright sets when a close event
# arrives. A target already gone -- its browser quit, its CDP connection
# dropped, its renderer vanished without the event landing -- answers False,
# so the borrow check called it usable, handed it to the step, and the step
# died on its first real call with "Target page, context or browser has been
# closed". Measured on Raf's box on release .12, where the pass provably owned
# its own browser and this still happened, which is what ruled out every
# session-sharing explanation before it.


class _FakePage:
    def __init__(self, *, flag_closed=False, answers=True):
        self._flag = flag_closed
        self._answers = answers
        self.asked = 0

    def is_closed(self):
        return self._flag

    def evaluate(self, _expr):
        self.asked += 1
        if not self._answers:
            raise RuntimeError("Target page, context or browser has been closed")
        return 1

    def locator(self, _sel):
        # The probe asks a locator count too -- `evaluate` answering proved
        # nothing on Raf's box (.14).
        answers = self._answers
        class _Loc:
            def count(self_inner):
                if not answers:
                    raise RuntimeError("Target page, context or browser "
                                       "has been closed")
                return 1
        return _Loc()


class _FakeApp:
    def __init__(self, page):
        self.page = page


def _hold(page):
    app = _FakeApp(page)
    OVA._HELD.clear()
    OVA._HELD["raf"] = {"app": app}
    return app


def test_a_live_held_page_is_still_borrowed():
    page = _FakePage()
    app = _hold(page)
    with OVA.appstream_anywhere("raf", log=lambda *a: None) as got:
        assert got is app
    assert page.asked == 1, "it has to actually ask the browser"


def test_a_page_whose_flag_lies_is_not_borrowed():
    """The flag says open; the browser cannot answer. Not usable."""
    page = _FakePage(flag_closed=False, answers=False)
    _hold(page)
    said = []
    # It falls through to open a fresh session, which needs a real machine --
    # so the proof is that it REFUSED the dead one and said so.
    with contextlib.suppress(Exception):
        with OVA.appstream_anywhere("raf", log=said.append):
            pass
    assert page.asked == 1
    assert any("no longer usable" in s for s in said), said


def test_a_session_with_no_page_is_still_borrowed():
    """Not a page we can ask about is not evidence of death."""
    class _NoPage:
        pass
    app = _NoPage()
    OVA._HELD.clear()
    OVA._HELD["raf"] = {"app": app}
    with OVA.appstream_anywhere("raf", log=lambda *a: None) as got:
        assert got is app


def test_the_borrow_check_is_a_round_trip():
    import inspect
    src = inspect.getsource(OVA)
    assert 'app.page.evaluate("1")' in src
    assert "is_closed() is not True" not in src, "the flag check came back"


# --- the hand-over boundaries are MEASURED ----------------------------------
# The seed's page answers `evaluate` inside the opener and is dead when the
# step reads it, with only two context managers in between. These probes name
# which hand-over it does not survive, so the next release is a fix and not a
# fourteenth guess.


def test_a_live_page_is_reported_as_answering():
    from automations.icd_onboarding.eco_steps import _page_answers
    said = []
    assert _page_answers(_FakePage(), "somewhere", said.append) is True
    assert any("answers at somewhere" in s for s in said), said


def test_a_dead_page_is_named_with_where_it_was_asked():
    from automations.icd_onboarding.eco_steps import _page_answers
    said = []
    assert _page_answers(_FakePage(answers=False), "the hand-over",
                         said.append) is False
    assert any("ALREADY GONE at the hand-over" in s for s in said), said


def test_it_reports_what_the_page_said_on_its_way_out():
    """`appstream_here` parks crash/close events on `_went_away` and nothing
    has ever read them out. A renderer CRASH and a CLOSE are the same
    TargetClosedError to a caller and want different fixes."""
    from automations.icd_onboarding.eco_steps import _page_answers

    class _App:
        def __init__(self):
            self.page = _FakePage(answers=False)
            self._went_away = ["the page's renderer CRASHED"]

    said = []
    assert _page_answers(_App(), "funnel 2", said.append) is False
    assert any("renderer CRASHED" in s for s in said), said


def test_it_says_when_nothing_was_reported():
    from automations.icd_onboarding.eco_steps import _page_answers
    said = []
    _page_answers(_FakePage(answers=False), "funnel 2", said.append)
    assert any("said nothing" in s for s in said), said


def test_no_page_is_not_reported_as_dead():
    """Still True by default -- a thing with no page is not evidence of death,
    and the three call sites that only log must never fail a step.

    IT NO LONGER DOES IT SILENTLY. `said == []` was the old contract, and the
    quiet was the bug: on funnel 11280 this branch answered "fine" about a
    page it could not reach and left no line behind, so there was nothing to
    find from the far side of the relay. A caller deciding whether to revive
    passes `unknown=False` -- see the tests at the end of this file.
    """
    from automations.icd_onboarding.eco_steps import _page_answers
    said = []
    assert _page_answers(None, "anywhere", said.append) is True
    assert said, "the branch is no longer silent"


def test_the_probe_never_raises():
    """It is instrumentation. It must not be able to fail a step."""
    from automations.icd_onboarding.eco_steps import _page_answers

    class _Explodes:
        @property
        def page(self):
            raise RuntimeError("boom")

        def evaluate(self, _e):
            raise RuntimeError("boom")

    _page_answers(_Explodes(), "x", lambda *a: None)


# --- one funnel never costs the next ----------------------------------------
# Raf's office onboards through TWO funnels. Measured on his box over .17-.19,
# the first funnel's own work ends with the page explicitly CLOSED and its
# context CLOSED, Chrome still alive, the pass the browser's only client. Who
# closes it is still open; the second funnel does not wait for that answer.


def test_reviving_forgets_the_dead_session():
    page = _FakePage(answers=False)
    app = _hold(page)
    opened = []

    @contextlib.contextmanager
    def fresh(log=print):
        fresh_app = _FakeApp(_FakePage())
        opened.append(fresh_app)
        yield fresh_app

    import automations.icd_onboarding.eco_steps as ES
    with mock.patch.object(F, "on_office_machine", return_value=True), \
         mock.patch.object(ES, "appstream_here", fresh):
        got = OVA.revive_appstream("raf", log=lambda *a: None)
    assert got is opened[0], "it must hand back the FRESH driver"
    assert got is not app
    assert OVA._HELD["raf"]["app"] is got, "and hold the fresh one"


def test_reviving_closes_the_one_it_drops():
    closed = []
    OVA._HELD.clear()
    OVA._HELD["raf"] = {"app": _FakeApp(_FakePage(answers=False)),
                        "close": lambda: closed.append(True)}

    @contextlib.contextmanager
    def fresh(log=print):
        yield _FakeApp(_FakePage())

    import automations.icd_onboarding.eco_steps as ES
    with mock.patch.object(F, "on_office_machine", return_value=True), \
         mock.patch.object(ES, "appstream_here", fresh):
        OVA.revive_appstream("raf", log=lambda *a: None)
    assert closed == [True], "the dead session must be let go of"


def test_a_close_that_fails_does_not_stop_the_revive():
    OVA._HELD.clear()

    def _boom():
        raise RuntimeError("already gone")

    OVA._HELD["raf"] = {"app": _FakeApp(_FakePage(answers=False)),
                        "close": _boom}

    @contextlib.contextmanager
    def fresh(log=print):
        yield _FakeApp(_FakePage())

    import automations.icd_onboarding.eco_steps as ES
    with mock.patch.object(F, "on_office_machine", return_value=True), \
         mock.patch.object(ES, "appstream_here", fresh):
        got = OVA.revive_appstream("raf", log=lambda *a: None)
    assert got is not None


def test_the_seed_revives_rather_than_failing_the_second_funnel():
    import inspect
    from automations.icd_onboarding import eco_steps as ES
    src = inspect.getsource(ES.seed)
    assert "revive_appstream" in src
    # guarded on the probe, so a healthy funnel never pays a cold start
    assert "if not _page_answers(app" in src


def test_the_training_calendar_revives_too_rather_than_losing_the_funnel():
    """Raf's box, 2026-12-07: funnel 11280's Retention row read fine, the page
    went between it and the training calendar, and the walk answered
    "unreadable (TargetClosedError)" -- so all 68 of that funnel's people kept
    the week's Sunday as their Start instead of their real day. The recovery
    was only at the funnel boundary, so the funnel it happened TO never
    retried. One probe before the walk and one retry after it."""
    import inspect
    from automations.icd_onboarding import eco_steps as ES
    src = inspect.getsource(ES.seed)
    probe = src.find("before the training calendar")
    walk = src.find("fdot.week_rows")
    assert probe != -1, "the walk must be probed before it is attempted"
    assert probe < walk, "the probe has to come before the first walk"
    after = src[walk:]
    assert "revive_appstream" in after and "select_office(account)" in after, \
        "a fresh session is on no funnel -- select it again before re-reading"
    # AND ONLY FOR A DEAD PAGE. A walk that failed on its own terms fails
    # again on a fresh page, for seven more page loads and the same answer.
    assert "if _page_answers(app" in after and "raise" in after


# --- reattaching is not a recovery when the CONTEXT has gone ----------------
# Measured on Raf's box, release 2026.12.05.1, after funnel 1's work:
#   SAME CHROME; context pages=0; browser connected=False contexts=0;
#   chrome pids at the start [63161 ... 63206], now [the same nine]
# Chrome alive, processes untouched, NO contexts -- something closed the
# persistent context, which takes the profile's only window with it. A fresh
# connect to that Chrome gets the same nothing.


def test_forgetting_the_board_chrome_lets_the_next_pass_relaunch_it():
    from automations.icd_onboarding import eco_steps as ES
    ES._BOARD_CHROME_FRESH = True
    ES.forget_board_chrome()
    assert ES._BOARD_CHROME_FRESH is False


def test_reviving_on_an_office_machine_asks_for_a_fresh_chrome():
    from automations.icd_onboarding import eco_steps as ES
    ES._BOARD_CHROME_FRESH = True
    OVA._HELD.clear()
    OVA._HELD["raf"] = {"app": _FakeApp(_FakePage(answers=False))}

    @contextlib.contextmanager
    def fresh(log=print):
        yield _FakeApp(_FakePage())

    with mock.patch.object(F, "on_office_machine", return_value=True), \
         mock.patch.object(ES, "appstream_here", fresh):
        OVA.revive_appstream("raf", log=lambda *a: None)
    assert ES._BOARD_CHROME_FRESH is False, \
        "the revive must ask for a relaunch, not a reattach"


def test_reviving_elsewhere_leaves_the_board_chrome_alone():
    """On a Lucy the session is the warm shared console -- not ours to quit."""
    from automations.icd_onboarding import eco_steps as ES
    ES._BOARD_CHROME_FRESH = True
    OVA._HELD.clear()
    OVA._HELD["raf"] = {"app": _FakeApp(_FakePage(answers=False))}

    @contextlib.contextmanager
    def warm():
        yield _FakeApp(_FakePage())

    with mock.patch.object(F, "on_office_machine", return_value=False), \
         mock.patch("automations.applicant_tracker.applicantstream.session",
                    warm):
        OVA.revive_appstream("raf", log=lambda *a: None)
    assert ES._BOARD_CHROME_FRESH is True


def test_a_page_it_cannot_ask_is_a_page_worth_replacing():
    """`unknown=False` is for a caller deciding whether to open a fresh
    session, and it is the hole that cost funnel 11280 its whole calendar on
    Raf's box (2026-12-07).

    The Retention row read fine, the walk died with TargetClosedError, and the
    retry asked `_page_answers` -- which could not reach the page, answered
    "fine" and SAID NOTHING, so the recovery never ran and 68 people kept the
    week's Sunday as their Start.
    """
    from automations.icd_onboarding.eco_steps import _page_answers
    said = []
    assert _page_answers(None, "the training calendar", said.append,
                         unknown=False) is False
    assert said, "the branch that went quiet now says something"
    assert any("no board page to ask" in s for s in said), said


def test_instrumentation_still_assumes_fine_when_it_cannot_ask():
    """The three call sites that only LOG must never be able to fail a step,
    so the default is unchanged."""
    from automations.icd_onboarding.eco_steps import _page_answers
    said = []
    assert _page_answers(None, "a hand-over", said.append) is True
    assert said, "but it is no longer silent about it"


def test_every_deciding_call_site_passes_unknown_false():
    """Pinned on the source: a new revive point that forgets `unknown=False`
    is a new silent "the page is fine" on a page nobody can ask."""
    import inspect
    import re
    from automations.icd_onboarding import eco_steps as ES
    src = inspect.getsource(ES)
    # every `if [not] _page_answers(...)` -- the ones whose answer is a branch
    for m in re.finditer(r"if (?:not )?_page_answers\((.*?)\):", src, re.S):
        assert "unknown=False" in m.group(1), \
            "a deciding call site without unknown=False: %s" % \
            " ".join(m.group(1).split())[:120]
