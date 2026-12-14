"""python -m unittest automations.spectrum_order_log.test_lag"""
import datetime as dt
import unittest
from unittest import mock

from automations.spectrum_order_log import lag

RECS = [{"Sale Date": "12/9/2026"}, {"Sale Date": "12/10/2026"}, {"Sale Date": ""}]


class FakeTab:
    def __init__(self):
        self.values = [list(lag.HEADER)]

    def get_all_values(self):
        return [list(r) for r in self.values]

    def append_row(self, row, value_input_option=None):
        self.values.append([str(v) for v in row])


class Lag(unittest.TestCase):
    def setUp(self):
        self.ws, self.sent = FakeTab(), []
        on = mock.patch.object(lag, "ALERT", True)
        on.start()
        self.addCleanup(on.stop)

    def day(self, d, recs=RECS, send=None):
        return lag.check(recs, dt.date(2026, 12, d), ws=self.ws, send=send or self.sent.append)

    def test_seven_days_is_still_normal(self):
        self.assertEqual(self.day(14), 4)
        self.assertEqual(self.day(17), 7)
        self.assertEqual(self.sent, [])

    def test_friday_alerts_once_for_the_same_stuck_date(self):
        self.day(18)
        self.day(19)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("12/10 (8 días)", self.sent[0])
        self.assertEqual(len(self.ws.values), 3)

    def test_a_new_stall_alerts_again(self):
        self.day(18)
        self.day(28, [{"Sale Date": "12/18/2026"}])
        self.assertEqual(len(self.sent), 2)

    def test_failed_dm_is_retried(self):
        def boom(_):
            raise RuntimeError("slack down")
        self.day(18, send=boom)
        self.day(19)
        self.assertEqual(len(self.sent), 1)

    def test_rerun_same_day_adds_no_row(self):
        self.day(14)
        self.day(14)
        self.assertEqual(len(self.ws.values), 2)

    def test_switched_off_still_logs(self):
        with mock.patch.object(lag, "ALERT", False):
            self.day(18)
        self.assertEqual((self.sent, len(self.ws.values)), ([], 2))

    def test_no_dates(self):
        self.assertIsNone(self.day(14, []))


if __name__ == "__main__":
    unittest.main()
