"""probe(): with OwnerVille's owner switcher gone, the owner's own office is
reached through Office Access -> View, and every campaign there is searched.

2026-12-13: the probe for Algemar only ever read the home office (switcher
"NOT on this page"), so it could not say where his starters are.

    python -m pytest -q automations/second_round_contacts/test_ov_probe_inside.py
"""
from __future__ import annotations

import contextlib
import sys
import types

from automations.second_round_contacts import ownerville as OV


class _Opts:
    def __init__(self, labels):
        self.labels = labels

    def all_inner_texts(self):
        return list(self.labels)


class _Select:
    def __init__(self, labels):
        self.labels = labels

    def locator(self, _sel):
        return _Opts(self.labels)


def test_no_switcher_goes_inside_and_reads_every_campaign(monkeypatch):
    state = {"inside": False, "camp": None}
    log = []
    home = ["RES-AT&T", "Charter"]
    theirs = ["RES-AT&T", "Fiber EP"]

    @contextlib.contextmanager
    def fake_session(**_kw):
        yield object()

    monkeypatch.setitem(sys.modules, "automations.digi_docs.ownerville",
                        types.SimpleNamespace(session=fake_session))
    monkeypatch.setattr(OV, "_visible_selects", lambda page: [])
    monkeypatch.setattr(OV, "_owner_switch", lambda page: (None, "", []))

    def fake_open(page, camp):
        state["camp"] = camp

    def fake_enter(page, owner, log=print):
        state["inside"] = True
        return True

    monkeypatch.setattr(OV, "_open_progress", fake_open)
    monkeypatch.setattr(OV, "_enter_office", fake_enter)
    import automations.headshots.ov_upload as U
    monkeypatch.setattr(U, "_campaign_select",
                        lambda page: _Select(theirs if state["inside"] else home))
    monkeypatch.setattr(OV, "progress_for", lambda page, n:
                        100 if state["inside"] and state["camp"] == "Fiber EP" else None)
    import automations.focus_office_att.run_all_owners as RA
    monkeypatch.setattr(RA, "_exit_impersonation",
                        lambda page: state.__setitem__("inside", False))

    OV.probe({"Algemar Kennel": ["Aalya Vasquez"]}, log=log.append)

    text = "\n".join(log)
    assert "[as-is / Charter] 0 of 1" in text
    assert "[inside] campaigns: RES-AT&T | Fiber EP" in text
    assert "[inside / Fiber EP] 1 of 1 found ['Aalya Vasquez=100']" in text
    assert state["inside"] is False, "left the office again"


def test_release_asks_again_at_home_for_names_not_found_inside(monkeypatch):
    """--release-brake: a name the owner's own office doesn't know is asked
    again in the home office (Algemar's starters onboard there, 12/13)."""
    state = {"inside": False}
    home = {"Cristian Cisneros": 81}
    asked_home = []

    @contextlib.contextmanager
    def fake_session(**_kw):
        yield object()

    def fake_progress(page, n):
        if state["inside"]:
            if n == "Broke Inside":
                raise TimeoutError
            return None
        asked_home.append(n)
        return home.get(n)

    monkeypatch.setitem(sys.modules, "automations.digi_docs.ownerville",
                        types.SimpleNamespace(session=fake_session))
    monkeypatch.setattr(OV, "_open_progress", lambda page, camp: None)
    monkeypatch.setattr(OV, "_enter_office",
                        lambda page, owner, log=print: state.__setitem__("inside", True) or True)
    monkeypatch.setattr(OV, "progress_for", fake_progress)
    import automations.focus_office_att.run_all_owners as RA
    monkeypatch.setattr(RA, "_exit_impersonation",
                        lambda page: state.__setitem__("inside", False))

    errors = set()
    out = OV.progress_many({}, log=lambda *_: None, errors=errors, inside={
        "Algemar Kennel": ("RES-AT&T", ["Cristian Cisneros", "Nobody Anywhere", "Broke Inside"])})

    assert out["Cristian Cisneros"] == 81            # found at home: kept
    assert out["Nobody Anywhere"] is None            # asked in both places: unknown
    assert "Nobody Anywhere" not in errors
    assert "Broke Inside" in errors                  # couldn't ask inside: kept
    assert asked_home == ["Cristian Cisneros", "Nobody Anywhere"]


def test_home_page_failing_keeps_everyone_it_could_not_recheck(monkeypatch):
    state = {"inside": False}

    @contextlib.contextmanager
    def fake_session(**_kw):
        yield object()

    def fake_open(page, camp):
        if not state["inside"]:
            raise TimeoutError

    monkeypatch.setitem(sys.modules, "automations.digi_docs.ownerville",
                        types.SimpleNamespace(session=fake_session))
    monkeypatch.setattr(OV, "_open_progress", fake_open)
    monkeypatch.setattr(OV, "_enter_office",
                        lambda page, owner, log=print: state.__setitem__("inside", True) or True)
    monkeypatch.setattr(OV, "progress_for", lambda page, n: None)
    import automations.focus_office_att.run_all_owners as RA
    monkeypatch.setattr(RA, "_exit_impersonation",
                        lambda page: state.__setitem__("inside", False))

    errors = set()
    OV.progress_many({}, log=lambda *_: None, errors=errors,
                     inside={"Algemar Kennel": ("RES-AT&T", ["A B", "C D"])})
    assert errors == {"A B", "C D"}


def test_an_office_that_wont_open_is_asked_at_home(monkeypatch):
    """Kareem 12/14: no office under his name in OwnerVille, so nobody was
    asked anywhere and the release refused. Now home answers for him."""
    asked = []

    @contextlib.contextmanager
    def fake_session(**_kw):
        yield object()

    monkeypatch.setitem(sys.modules, "automations.digi_docs.ownerville",
                        types.SimpleNamespace(session=fake_session))
    monkeypatch.setattr(OV, "_open_progress", lambda page, camp: None)
    monkeypatch.setattr(OV, "_enter_office", lambda page, owner, log=print: False)
    monkeypatch.setattr(OV, "progress_for",
                        lambda page, n: asked.append(n) or (88 if n == "Start One" else None))
    import automations.focus_office_att.run_all_owners as RA
    monkeypatch.setattr(RA, "_exit_impersonation", lambda page: None)

    errors = set()
    out = OV.progress_many({}, log=lambda *_: None, errors=errors,
                           inside={"Kareem Abdul-Sultan": ("RES-AT&T", ["Start One", "No Hire"])})
    assert asked == ["Start One", "No Hire"]
    assert out == {"Start One": 88, "No Hire": None}
    assert errors == set()
