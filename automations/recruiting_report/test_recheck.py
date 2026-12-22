"""Second read of the Focus Report. Run: python -m unittest automations.recruiting_report.test_recheck"""
import datetime as dt
import logging
import unittest

from automations.recruiting_report import recheck as R

LOG = logging.getLogger("t")
WEEK = dt.date(2026, 12, 20)
BAD = {"pull": 1332, "first_booked": 720, "first_showed": 372, "bob": 35}
GOOD = {"pull": 1282, "first_booked": 676, "first_showed": 406, "bob": 53}


def reader(*reads):
    it = iter(reads)
    return lambda: next(it)


class Decide(unittest.TestCase):
    def test_same_needs_no_third_read(self):
        self.assertEqual(R.decide(GOOD, reader(dict(GOOD)))["status"], R.SAME)

    def test_late_marks_are_not_a_wrong_read(self):
        self.assertEqual(R.decide(GOOD, reader(dict(GOOD, first_booked=673)))["status"], R.SAME)

    def test_first_wrong_is_corrected(self):
        got = R.decide(BAD, reader(GOOD, GOOD))
        self.assertEqual((got["status"], got["use"]), (R.FIXED, GOOD))

    def test_second_wrong_keeps_the_sheet(self):
        got = R.decide(GOOD, reader(BAD, GOOD))
        self.assertEqual((got["status"], got["use"]), (R.KEPT, None))

    def test_three_answers_leave_the_sheet_alone(self):
        got = R.decide(GOOD, reader(BAD, dict(GOOD, first_booked=500)))
        self.assertEqual((got["status"], got["use"]), (R.UNSURE, None))

    def test_no_access_on_the_second_read(self):
        self.assertEqual(R.decide(GOOD, reader({}))["status"], R.UNREAD)


class CheckAll(unittest.TestCase):
    def test_writes_only_the_wrong_one_and_survives_an_error(self):
        wrote = []

        def fetch(r):
            if r["label"] == "Breaks":
                raise RuntimeError("timeout")
            return GOOD
        reads = [{"label": n, "metrics": m, "booked_before": "643"}
                 for n, m in (("Breaks", GOOD), ("Raf", BAD), ("Fine", GOOD))]
        got = R.check_all(reads, fetch, lambda r, m: wrote.append((r["label"], m)), LOG)
        self.assertEqual([g["status"] for g in got], [R.UNREAD, R.FIXED, R.SAME])
        self.assertEqual(wrote, [("Raf", GOOD)])

    def test_zero_after_a_normal_week(self):
        zero = {"pull": 0, "first_booked": 0}
        self.assertTrue(R.went_to_zero(zero, "42"))
        self.assertFalse(R.went_to_zero(zero, "0"))
        self.assertFalse(R.went_to_zero(zero, ""))
        self.assertFalse(R.went_to_zero(GOOD, "42"))


class Message(unittest.TestCase):
    def test_all_clear(self):
        t = R.message("ATT Program", WEEK, [{"label": "A", "status": R.SAME, "diff": [], "zero": False}])
        self.assertIn("All numbers match", t)

    def test_nothing_read_is_not_an_all_clear(self):
        t = R.message("ATT Program", WEEK, [])
        self.assertNotIn("All numbers match", t)
        self.assertIn("nothing was checked", t)

    def test_alerts(self):
        t = R.message("ATT Program", WEEK, [
            {"label": "Raf Hidalgo", "status": R.FIXED, "diff": R.differences(BAD, GOOD), "zero": False},
            {"label": "Algemar Kennel", "status": R.SAME, "diff": [], "zero": True, "booked_before": "42"},
        ], ["Kobe Cireus"])
        self.assertNotIn("All numbers match", t)
        for part in ("1 need a look", "last week 42", "already corrected",
                     "1332 → 1282", "Kobe Cireus"):
            self.assertIn(part, t)
        print("\n" + t)


if __name__ == "__main__":
    unittest.main()
