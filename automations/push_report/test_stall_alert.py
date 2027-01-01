"""Stall DM (Megan 2026-11-25: "I need alerted when apps aren't getting pushed")."""
import datetime as dt
import unittest

from automations.push_report import stall_alert as SA

NOW = dt.datetime(2026, 11, 25, 11, 0)          # a Wednesday
OFF = [("raf", "24065", "Raf 24065"), ("raf", "11280", "Raf main 11280")]


def H(**k):
    base = {"in_window": True, "due": True, "lock_min": None, "last_result": "ok"}
    base.update(k)
    return {"raf": base}


class TimesShownAsDates(unittest.TestCase):
    """12/30 2:00 pm: "Khalil 11901 -- apps aren't going out: no push run has
    finished today", with 51 sent. The sheet was showing the date alone."""

    ROW = ["raf", "2026-11-25", SA.STATS_STAGE, "push stats 24065",
           '{"office": "24065", "sent_today": 51, "end": 3}', "30", "",
           "11/25/2026"]

    def test_the_real_value_is_read(self):
        row, serial = list(self.ROW), 46351 + (10 * 60 + 47) / 1440.0

        class WS:
            def get_all_values(self): return [["h"] * 8, row]
            def get(self, *_a, **_k): return [["Last At"], [serial]]
        stats, _h = SA.collect(SA.read_rows(WS()), "2026-11-25")
        self.assertEqual(stats[("raf", "24065")]["last"],
                         dt.datetime(2026, 11, 25, 10, 47))

    def test_an_unreadable_time_is_never_an_alarm(self):
        stats, _h = SA.collect([["h"] * 8, list(self.ROW)], "2026-11-25")
        self.assertIsNone(stats[("raf", "24065")]["last"])
        self.assertEqual(SA.check(NOW, OFF[:1], stats, H(), {}), [])


class Stall(unittest.TestCase):
    def test_no_run_for_an_hour_alerts_once_then_recovers(self):
        st = {}
        stats = {("raf", "24065"): {"last": NOW - dt.timedelta(minutes=70),
                                    "sent": 0, "end": None, "walled": False},
                 ("raf", "11280"): {"last": NOW - dt.timedelta(minutes=5),
                                    "sent": 39, "end": 4, "walled": False}}
        m = SA.check(NOW, OFF, stats, H(last_result="no_queue_page"), st)
        self.assertEqual(len(m), 1)
        self.assertEqual(m[0][0], "raf"); self.assertIn("Raf 24065", m[0][1]); self.assertIn("no_queue_page", m[0][1])
        self.assertEqual(SA.check(NOW, OFF, stats, H(), st), [])   # once
        stats[("raf", "24065")] = {"last": NOW, "sent": 5, "end": 3, "walled": False}
        stats[("raf", "11280")] = {"last": NOW + dt.timedelta(minutes=50),
                                   "sent": 50, "end": 2, "walled": False}
        m = SA.check(NOW + dt.timedelta(hours=1), OFF, stats, H(), st)
        self.assertEqual(len(m), 1); self.assertIn("pushing again", m[0][1])

    def test_waiting_and_nothing_sent_for_an_hour(self):
        st = {}
        stats = {("raf", "24065"): {"last": NOW, "sent": 4, "end": 92, "walled": True}}
        self.assertEqual(SA.check(NOW, OFF[:1], stats, H(), st), [])  # first look
        m = SA.check(NOW + dt.timedelta(hours=1), OFF[:1],
                     {("raf", "24065"): dict(stats[("raf", "24065")],
                                             last=NOW + dt.timedelta(minutes=55))},
                     H(), st)
        self.assertEqual(len(m), 1); self.assertIn("92 waiting", m[0][1])
        self.assertIn("Indeed", m[0][1])

    def test_quiet_outside_push_hours(self):
        sat = dt.datetime(2026, 11, 28, 11, 0)
        self.assertEqual(SA.check(sat, OFF, {}, H(), {}), [])
        self.assertEqual(SA.check(NOW.replace(hour=5), OFF, {}, H(), {}), [])

    def test_not_due_and_no_stuck_lock_is_fine(self):
        # past its stop for the day: the computer does not want to run
        self.assertEqual(SA.check(NOW, OFF, {}, H(due=False), {}), [])

    def test_stuck_lock_alerts(self):
        m = SA.check(NOW, OFF[:1], {}, H(due=False, lock_min=45), {})
        self.assertEqual(len(m), 1)

    def test_a_run_in_progress_is_not_pushing_again(self):
        # Raf 12/9 10:00: alerted at 9:3x, then a run started (not due, lock
        # 4 min) and the all-clear went to his group with 29/0/2 sent -- the
        # same numbers as 7:34. No walk had finished; nothing had recovered.
        st = {}
        stats = {("raf", "24065"): {"last": NOW - dt.timedelta(minutes=70),
                                    "sent": 2, "end": 0, "walled": False}}
        m = SA.check(NOW, OFF[:1], stats, H(last_result="login"), st)
        self.assertEqual(len(m), 1)
        later = NOW + dt.timedelta(minutes=20)
        self.assertEqual(SA.check(later, OFF[:1], stats,
                                  H(due=False, lock_min=4, last_result="login"),
                                  st), [])
        self.assertTrue(st["24065"]["alerted"])
        # a walk that finishes is the recovery
        stats[("raf", "24065")] = {"last": later, "sent": 5, "end": 0,
                                   "walled": False}
        m = SA.check(later + dt.timedelta(minutes=2), OFF[:1], stats, H(), st)
        self.assertEqual(len(m), 1)
        self.assertIn("pushing again", m[0][1])


class GoesToTheOfficeGroup(unittest.TestCase):
    def test_raf_stall_goes_to_rafs_group_dm(self):
        from unittest import mock
        import tempfile, pathlib
        sent = []
        book = mock.MagicMock()
        with mock.patch.object(SA, "collect", lambda rows, day: ({}, H())), \
             mock.patch.object(SA, "check", lambda *a, **k: [("raf", "STALL")]), \
             mock.patch.object(SA, "state_path",
                               lambda: pathlib.Path(tempfile.mkdtemp()) / "s.json"), \
             mock.patch("automations.icd_alerts.post.dm_office_people",
                        lambda key, text, log=print: sent.append((key, text))):
            self.assertEqual(SA.run(mock.MagicMock(), "U04G5HJBGFN", OFF, book,
                                    log=lambda *_: None), 1)
        self.assertEqual(sent, [("raf", "STALL")])


class Grace(unittest.TestCase):
    def test_sunday_1pm_is_not_a_stall(self):
        sun1 = dt.datetime(2026, 11, 29, 13, 0, 41)
        self.assertEqual(SA.check(sun1, OFF, {}, H(), {}), [])

    def test_carlos_waits_for_his_3pm_sunday_start(self):
        c = [("carlos", "11580", "Carlos 11580")]
        hc = {"carlos": {"in_window": True, "due": True, "lock_min": None,
                         "last_result": "ok"}}
        self.assertEqual(SA.check(dt.datetime(2026, 11, 29, 15, 30), c, {}, hc, {}), [])
        self.assertEqual(len(SA.check(dt.datetime(2026, 11, 29, 17, 5), c, {}, hc, {})), 1)

    def test_weekday_grace_after_530(self):
        self.assertEqual(SA.check(dt.datetime(2026, 11, 30, 6, 0), OFF, {}, H(), {}), [])


class PastStop(unittest.TestCase):
    def test_an_office_done_for_the_day_is_not_stuck(self):
        st = {}
        stats = {("raf", "23965"): {"last": NOW, "sent": 93, "end": 33, "walled": False}}
        SA.check(NOW, [("raf", "23965", "Raf 2nd funnel 23965")], stats, H(), st)
        later = NOW + dt.timedelta(hours=1)
        self.assertEqual(SA.check(later, [("raf", "23965", "Raf 2nd funnel 23965")],
                                  stats, H(past_stop=["23965"]), st), [])


    def test_older_computers_not_due_and_no_lock_are_done(self):
        st = {}
        stats = {("raf", "23965"): {"last": NOW, "sent": 93, "end": 33, "walled": False}}
        o = [("raf", "23965", "Raf 2nd funnel 23965")]
        SA.check(NOW, o, stats, H(), st)
        self.assertEqual(SA.check(NOW + dt.timedelta(hours=1), o, stats,
                                  H(due=False), st), [])


class NobodyLeftToPush(unittest.TestCase):
    """Megan 1/1: "atef is still alerting frequently"."""
    O = [("atef", "23467", "Atef 23467")]
    HA = {"atef": H()["raf"]}

    def _s(self, sent, end, why, at=NOW, walled=False):
        return {("atef", "23467"): {"last": at, "sent": sent, "end": end,
                                    "walled": walled, "why": why}}

    def _run(self, steps):
        st, out = {}, []
        for i, (sent, end, why) in enumerate(steps):
            now = NOW + dt.timedelta(hours=i)
            out += SA.check(now, self.O, self._s(sent, end, why, now), self.HA, st)
        return [m for _k, m in out]

    def test_everyone_left_has_no_number(self):
        self.assertEqual(self._run([(29, 32, {"no_number": 32}),
                                    (29, 32, {"no_number": 31})]), [])

    def test_the_same_people_behind_indeeds_check(self):
        self.assertEqual(self._run([(8, 35, {"no_number": 33}),
                                    (8, 35, {"indeed": 33}),
                                    (8, 35, {"indeed": 30, "no_number": 2})]), [])

    def test_last_nights_count_covers_the_first_morning_walks(self):
        st = {}
        eve, am = dt.datetime(2026, 12, 30, 21), dt.datetime(2026, 12, 31, 8)
        SA.check(eve, self.O, self._s(30, 32, {"no_number": 31}, eve), self.HA, st)
        for h in (0, 1):
            t = am + dt.timedelta(hours=h)
            self.assertEqual(SA.check(t, self.O, self._s(8, 35, {"indeed": 33}, t),
                                      self.HA, st), [])

    def test_new_people_piling_up_still_alerts(self):
        m = self._run([(8, 35, {"no_number": 33}), (8, 41, {"indeed": 41}),
                       (12, 34, {"no_number": 33})])
        self.assertEqual(len(m), 2)
        self.assertIn("8 waiting", m[0]); self.assertIn("pushing again", m[1])

    def test_an_old_count_is_not_trusted(self):
        st = {"23467": {"no_number": 33, "no_number_day": "2026-11-20",
                        "sent": 0, "day": NOW.date().isoformat()}}
        self.assertEqual(len(SA.check(NOW, self.O, self._s(0, 35, {"indeed": 35}),
                                      self.HA, st)), 1)

    def test_no_reasons_sent_still_alerts(self):
        self.assertEqual(len(self._run([(4, 35, {}), (4, 35, {})])), 1)

    def test_zero_sent_is_not_pushing_again(self):
        st = {"23467": {"alerted": True, "sent": 24, "day": "2026-11-24"}}
        self.assertEqual(SA.check(NOW, self.O, self._s(0, 49, {"indeed": 49}),
                                  self.HA, st), [])
        self.assertTrue(st["23467"]["alerted"])

    def test_sunday_gets_two_hours(self):
        for h, n in ((14, 0), (15, 1)):
            t = dt.datetime(2026, 12, 27, h, 0, 19)
            self.assertEqual(len(SA.check(t, self.O, {}, self.HA, {})), n)


if __name__ == "__main__":
    unittest.main()
