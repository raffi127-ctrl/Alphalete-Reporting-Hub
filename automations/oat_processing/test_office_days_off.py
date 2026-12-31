"""Days off for one office (Carlos 2026-12-22: no resume pushing Thu 12/24 or
Fri 12/25 -- no first-round interviews those days). Nobody is sent; his office
reads numbers off resumes for Sunday's push, as on a weekend.

Run:  PYTHONPATH=. python -m unittest automations.oat_processing.test_office_days_off
"""
import datetime as dt
import unittest
from unittest import mock

from automations.icd_alerts import resume_push as P
from automations.push_report import stall_alert as SA

WED = dt.datetime(2026, 12, 23, 11, 0)
THU = dt.datetime(2026, 12, 24, 9, 0)
FRI_AM = dt.datetime(2026, 12, 25, 8, 0)
MON = dt.datetime(2026, 12, 28, 9, 0)


class Pusher(unittest.TestCase):
    def test_thursday_and_friday_send_nobody_and_prefill(self):
        for t in (THU, FRI_AM, THU.replace(hour=5, minute=30), THU.replace(hour=21, minute=45)):
            live, prefill, why = P.weekend_mode(True, "11580", t)
            self.assertEqual((live, prefill), (False, True), t)
            self.assertIn("day off", why)

    def test_wednesday_and_next_monday_push(self):
        for t in (WED, MON):
            self.assertEqual(P.weekend_mode(True, "11580", t)[:2], (True, False), t)

    def test_other_offices_push_on_his_days_off(self):
        with mock.patch.object(P, "_listed", lambda record=None: ("11280", "live")):
            self.assertEqual(P.weekend_mode(True, "11280", THU)[:2], (True, False))

    def test_quiet_now_on_this_computer(self):
        with mock.patch.object(P, "_listed", lambda record=None: ("11580", "live")):
            self.assertTrue(P.quiet_now(THU))
            self.assertFalse(P.quiet_now(WED))
        with mock.patch.object(P, "_listed", lambda record=None: ("11280", "live")):
            self.assertFalse(P.quiet_now(THU))


class StallAlarm(unittest.TestCase):
    def test_no_alarm_for_his_office_on_its_day_off(self):
        offices = [("carlos", "11580", "Carlos 11580")]
        h = {"carlos": {"in_window": True, "due": True, "lock_min": None,
                        "last_result": "ok"}}
        self.assertEqual(SA.check(THU.replace(hour=11), offices, {}, h, {}), [])
        self.assertEqual(len(SA.check(WED, offices, {}, h, {})), 1)


if __name__ == "__main__":
    unittest.main()


class NewYears(unittest.TestCase):
    """Carlos 2026-12-30: stop at 10:15 on Thu 12/31 (last interview 10:45);
    nothing Fri 1/1 through his Sunday 3pm start."""

    def test_friday_jan_1_sends_nobody(self):
        for t in (dt.datetime(2027, 1, 1, 6, 0), dt.datetime(2027, 1, 1, 12, 30)):
            self.assertEqual(P.weekend_mode(True, "11580", t)[:2], (False, True), t)

    def test_thursday_stops_at_1015(self):
        import os
        import tempfile
        from automations.oat_processing import await_template as AT
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(AT, "_sched_path", lambda o: os.path.join(d, "none.json")):
            self.assertFalse(AT.past_stop("11580", dt.datetime(2026, 12, 31, 10, 10)))
            self.assertTrue(AT.past_stop("11580", dt.datetime(2026, 12, 31, 10, 15)))
            self.assertTrue(AT.past_stop("11580", dt.datetime(2026, 12, 31, 14, 0)))
            # other offices and other days are untouched
            self.assertFalse(AT.past_stop("23467", dt.datetime(2026, 12, 31, 14, 0)))
            self.assertFalse(AT.past_stop("11580", dt.datetime(2027, 1, 4, 14, 0)))
