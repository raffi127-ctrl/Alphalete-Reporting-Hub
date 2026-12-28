"""Nobody comes off the phone before their second round (Eve, 2026-12-26).

The adds dated people by the day the second round was BOOKED, so the 7pm pass
took them out that same night, before the interview.

    python -m pytest -q automations/second_round_contacts/test_interview_day.py
"""
from __future__ import annotations

import datetime as dt

from automations.second_round_contacts import config as C
from automations.second_round_contacts import rules
from automations.second_round_contacts import run as RUN

BOOKED = dt.date(2026, 12, 23)          # a Wednesday
A = {"first_name": "Ada", "last_name": "Fournier", "phone": "2145550101", "email": ""}
K = "p:2145550101"


class _FakeSession:
    def __enter__(self):
        return object()

    def __exit__(self, *a):
        return False


def _evening(monkeypatch, today, held=None, broken=False, entry=None):
    """One evening pass over somebody booked on BOOKED and not marked BOB.
    `held` = the days "Total Second Interviews" lists them on."""
    entry = entry or {"status": "tracked", "second_round": BOOKED.isoformat(),
                      "display": "Ada Fournier", "resourceName": "people/c1",
                      "first_name": "Ada", "last_name": "Fournier"}

    def lists(app, office, labels, days):
        assert tuple(labels) == (C.LABEL_HELD,)
        if broken:
            raise RuntimeError("page did not load")
        return [(C.LABEL_HELD, d, A) for d in (held or []) if d in days]
    monkeypatch.setattr(RUN, "read_lists", lists)
    monkeypatch.setattr(RUN.S, "load", lambda: {"a@x.com": {K: entry}})
    monkeypatch.setattr(RUN.S, "save", lambda st: None)
    monkeypatch.setattr(RUN, "gather_facts",
                        lambda *a, **k: ({K: {}}, {C.EVENING_KEEPER}))
    monkeypatch.setattr(RUN.K, "service", lambda a: object())
    monkeypatch.setattr(RUN.K, "ensure_group", lambda *a, **k: {})
    monkeypatch.setattr(RUN.K, "still_exists", lambda svc, rn: True)
    gone = []
    monkeypatch.setattr(RUN.K, "delete", lambda svc, rn: gone.append(rn))
    monkeypatch.setattr("automations.applicant_tracker.applicantstream.session",
                        lambda *a, **k: _FakeSession())
    o = type("O", (), {"owner": "Raf", "label": "Raf", "account": "a@x.com",
                       "offices": ["11280"], "ov_campaign": "RES-AT&T",
                       "active": True})()
    failed = RUN.run_audit([o], write=True, ownerville=False, evening=True, today=today)
    return gone, entry, failed


def test_booked_today_for_later_this_week_stays(monkeypatch):
    gone, entry, failed = _evening(monkeypatch, BOOKED, [dt.date(2026, 12, 26)])
    assert gone == [] and not failed
    assert entry["second_round"] == "2026-12-26"


def test_booked_for_next_week_stays(monkeypatch):
    """Not on this week's list at all: the day is not known, so nobody acts."""
    gone, entry, failed = _evening(monkeypatch, BOOKED, [])
    assert gone == [] and not failed
    assert "interview" not in entry


def test_the_night_of_the_interview_still_removes(monkeypatch):
    gone, entry, _ = _evening(monkeypatch, dt.date(2026, 12, 26), [dt.date(2026, 12, 26)])
    assert gone == ["people/c1"]
    assert entry["removed_by"] == rules.EVENING


def test_moved_to_a_later_day_stays(monkeypatch):
    gone, entry, _ = _evening(monkeypatch, BOOKED, [BOOKED, dt.date(2026, 12, 24)])
    assert gone == []
    assert entry["interview"] == "2026-12-24"


def test_an_unread_list_removes_nobody_and_says_so(monkeypatch):
    gone, _, failed = _evening(monkeypatch, BOOKED, broken=True)
    assert gone == [] and failed == 1


def test_week_rule_waits_longer_while_the_day_is_unknown():
    e = {"status": "tracked", "second_round": BOOKED.isoformat()}
    f = {"interview_unknown": True}
    assert rules.decide(e, f, BOOKED + dt.timedelta(days=8))[0] == rules.WAIT
    assert rules.decide(e, {}, BOOKED + dt.timedelta(days=8))[0] == rules.DELETE
    assert rules.decide(e, f, BOOKED + dt.timedelta(
        days=C.NOT_HIRED_UNKNOWN_DAYS))[0] == rules.DELETE


def test_the_week_read_is_the_one_on_screen():
    w = RUN.interview_week(BOOKED)
    assert (w[0], w[-1]) == (dt.date(2026, 12, 20), dt.date(2026, 12, 26))


def _adds(monkeypatch, today, removed, held, live=None):
    """One adds pass over somebody the audit took out on `removed`."""
    st = {"a@x.com": {K: {"status": "removed", "removed": removed,
                          "reason": "not marked BOB", "second_round": removed}}}
    monkeypatch.setattr(RUN, "read_lists", lambda *a: [(C.LABEL_HELD, d, A) for d in held])
    monkeypatch.setattr(RUN.S, "load", lambda: st)
    monkeypatch.setattr(RUN.S, "save", lambda s: None)
    monkeypatch.setattr(RUN.K, "has_token", lambda a: True)
    monkeypatch.setattr(RUN.K, "service", lambda a: object())
    monkeypatch.setattr(RUN.K, "existing_index", lambda svc: (live or {}, {}))
    monkeypatch.setattr(RUN.K, "ensure_group", lambda *a, **k: {})
    made = []
    monkeypatch.setattr(RUN.K, "create",
                        lambda svc, group, a, **k: made.append(k["display"]) or "people/new")
    monkeypatch.setattr("automations.applicant_tracker.applicantstream.session",
                        lambda *a, **k: _FakeSession())
    o = type("O", (), {"owner": "Raf", "account": "a@x.com",
                       "offices": ["11280"], "office": "11280"})()
    RUN.run_pass([o], [today], write=True, today=today)
    return made, st["a@x.com"][K]


MON = dt.date(2026, 12, 28)


def test_taken_out_before_an_interview_still_to_come_goes_back(monkeypatch):
    for day in (MON, MON + dt.timedelta(days=1)):
        made, entry = _adds(monkeypatch, MON, "2026-12-23", [day])
        assert len(made) == 1
        assert (entry["status"], entry["second_round"]) == ("tracked", day.isoformat())


def test_taken_out_the_night_of_the_interview_stays_out(monkeypatch):
    made, entry = _adds(monkeypatch, MON, MON.isoformat(), [MON])
    assert made == [] and entry["status"] == "removed"


def test_an_interview_already_past_brings_nobody_back(monkeypatch):
    made, _ = _adds(monkeypatch, MON, "2026-12-23", [MON - dt.timedelta(days=1)])
    assert made == []


def test_already_on_the_phone_is_not_doubled(monkeypatch):
    made, _ = _adds(monkeypatch, MON, "2026-12-23", [MON], live={"2145550101": "Ada"})
    assert made == []
