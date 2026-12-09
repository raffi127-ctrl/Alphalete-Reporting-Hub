"""The brake: one pass may not empty a phone on the standing rules.

2026-11-30, 7pm pass: half-drawn ApplicantStream pages read as complete,
and the 7-day "not hired" rule took 447 contacts off six owners' phones --
203 of Raf's ~230, 104 of Cyrus's 111, all 26 of Vincent's -- reaching back
to second rounds on 10/31. The next morning put most of them back.

    python -m pytest -q automations/second_round_contacts/test_removal_brake.py
"""
from __future__ import annotations

import datetime as dt

from automations.second_round_contacts import rules
from automations.second_round_contacts import run as RUN
from automations.second_round_contacts import state as S

TODAY = dt.date(2026, 11, 30)


def _entry(i, second_round):
    return {"status": S.TRACKED, "second_round": second_round.isoformat(),
            "first_name": "P%d" % i, "last_name": "X"}


def _account(old, today_n, bob_today=0):
    """`old` people whose second round was 2+ weeks ago with no mark read,
    `today_n` from today (`bob_today` of them marked BOB)."""
    entries, facts = {}, {}
    for i in range(old):
        k = "p:old%d" % i
        entries[k] = _entry(i, TODAY - dt.timedelta(days=14))
        facts[k] = {}
    for i in range(today_n):
        k = "p:new%d" % i
        entries[k] = _entry(1000 + i, TODAY)
        facts[k] = {"bob": TODAY} if i < bob_today else {}
    return entries, facts


def test_monday_night_raf_would_have_been_held():
    """~140 standing-rule removals of ~228 tracked."""
    entries, facts = _account(old=140, today_n=88, bob_today=25)
    n, tracked = RUN.standing_removals(entries, facts, {}, TODAY, evening=True)
    assert (n, tracked) == (140, 228)
    assert rules.removal_brake(n, tracked)


def test_all_of_a_small_owners_list_is_held():
    """Vincent: 26 of 26."""
    entries, facts = _account(old=26, today_n=0)
    assert rules.removal_brake(*RUN.standing_removals(
        entries, facts, {}, TODAY, evening=True))


def test_a_normal_evening_is_not_held():
    """The evening rule emptying today's no-BOB second rounds is its job --
    it is not counted -- and one cohort crossing 7 days is a handful."""
    entries, facts = _account(old=6, today_n=90, bob_today=20)
    n, tracked = RUN.standing_removals(entries, facts, {}, TODAY, evening=True)
    assert n == 6
    assert rules.removal_brake(n, tracked) == ""


def test_a_handful_never_trips_it_however_small_the_list():
    assert rules.removal_brake(rules.BRAKE_MIN - 1, rules.BRAKE_MIN - 1) == ""


def test_people_already_removed_or_hired_are_not_counted():
    entries, facts = _account(old=20, today_n=0)
    for k in list(entries)[:15]:
        entries[k]["status"] = S.REMOVED
    n, tracked = RUN.standing_removals(entries, facts, {}, TODAY, evening=False)
    assert (n, tracked) == (5, 5)


def test_the_brake_feeds_the_existing_hold_not_a_new_path():
    """A held removal is logged and counted 'held', never deleted -- the same
    path rules.HOLD_REMOVALS already uses. The brake must reach it."""
    import inspect
    src = inspect.getsource(RUN.run_audit)
    assert "rules.removal_brake(" in src
    # The LAST call is the decision; --release-brake (2026-12-07) asks the
    # same question earlier only to know whom to look up in OwnerVille.
    brake_at = src.rindex("rules.removal_brake(")
    assert "held_why = brake" in src[brake_at:brake_at + 600]
    # ...and it is decided BEFORE the loop that deletes anybody.
    assert brake_at < src.index("K.delete(svc")


def test_the_keeper_guard_says_what_it_does():
    """It said "NOT REMOVING ANYONE" while the 7-day rules went on removing
    (27 of Algemar's on 11/30)."""
    import inspect
    src = inspect.getsource(RUN.run_audit)
    assert "NOT REMOVING ANYONE" not in src


def test_one_night_release_only_that_owner_date_and_size(monkeypatch):
    monkeypatch.setattr(rules, "BRAKE_RELEASED_ONCE",
                        {"Hasan Salame": {"date": "2026-12-08", "max": 25}})
    d = dt.date(2026, 12, 8)
    assert rules.brake_released_once("Hasan Salame", d, 19)
    assert not rules.brake_released_once("Hasan Salame", d, 60)          # bad read still holds
    assert not rules.brake_released_once("Hasan Salame", d + dt.timedelta(days=1), 19)
    assert not rules.brake_released_once("Omar Mohamad", d, 19)


def test_no_release_left_behind():
    # Each entry is for one night. Once it has run, take it out.
    assert rules.BRAKE_RELEASED_ONCE == {}
