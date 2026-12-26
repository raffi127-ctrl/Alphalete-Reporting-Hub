"""A read that found nobody must never be read as "nobody qualifies".

2026-11-22, on Raf's own office -- which certainly marks BOB, with 5 hired
on his list and the 6pm nudge running off those marks:

    lists with anybody on them: NONE — the read found nobody at all,
    on any list, for any day

His list carried 155 removals and Cyrus's 91, almost all of them the 7-day
"not hired / left as a message" rule, bunched on a few days (57 on 11/19,
53 on 11/20). That is the shape of a blank read, not of a fortnight of
candidates saying no.

The guard for this existed and covered the EVENING pass only.
"""
from __future__ import annotations

import datetime as dt

from automations.second_round_contacts import config as C
from automations.second_round_contacts import rules


TODAY = dt.date(2026, 11, 22)


def _tracked(second_round="2026-11-11"):
    return {"status": "tracked", "second_round": second_round,
            "display": "Ada Fournier (2R 11/11)"}


def test_blank_facts_delete_somebody_on_the_daytime_pass():
    """The rule itself is right -- this is what it does with no facts, and
    why a blank read must never reach it."""
    verdict, why = rules.decide(_tracked(), {}, TODAY, evening=False)
    assert verdict == rules.DELETE
    assert "not hired" in why


def test_a_week_old_second_round_is_still_safe():
    """The rule waits 7 days, so the damage is to everybody OLDER than
    that -- which on a weekly cycle is most of the list."""
    recent = _tracked(second_round=(TODAY - dt.timedelta(days=2)).isoformat())
    verdict, _why = rules.decide(recent, {}, TODAY, evening=False)
    assert verdict != rules.DELETE


def test_the_evening_keeper_is_not_the_whole_read():
    """Why the old guard did not catch this: it asked whether ONE label came
    back, and only on the evening pass. The daytime rule reads the others."""
    assert C.EVENING_KEEPER in C.AUDIT_LABELS
    assert len(C.AUDIT_LABELS) > 1, (
        "the daytime rule reads offered / scheduled / showed too, so a guard "
        "on the keeper alone cannot speak for the read")


def test_the_lookback_is_wide_enough_that_blank_means_blank():
    """35 days back: a second round inside the 7-day rule's reach is always
    inside the window, so an empty read is never just a short window."""
    assert C.AUDIT_LOOKBACK_DAYS > C.NOT_HIRED_DAYS * 2


def test_dry_run_beats_write(monkeypatch, capsys):
    """The schedule handle's base_args are ['--write'] and `lucy rerun` only
    appends, so without this there is no way to ask the fleet for a dry pass
    of a job that deletes contacts off people's phones."""
    from automations.second_round_contacts import run as RUN

    seen = {}
    owner = RUN.R.parse_rows([C.ROSTER_HEADERS,
                              ["Raf", "11280", "r@x.com", "Yes",
                               "", "", "", "", ""]])[0]
    monkeypatch.setattr(RUN.R, "open_tab", lambda *a, **k: None)
    monkeypatch.setattr(RUN.R, "read", lambda *a, **k: [owner])
    monkeypatch.setattr(RUN, "run_audit",
                        lambda owners, **kw: seen.setdefault("write", kw["write"]) or 0)
    RUN.main(["--write", "--audit", "--dry-run"])
    assert seen["write"] is False
    assert "--write ignored" in capsys.readouterr().out


# --------------------------------- give people back, take nobody off yet

def _audit_once(monkeypatch, restore_only):
    """One tracked person the rules want DELETED, with write on."""
    from automations.second_round_contacts import run as RUN

    entry = {"status": "tracked", "second_round": "2026-11-01",
             "display": "Ada Fournier (2R 11/1)", "resourceName": "people/c1",
             "first_name": "Ada", "last_name": "Fournier"}
    monkeypatch.setattr(RUN.S, "load",
                        lambda: {"a@x.com": {"p:5550100001": entry}})
    monkeypatch.setattr(RUN.S, "save", lambda st: None)
    monkeypatch.setattr(RUN, "confirm_days", lambda *a, **k: True)
    monkeypatch.setattr(RUN, "gather_facts",
                        lambda *a, **k: ({"p:5550100001": {}},
                                         {C.EVENING_KEEPER}))
    monkeypatch.setattr(RUN.K, "service", lambda a: object())
    monkeypatch.setattr(RUN.K, "ensure_group", lambda *a, **k: {})
    monkeypatch.setattr("automations.applicant_tracker.applicantstream.session",
                        lambda *a, **k: _FakeSession())
    gone = []
    monkeypatch.setattr(RUN.K, "still_exists", lambda svc, rn: True)
    monkeypatch.setattr(RUN.K, "delete",
                        lambda svc, rn: gone.append(rn))
    o = type("O", (), {"owner": "Raf", "label": "Raf", "account": "a@x.com",
                       "offices": ["11280"], "ov_campaign": "RES-AT&T",
                       "active": True})()
    RUN.run_audit([o], write=True, ownerville=False,
                  restore_only=restore_only, today=dt.date(2026, 11, 22))
    return gone, entry


class _FakeSession:
    def __enter__(self):
        return object()

    def __exit__(self, *a):
        return False


def test_restore_only_deletes_nobody(monkeypatch):
    """The read was broken for weeks and right for an hour. A restore is a
    mark we can now see; a removal is an absence, and an absence is exactly
    what was wrong before."""
    gone, entry = _audit_once(monkeypatch, restore_only=True)
    assert gone == []
    assert entry["status"] == "tracked", "and the person is left tracked"


def test_without_it_the_removal_still_happens(monkeypatch):
    """So the flag is doing the work, not a broken fixture."""
    gone, entry = _audit_once(monkeypatch, restore_only=False)
    assert gone == ["people/c1"]
    assert entry["status"] == "removed"


# ------------------------- put back, but never a second card (2026-11-28)

def _put_back_once(monkeypatch, on_phone):
    """Nicholas Garcia: taken out at 7pm 11/25 for no BOB mark, then marked
    BOB later -- while the backfill (or a person) already put him back."""
    from automations.second_round_contacts import run as RUN

    entry = {"status": "removed", "second_round": "2026-11-25",
             "removed": "2026-11-25", "removed_by": "evening",
             "removed_rule": "evening", "reason": "not marked BOB",
             "display": "Nicholas Garcia (2R 11/25)", "resourceName": "people/old",
             "first_name": "Nicholas", "last_name": "Garcia",
             "phone": "2149895040", "email": "nicholasg914@gmail.com",
             "owner": "Raf", "office": "11280"}
    monkeypatch.setattr(RUN.S, "load", lambda: {"a@x.com": {"p:2149895040": entry}})
    monkeypatch.setattr(RUN.S, "save", lambda st: None)
    monkeypatch.setattr(RUN, "confirm_days", lambda *a, **k: True)
    monkeypatch.setattr(RUN, "gather_facts",
                        lambda *a, **k: ({"p:2149895040": {"bob": dt.date(2026, 11, 27)}},
                                         {C.EVENING_KEEPER}))
    monkeypatch.setattr(RUN.K, "service", lambda a: object())
    monkeypatch.setattr(RUN.K, "ensure_group", lambda *a, **k: {})
    monkeypatch.setattr(RUN.K, "card_index", lambda svc: on_phone)
    made = []
    monkeypatch.setattr(RUN.K, "create", lambda *a, **k: made.append(1) or "people/new")
    monkeypatch.setattr("automations.applicant_tracker.applicantstream.session",
                        lambda *a, **k: _FakeSession())
    o = type("O", (), {"owner": "Raf", "label": "Raf", "account": "a@x.com",
                       "offices": ["11280"], "ov_campaign": "RES-AT&T",
                       "active": True})()
    RUN.run_audit([o], write=True, ownerville=False, today=dt.date(2026, 11, 28))
    return made, entry


def test_put_back_adopts_a_card_already_on_the_phone(monkeypatch):
    made, entry = _put_back_once(monkeypatch, {"p:2149895040": "people/backfill"})
    assert made == [], "no second card for the same person"
    assert entry["resourceName"] == "people/backfill"
    assert entry["status"] == "kept", "a card this job did not make is never audited"


def test_put_back_still_creates_when_nobody_else_did(monkeypatch):
    made, entry = _put_back_once(monkeypatch, {})
    assert made == [1]
    assert entry["status"] == "tracked" and entry["resourceName"] == "people/new"


# ------------- a held office's blank BOB read is not a failure (2026-12-15)

def _evening_blank_bob(monkeypatch, held):
    """Kareem 12/14 7pm: his removals are HELD (Megan), the BOB list came back
    empty, nothing was removed -- and the pass still exited 1, so the card
    went red every night."""
    from automations.second_round_contacts import run as RUN

    entry = {"status": "tracked", "second_round": "2026-12-14",
             "display": "Ada Fournier (2R 12/14)", "resourceName": "people/c1",
             "first_name": "Ada", "last_name": "Fournier"}
    monkeypatch.setattr(RUN.S, "load",
                        lambda: {"a@x.com": {"p:5550100001": entry}})
    monkeypatch.setattr(RUN.S, "save", lambda st: None)
    monkeypatch.setattr(RUN, "confirm_days", lambda *a, **k: True)
    monkeypatch.setattr(RUN, "gather_facts",
                        lambda *a, **k: ({"p:5550100001": {}}, {"offered"}))
    monkeypatch.setattr(RUN.K, "service", lambda a: object())
    monkeypatch.setattr(RUN.K, "ensure_group", lambda *a, **k: {})
    monkeypatch.setattr("automations.applicant_tracker.applicantstream.session",
                        lambda *a, **k: _FakeSession())
    monkeypatch.setattr(RUN.K, "still_exists", lambda svc, rn: True)
    monkeypatch.setattr(RUN.K, "delete", lambda svc, rn: None)
    monkeypatch.setattr(RUN.rules, "removals_held",
                        lambda owner: "held on purpose (test)" if held else "")
    o = type("O", (), {"owner": "Kareem", "label": "Kareem",
                       "account": "a@x.com", "offices": ["20633"],
                       "ov_campaign": "RES-AT&T", "active": True})()
    return RUN.run_audit([o], write=True, ownerville=False, evening=True,
                         today=dt.date(2026, 12, 14))


def test_held_office_blank_bob_is_not_a_failure(monkeypatch):
    assert _evening_blank_bob(monkeypatch, held=True) == 0


def test_unheld_office_blank_bob_still_fails(monkeypatch):
    assert _evening_blank_bob(monkeypatch, held=False) >= 1


# ---- another job switched the office: try once more at the end (2026-12-16)

def _audit_with_office_switch(monkeypatch, wrong_times):
    """12/15 7pm: Vincent and Algemar lost their office to another job on
    Lucy 1, the audit skipped them, and the whole evening pass went red."""
    from automations.second_round_contacts import run as RUN

    entry = {"status": "tracked", "second_round": "2026-12-14",
             "display": "Ada Fournier (2R 12/14)", "resourceName": "people/c1",
             "first_name": "Ada", "last_name": "Fournier"}
    monkeypatch.setattr(RUN.S, "load",
                        lambda: {"a@x.com": {"p:5550100001": entry}})
    monkeypatch.setattr(RUN.S, "save", lambda st: None)
    monkeypatch.setattr(RUN, "confirm_days", lambda *a, **k: True)
    calls = []

    def gather(*a, **k):
        calls.append(1)
        if len(calls) <= wrong_times:
            raise RUN.WrongOffice("office 24290")
        return {"p:5550100001": {"bob": dt.date(2026, 12, 15)}}, {C.EVENING_KEEPER}
    monkeypatch.setattr(RUN, "gather_facts", gather)
    slept = []
    monkeypatch.setattr(RUN.time, "sleep", lambda s: slept.append(s))
    monkeypatch.setattr(RUN.K, "service", lambda a: object())
    monkeypatch.setattr(RUN.K, "ensure_group", lambda *a, **k: {})
    monkeypatch.setattr("automations.applicant_tracker.applicantstream.session",
                        lambda *a, **k: _FakeSession())
    monkeypatch.setattr(RUN.K, "still_exists", lambda svc, rn: True)
    monkeypatch.setattr(RUN.K, "delete", lambda svc, rn: None)
    o = type("O", (), {"owner": "Vincent", "label": "Vincent",
                       "account": "a@x.com", "offices": ["24290"],
                       "ov_campaign": "RES-AT&T", "active": True})()
    failed = RUN.run_audit([o], write=True, ownerville=False, evening=True,
                           today=dt.date(2026, 12, 15))
    return failed, calls, slept


def test_office_switched_once_is_read_again_and_not_a_failure(monkeypatch):
    from automations.second_round_contacts import run as RUN
    failed, calls, slept = _audit_with_office_switch(monkeypatch, wrong_times=1)
    assert failed == 0
    assert len(calls) == 2
    assert slept == [RUN.WRONG_OFFICE_WAIT_S]


def test_office_still_switched_on_the_second_try_still_fails(monkeypatch):
    failed, calls, _slept = _audit_with_office_switch(monkeypatch, wrong_times=2)
    assert failed == 1
    assert len(calls) == 2, "only ONE extra try, never a loop"
