"""--release-brake: the brake let through ONCE, by hand, past OwnerVille.

2026-12-07: from 12/1 the brake held Omar, Vincent, Algemar and Hasan every
night -- the backlog the 11/30 put-back returned is bigger than 25% of their
lists, so it read as "a bad read" for ever and the 7pm pass failed daily.
Releasing it removes only people OwnerVille was asked about and does not know.

    python -m pytest -q automations/second_round_contacts/test_release_brake.py
"""
from __future__ import annotations

import datetime as dt

from automations.second_round_contacts import config as C
from automations.second_round_contacts import run as RUN

TODAY = dt.date(2026, 12, 7)
OLD = (TODAY - dt.timedelta(days=14)).isoformat()


entered = []


class _FakeSession:
    def __enter__(self):
        return object()

    def __exit__(self, *a):
        return False


def _owner():
    return type("O", (), {"owner": "Omar", "label": "Omar", "account": "o@x.com",
                          "offices": ["24232"], "ov_campaign": "RES-AT&T",
                          "active": True})()


def _setup(monkeypatch, ov_answers, ov_errors=(), obcl=frozenset(), recent=0):
    """20 people the 7-day rule wants off + 2 who started (the control).
    The first `recent` of the 20 had their second round 8 days ago."""
    entries, facts = {}, {}
    for i in range(20):
        k = "p:old%d" % i
        entries[k] = {"status": "tracked", "second_round": OLD,
                      "display": "Old%d X" % i, "resourceName": "people/%d" % i,
                      "first_name": "Old%d" % i, "last_name": "X",
                      "phone": "55501000%02d" % i}
        if i < recent:
            entries[k]["second_round"] = (TODAY - dt.timedelta(days=8)).isoformat()
        facts[k] = {}
    started = TODAY - dt.timedelta(days=3)
    for i in range(2):
        k = "p:start%d" % i
        entries[k] = {"status": "tracked", "second_round": OLD,
                      "display": "Start%d Y" % i, "resourceName": "people/s%d" % i,
                      "first_name": "Start%d" % i, "last_name": "Y"}
        facts[k] = {"offered": started, "ns_sched": started, "ns_showed": started}
    monkeypatch.setattr(RUN.S, "load", lambda: {"o@x.com": entries})
    monkeypatch.setattr(RUN.S, "save", lambda st: None)
    monkeypatch.setattr(RUN, "confirm_days", lambda *a, **k: True)
    monkeypatch.setattr(RUN, "gather_facts",
                        lambda *a, **k: (facts, {C.EVENING_KEEPER, "offered"}))
    monkeypatch.setattr(RUN.K, "service", lambda a: object())
    monkeypatch.setattr(RUN.K, "ensure_group", lambda *a, **k: {})
    monkeypatch.setattr(RUN.K, "still_exists", lambda svc, rn: True)
    gone = []
    monkeypatch.setattr(RUN.K, "delete", lambda svc, rn: gone.append(rn))
    monkeypatch.setattr("automations.applicant_tracker.applicantstream.session",
                        lambda *a, **k: _FakeSession())
    if obcl is None:
        def broken(today):
            raise RuntimeError("sheets down")
        monkeypatch.setattr(RUN, "_obcl_keys", broken)
    else:
        monkeypatch.setattr(RUN, "_obcl_keys", lambda today: set(obcl))
    asked = []
    entered.clear()

    def fake_many(by_campaign, log=print, errors=None, inside=None, **kw):
        out = {}
        groups = list(by_campaign.values())
        for owner, (camp, names) in (inside or {}).items():
            entered.append(owner)
            groups.append(names)
        for names in groups:
            for n in names:
                asked.append(n)
                out[n] = ov_answers.get(n)
                if n in ov_errors and errors is not None:
                    errors.add(n)
        return out
    from automations.second_round_contacts import ownerville as OV
    monkeypatch.setattr(OV, "progress_many", fake_many)
    return gone, asked


def test_without_the_flag_the_brake_still_holds(monkeypatch):
    gone, _ = _setup(monkeypatch, {"Start0 Y": 50})
    failed = RUN.run_audit([_owner()], write=True, today=TODAY)
    assert gone == []
    assert failed


def test_release_removes_only_who_ownerville_does_not_know(monkeypatch):
    gone, asked = _setup(monkeypatch, {"Start0 Y": 50, "Old0 X": 30},
                         ov_errors={"Old1 X"})
    failed = RUN.run_audit([_owner()], write=True, today=TODAY, release_brake=True)
    assert "Old5 X" in asked                     # every would-be removal was asked
    assert "people/0" not in gone                # OwnerVille knows them: hired
    assert "people/1" not in gone                # lookup failed: not removed
    assert len(gone) == 18
    assert not any(rn.startswith("people/s") for rn in gone)
    assert failed == 0


def test_no_release_when_ownerville_cant_see_the_office(monkeypatch):
    gone, _ = _setup(monkeypatch, {})            # not even the starters found
    failed = RUN.run_audit([_owner()], write=True, today=TODAY, release_brake=True)
    assert gone == []
    assert failed


def test_dry_release_removes_nobody(monkeypatch):
    gone, _ = _setup(monkeypatch, {"Start0 Y": 50})
    RUN.run_audit([_owner()], write=False, today=TODAY, release_brake=True)
    assert gone == []


def test_recent_second_rounds_wait_for_the_nightly_cleanup(monkeypatch):
    gone, asked = _setup(monkeypatch, {"Start0 Y": 50}, recent=3)
    RUN.run_audit([_owner()], write=True, today=TODAY, release_brake=True)
    assert not {"people/0", "people/1", "people/2"} & set(gone)
    assert "Old0 X" not in asked                 # not even looked up
    assert len(gone) == 17


def test_anyone_on_the_obcl_stays(monkeypatch):
    gone, _ = _setup(monkeypatch, {"Start0 Y": 50},
                     obcl={"p:5550100004", "n:old7 x"})
    RUN.run_audit([_owner()], write=True, today=TODAY, release_brake=True)
    assert "people/4" not in gone                # by phone
    assert "people/7" not in gone                # by name
    assert len(gone) == 18


def test_unreadable_obcl_releases_nobody(monkeypatch):
    gone, _ = _setup(monkeypatch, {"Start0 Y": 50}, obcl=None)
    failed = RUN.run_audit([_owner()], write=True, today=TODAY, release_brake=True)
    assert gone == []
    assert failed


def test_released_owner_is_looked_up_inside_their_own_office(monkeypatch):
    gone, asked = _setup(monkeypatch, {"Start0 Y": 50})
    RUN.run_audit([_owner()], write=True, today=TODAY, release_brake=True)
    assert entered == ["Omar"]                    # Office Access -> View
    assert asked.count("Start0 Y") == 1           # control asked once, inside
    assert len(gone) == 20


def test_release_min_days_lets_an_8_day_cohort_through(monkeypatch):
    """Megan 12/14, "clear them now": Vincent's and Algemar's 12/5 cohort
    (9 days) kept the brake on every night, because the release left anyone
    under 14 days to the nightly cleanup the brake was holding."""
    monkeypatch.setattr(RUN, "RELEASE_MIN_DAYS", RUN.RELEASE_MIN_DAYS)
    assert RUN.set_release_min_days(7) == 7
    gone, _ = _setup(monkeypatch, {"Start0 Y": 50}, recent=3)
    RUN.run_audit([_owner()], write=True, today=TODAY, release_brake=True)
    assert {"people/0", "people/1", "people/2"} <= set(gone)
    assert len(gone) == 20


def test_release_min_days_never_goes_under_the_nightly_rule(monkeypatch):
    monkeypatch.setattr(RUN, "RELEASE_MIN_DAYS", RUN.RELEASE_MIN_DAYS)
    assert RUN.set_release_min_days(2) == C.NOT_HIRED_DAYS
