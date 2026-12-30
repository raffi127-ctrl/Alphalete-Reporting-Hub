"""Second read of the Focus Report. Run: python -m unittest automations.recruiting_report.test_recheck"""
import datetime as dt
import logging
import unittest
from unittest import mock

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


def per_day(booked, showed):
    return {"first_booked": {"monday": booked, "tuesday": 0, "sunday": None},
            "first_showed": {"monday": showed}}


class Daily(unittest.TestCase):
    WK = dt.date(2026, 12, 20)
    LAST = dt.date(2026, 12, 13)

    def entry(self, icd, tab, week, raw, office="1"):
        return {"icd": icd, "tab": tab, "office_id": office, "week": week, "raw": raw}

    def test_office_on_two_tabs_is_read_once_and_fixed_on_both(self):
        good, bad, calls, wrote = per_day(100, 60), per_day(140, 30), [], []

        def fetch(office, icd, wk):
            calls.append(office)
            return good
        got = R.check_daily([self.entry("Raf", t, self.LAST, bad) for t in ("A", "B")],
                            fetch, lambda e, raw: wrote.append((e["tab"], raw)),
                            self.WK, dt.date(2026, 12, 22), LOG)
        self.assertEqual(len(calls), 2)          # second + third read, not four
        self.assertEqual(wrote, [("A", good), ("B", good)])
        self.assertEqual(got[0]["label"], "Raf (last week)")

    def test_the_week_in_progress_going_up_is_not_an_error(self):
        wrote = []

        def run(week, first, second):
            return R.check_daily([self.entry("Jairo", "A", week, first)],
                                 lambda *a: second, lambda e, raw: wrote.append(raw),
                                 self.WK, dt.date(2026, 12, 22), LOG)[0]["status"]
        up, low = per_day(155, 60), per_day(140, 60)
        self.assertEqual(run(self.WK, low, up), R.GREW)
        self.assertEqual(wrote, [up])                       # still written
        self.assertEqual(run(self.WK, up, low), R.FIXED)    # going down is an error
        self.assertEqual(run(self.LAST, low, up), R.FIXED)  # so is a closed week

    def test_zero_only_from_wednesday(self):
        rows = [self.entry("Al", "A", self.WK, per_day(0, 0)),
                self.entry("Al", "A", self.LAST, per_day(42, 20))]

        def fetch(office, icd, wk):
            return per_day(0, 0) if wk == self.WK else per_day(42, 20)
        for day, want in ((21, False), (22, False), (23, True)):
            got = R.check_daily(rows, fetch, None, self.WK, dt.date(2026, 12, day), LOG)
            self.assertEqual([g["zero"] for g in got], [want, False], day)


class Pause(unittest.TestCase):
    """Nii Tagoe (23275): paused 12/22 - 1/10, back Monday 1/11."""

    def daily(self, today, booked=0, before=0, office="23275"):
        wk = today - dt.timedelta(days=today.weekday() + 1)
        data = {wk: per_day(booked, 0), wk - dt.timedelta(days=7): per_day(before, 0)}
        rows = [{"icd": "Nii Tagoe", "tab": "A", "office_id": office, "week": w, "raw": raw}
                for w, raw in data.items()]
        got = R.check_daily(rows, lambda o, i, w: data[w], None, wk, today, LOG)
        self.assertFalse(got[1]["zero"])            # last week is never judged
        return got[0]

    def test_quiet_during_the_pause_only_for_that_office(self):
        self.assertFalse(self.daily(dt.date(2026, 12, 30), before=88)["zero"])
        self.assertTrue(self.daily(dt.date(2026, 12, 30), before=88, office="1")["zero"])

    def test_back_on_january_11(self):
        wed = dt.date(2027, 1, 13)
        self.assertFalse(self.daily(dt.date(2027, 1, 11))["zero"])   # a Monday 0 is normal
        got = self.daily(wed)
        self.assertTrue(got["zero"])
        self.assertIn("back since 1/11", R.message("", WEEK, [got]))
        self.assertFalse(self.daily(wed, booked=20)["zero"])
        self.assertTrue(self.daily(dt.date(2027, 1, 27), before=50)["zero"])

    def test_weekly(self):
        zero = {"first_booked": 0}

        def run(today, before):
            return R.check_all([{"label": "Nii", "id": "23275", "metrics": zero,
                                 "booked_before": before}],
                               lambda r: zero, None, LOG, today)[0]["zero"]
        self.assertFalse(run(dt.date(2027, 1, 4), "88"))
        self.assertFalse(run(dt.date(2027, 1, 11), "0"))   # the last paused week
        self.assertTrue(run(dt.date(2027, 1, 18), "0"))    # the return week


class Message(unittest.TestCase):
    def test_all_clear(self):
        t = R.message("ATT Program", WEEK, [{"label": "A", "status": R.SAME, "diff": [], "zero": False}])
        self.assertIn("All numbers match", t)

    def test_all_clear_is_never_sent(self):
        t = R.message("ATT Program", WEEK, [{"label": "A", "status": R.SAME, "diff": [], "zero": False}])
        with mock.patch("automations.shared.incident_thread.is_lucy",
                        side_effect=AssertionError("must not get this far")):
            self.assertFalse(R.send(t, mock.Mock()))
        self.assertFalse(R.needs_a_look(t))
        self.assertTrue(R.needs_a_look(R.message("ATT Program", WEEK, [])))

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
