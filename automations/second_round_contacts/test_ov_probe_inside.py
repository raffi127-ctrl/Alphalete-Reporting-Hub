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
