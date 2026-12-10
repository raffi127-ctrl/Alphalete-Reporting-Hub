"""A computer that is ON and stuck is not a computer that is asleep.

2026-12-03, Emiliano: his Mac mini filed nine "this whole run was still going
after 20 minutes" faults between 12:50 and 17:20 and relayed nothing all day.
Lucy told him at 16:13 and 18:06 that the computer "has gone quiet -- wake it
with the mouse or keyboard", and at 16:58 "Good to go! The computer is back
online". The computer was never off, and the "back online" was only the next
fault arriving.

Pinned here:
  * a fault is a sign of life, never a hand-over of numbers;
  * hung-run faults newer than the last real hand-over = STUCK, reported even
    while the faults keep arriving, and never when a sign-in is the story;
  * a stuck office is told its computer is on and nothing is theirs to fix;
  * "Good to go" needs real numbers newer than the outage.

Made-up offices, Slack ids and times throughout.
"""
from __future__ import annotations

import datetime as dt
import types
import unittest
from unittest import mock

from automations.icd_alerts import config as P_C
from automations.icd_alerts import post as P

DAY = dt.date(2026, 12, 3)
NOW = dt.datetime(2026, 12, 3, 16, 0, 0)
KNOCKS_HEAD = ["Office", "Day", "Rows JSON", "Tracker JSON", "Rep Count",
               "Received At"]


def _office(key):
    return types.SimpleNamespace(key=key, label="%s's Local Office" % key.title(),
                                 owner="%s Example" % key.title(),
                                 slack_user_id="UFAKE" + key.upper())


def _relay(office, received, day="2026-12-03"):
    r = [""] * 12
    r[P.COL_OFFICE], r[P.COL_DAY], r[P.COL_RECEIVED] = office, day, received
    return r


def _fault(office, stage, last):
    f = [""] * 12
    f[P.F_OFFICE], f[P.F_DAY], f[P.F_STAGE], f[P.F_LAST] = (
        office, "2026-12-03", stage, last)
    return f


def _book(relay=(), knocks=(), faults=()):
    tabs = {P.RELAY_TAB: [["h"] * 12] + list(relay),
            P.KNOCKS_TAB: [KNOCKS_HEAD] + list(knocks),
            P.FAULTS_TAB: [["h"] * 12] + list(faults)}
    ws = lambda name: mock.Mock(**{"get_all_values.return_value": tabs[name]})
    return mock.Mock(**{"worksheet.side_effect": ws})


class AFaultIsNotAHandOver(unittest.TestCase):
    def test_the_two_clocks_are_kept_apart(self):
        book = _book(relay=[_relay("pat", "12/3/2026 10:00:00")],
                     faults=[_fault("pat", "run-timeout", "12/3/2026 15:20:00"),
                             _fault("pat", "signin-saraplus", "12/3/2026 09:00:00")])
        seen, ever, data_seen, trouble = P.life_signs(DAY, book=book)
        self.assertEqual(seen["pat"], "12/3/2026 15:20:00")       # any sign of life
        self.assertEqual(data_seen["pat"], "12/3/2026 10:00:00")  # real numbers
        self.assertEqual(trouble["pat"], {"stuck": "12/3/2026 15:20:00",
                                          "signin": "12/3/2026 09:00:00"})
        self.assertEqual(P.check_ins(DAY, book=book), (seen, ever))

    def test_a_knocks_relay_is_real_numbers_too(self):
        book = _book(relay=[_relay("pat", "12/3/2026 10:00:00")],
                     knocks=[["pat", "2026-12-03", "[]", "[]", "3",
                              "12/3/2026 11:30:00"]])
        self.assertEqual(P.life_signs(DAY, book=book)[2]["pat"],
                         "12/3/2026 11:30:00")

    def test_which_stages_mean_a_hung_run(self):
        for s in ("run-timeout", "sweep-timeout", "knocks-timeout", "crash"):
            self.assertTrue(P._stuck_stage(s), s)
        for s in ("sweep-slow", "sweep-empty", "signin-saraplus", "knocks",
                  "probe-sara-trust", "install", ""):
            self.assertFalse(P._stuck_stage(s), s)


class WhoIsStuck(unittest.TestCase):
    def _quiet(self, book, keys=("pat",)):
        stale = lambda when, now=None, minutes=P.STALE_MINUTES: (
            not when or (NOW - when) > dt.timedelta(minutes=minutes))
        with mock.patch.object(P.O, "active",
                               return_value=[_office(k) for k in keys]), \
                mock.patch.object(P, "is_stale", side_effect=stale):
            return P.quiet_offices(DAY, book=book)

    def test_on_all_day_and_nothing_sent_is_stuck_not_quiet(self):
        # Yesterday's relay makes it an installed office; today only faults,
        # the newest five minutes old -- so by "any sign of life" it is fine.
        book = _book(relay=[_relay("pat", "12/2/2026 20:00:00", day="2026-12-02")],
                     faults=[_fault("pat", "run-timeout", "12/3/2026 15:55:00")])
        (q,) = self._quiet(book)
        self.assertTrue(q["stuck"])
        self.assertIsNone(q["last"])

    def test_stuck_since_its_last_real_numbers(self):
        book = _book(relay=[_relay("pat", "12/3/2026 12:10:00")],
                     faults=[_fault("pat", "sweep-timeout", "12/3/2026 15:50:00")])
        (q,) = self._quiet(book)
        self.assertTrue(q["stuck"])
        self.assertEqual(q["last"], "12/3/2026 12:10:00")

    def test_numbers_still_flowing_is_nobody(self):
        book = _book(relay=[_relay("pat", "12/3/2026 15:50:00")],
                     faults=[_fault("pat", "crash", "12/3/2026 15:30:00")])
        self.assertEqual(self._quiet(book), [])

    def test_a_run_that_hung_and_then_recovered_is_nobody(self):
        book = _book(relay=[_relay("pat", "12/3/2026 15:45:00")],
                     faults=[_fault("pat", "run-timeout", "12/3/2026 14:00:00")])
        self.assertEqual(self._quiet(book), [])

    def test_a_sign_in_problem_is_never_called_stuck(self):
        # Its own alert already asks the owner to sign in; "nothing for you
        # to fix" on top of that would be wrong.
        book = _book(relay=[_relay("pat", "12/3/2026 12:10:00")],
                     faults=[_fault("pat", "sweep-timeout", "12/3/2026 15:50:00"),
                             _fault("pat", "signin-saraplus", "12/3/2026 15:40:00")])
        self.assertEqual(self._quiet(book), [])

    def test_a_truly_silent_computer_is_still_just_quiet(self):
        book = _book(relay=[_relay("pat", "12/3/2026 12:10:00")])
        (q,) = self._quiet(book)
        self.assertNotIn("stuck", q)
        self.assertEqual(q["last"], "12/3/2026 12:10:00")


class WhatTheOfficeIsTold(unittest.TestCase):
    def _run(self, quiet, warned=None, data_seen=None):
        said, saved, logs = [], {}, []
        with mock.patch.object(P, "quiet_offices", return_value=quiet), \
                mock.patch.object(P, "_warned", return_value=warned or {}), \
                mock.patch.object(P, "_save_warned",
                                  side_effect=lambda d, day, sent: saved.update(sent)), \
                mock.patch.object(P, "laptop_keys", return_value=set()), \
                mock.patch.object(P, "restart_risks", return_value=[]), \
                mock.patch.object(P, "life_signs",
                                  return_value=({}, set(), data_seen or {}, {})), \
                mock.patch.object(P, "dm_office_people",
                                  side_effect=lambda k, t, log=print: said.append((k, t))), \
                mock.patch.object(P.O, "get", side_effect=_office), \
                mock.patch.object(P.O, "office_now", return_value=NOW), \
                mock.patch.object(P, "quiet_watch_open", return_value=True):
            P.warn_quiet(DAY, send=True, now=NOW, log=logs.append)
        return said, saved, logs

    STUCK = {"office": "pat", "label": "Pat's Local Office", "stuck": True,
             "last": "12/3/2026 12:10:00", "reason": "stuck since 12/3/2026 12:10:00"}

    def test_a_stuck_office_is_not_told_to_wake_anything(self):
        said, saved, _ = self._run([dict(self.STUCK)])
        (key, text), = said
        self.assertEqual(key, "pat")
        self.assertIn("Your computer is on", text)
        self.assertIn("nothing for you to fix", text)
        for wrong in ("asleep", "wake it", "switched off", "off wifi",
                      "gone quiet", "already flagged"):
            self.assertNotIn(wrong, text)
        self.assertTrue(saved["pat"]["stuck"])

    def test_the_repeat_says_stuck_and_who_has_it(self):
        warned = {DAY.isoformat(): {"pat": {
            "at": "2026-12-03T11:00:00", "dm": True, "stuck": True,
            "last": "12/3/2026 10:00:00"}}}
        said, _, _ = self._run([dict(self.STUCK)], warned=warned)
        self.assertEqual(said[0][1],
                         "Still stuck — nothing has come through since 12:10, "
                         "3 h 50 min ago. Megan or Eve is on it.")

    def test_wake_your_computer_is_corrected_not_repeated(self):
        # Told "gone quiet" 40 minutes ago; it is now known to be on and stuck.
        warned = {DAY.isoformat(): {"pat": {
            "at": "2026-12-03T15:20:00", "dm": True,
            "last": "12/3/2026 14:30:00"}}}
        said, saved, _ = self._run([dict(self.STUCK)], warned=warned)
        self.assertIn("Your computer is on", said[0][1])
        self.assertTrue(saved["pat"]["stuck"])

    def test_a_quiet_computer_still_gets_the_wake_it_list(self):
        q = {"office": "pat", "label": "Pat's Local Office",
             "last": "12/3/2026 12:10:00", "reason": "last checked in"}
        said, saved, _ = self._run([q])
        self.assertIn("has gone quiet", said[0][1])
        self.assertIn("asleep", said[0][1])
        self.assertNotIn("stuck", saved["pat"])

    def _open(self, **over):
        o = {"at": "2026-12-03T13:00:00", "dm": True, "last": "12/3/2026 12:10:00"}
        o.update(over)
        return {DAY.isoformat(): {"pat": o}}

    def test_no_good_to_go_without_new_numbers(self):
        # Off the quiet list (a fault arrived) but nothing real since 12:10.
        for data in ({}, {"pat": "12/3/2026 12:10:00"}, {"pat": "12/3/2026 11:00:00"}):
            said, saved, _ = self._run([], warned=self._open(), data_seen=data)
            self.assertEqual(said, [], data)
            self.assertNotIn("back", saved.get("pat", {}), data)

    def test_good_to_go_when_numbers_really_come_back(self):
        said, saved, _ = self._run([], warned=self._open(),
                                   data_seen={"pat": "12/3/2026 15:40:00"})
        self.assertIn("Good to go", said[0][1])
        self.assertIn("back online", said[0][1])
        self.assertIn("back", saved["pat"])

    def test_a_stuck_outage_ends_in_its_own_words(self):
        said, _, _ = self._run([], warned=self._open(stuck=True),
                               data_seen={"pat": "12/3/2026 15:40:00"})
        self.assertEqual(said[0][1],
                         ":white_check_mark: *Good to go!* Lucy is sending your "
                         "numbers again — back at 15:40 (stopped for 3 h 30 min).")
        self.assertNotIn("back online", said[0][1])
        self.assertNotIn("Thanks for fixing it", said[0][1])

    def test_never_checked_in_today_ends_on_the_first_numbers(self):
        said, _, _ = self._run([], warned=self._open(last=None),
                               data_seen={"pat": "12/3/2026 15:40:00"})
        self.assertIn("Good to go", said[0][1])


class APausedKeyIsNeverStuck(unittest.TestCase):
    """2026-12-09: Carlos's paused Box key took his AT&T B2B run's 20-minute
    hard stop (the stop names no office, so it is filed against the first
    enrollment) and he was told Lucy was stuck while the same Mac relayed
    AT&T sales half an hour later."""

    def _paused(self):
        return mock.patch.object(P_C, "PAUSED_KEYS", frozenset({"pat"}))

    def test_a_hard_stop_on_a_paused_key_is_nobody(self):
        book = _book(relay=[_relay("pat-att", "12/3/2026 15:55:00")],
                     knocks=[["pat", "2026-12-02", "[]", "[]", "0",
                              "12/2/2026 10:00:00"]],
                     faults=[_fault("pat", "run-timeout", "12/3/2026 15:40:00")])
        with self._paused():
            self.assertEqual(WhoIsStuck._quiet(None, book, keys=("pat", "pat-att")), [])

    def test_the_owner_already_told_hears_it_was_a_false_alarm(self):
        sib = types.SimpleNamespace(key="pat-att", label="Pat AT&T",
                                    owner="Pat Example", slack_user_id="UFAKEPAT")
        warned = {DAY.isoformat(): {"pat": {
            "at": "2026-12-03T15:41:00", "dm": True, "stuck": True, "last": None}}}
        with self._paused(), \
                mock.patch.object(P.O, "active", return_value=[_office("pat"), sib]):
            said, saved, _ = WhatTheOfficeIsTold._run(
                WhatTheOfficeIsTold("run"), [], warned=warned,
                data_seen={"pat-att": "12/3/2026 15:55:00"})
        self.assertEqual(said, [("pat", P.FALSE_ALARM)])
        self.assertIn("False alarm", P.FALSE_ALARM)
        self.assertIn("back", saved["pat"])

    def test_another_owners_numbers_never_close_it(self):
        other = types.SimpleNamespace(key="sam", label="Sam", owner="Sam Other",
                                      slack_user_id="UFAKESAM")
        warned = {DAY.isoformat(): {"pat": {
            "at": "2026-12-03T15:41:00", "dm": True, "stuck": True, "last": None}}}
        with self._paused(), \
                mock.patch.object(P.O, "active", return_value=[_office("pat"), other]):
            said, _, _ = WhatTheOfficeIsTold._run(
                WhatTheOfficeIsTold("run"), [], warned=warned,
                data_seen={"sam": "12/3/2026 15:55:00"})
        self.assertEqual(said, [])


if __name__ == "__main__":
    unittest.main()
