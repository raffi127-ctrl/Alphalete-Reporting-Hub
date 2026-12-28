"""Who is the same person, and which 1st round a 2nd round belongs to (12/28).

    python -m unittest automations.interviewer_retention.test_pairing
"""
import datetime as dt
import unittest

from automations.interviewer_retention import check as ck
from automations.interviewer_retention import diffs as df
from automations.interviewer_retention import parallel as pl
from automations.interviewer_retention import read as rd
from automations.interviewer_retention import write as wr

FRI, MON = dt.date(2026, 12, 11), dt.date(2026, 12, 14)
SAT = dt.date(2026, 12, 19)


def rec(key, day):
    r = {k: "" for k, _, _ in df.FIELDS}
    return {**r, "date2": None, "key": key, "name": key, "date1": day, "interviewer": "Ana", "qualify": "Qualify"}


def run(mine, typed, lo=MON, hi=SAT):
    return df.differences([rec(*m) for m in mine], {t: rec(*t) for t in typed}, lo, hi)


class Pairing(unittest.TestCase):
    def test_other_day_is_one_date_difference_in_appstreams_week(self):
        rows, n = run([("chance lee", MON)], [("chance lee", FRI)])
        self.assertEqual([r[2:5] for r in rows], [["Date 1st Rd", "12/14", "12/11"]])
        self.assertEqual((n["both"], n["not_typed"], n["not_in_appstream"]), (1, 0, 0))
        rows, n = run([("chance lee", MON)], [("chance lee", FRI)], dt.date(2026, 12, 7), dt.date(2026, 12, 12))
        self.assertEqual((rows, n["both"]), ([], 0))                      # not reported twice

    def test_extra_last_name_and_swapped_letters_match(self):
        _, n = run([("cindy hurtado garcia", MON), ("sadaf shahab", MON)],
                   [("cindy hurtado", MON), ("sadaf shabah", MON)])
        self.assertEqual((n["same"], n["not_typed"]), (2, 0))

    def test_different_people_stay_apart(self):
        _, n = run([("april hernandez", MON), ("jose cruz", MON)], [("alma hernandez", MON), ("jose cruz", dt.date(2026, 12, 19))])
        self.assertEqual((n["both"], n["not_typed"], n["not_in_appstream"]), (0, 2, 2))


class SameDay(unittest.TestCase):
    def test_same_day_only_when_no_earlier_first_round(self):
        day = lambda x: x                                                 # noqa: E731
        self.assertEqual(rd._before([MON], MON, day), [MON])
        self.assertEqual(rd._before([FRI, MON], MON, day), [FRI])
        self.assertEqual(rd._before([SAT], MON, day), [])

    def test_test_applicants(self):
        self.assertTrue(rd._is_test("test test"))
        self.assertFalse(rd._is_test("testa rossi"))


class NothingMarked(unittest.TestCase):
    REC = {"interviewer": rd.fc.NOT_MARKED, "qualify": "Qualify", "answer": ""}

    def test_left_out_only_when_nobody_marked_anything(self):
        self.assertTrue(rd._nothing_marked(self.REC))
        for k, v in (("interviewer", "Mavi"), ("answer", "Answered"), ("qualify", "Disqualify")):
            self.assertFalse(rd._nothing_marked({**self.REC, k: v}))

    def test_only_our_own_rows_are_cleared(self):
        head = [names[0] for names in wr.ROW_COLS.values()]
        day = (MON - ck.EPOCH).days
        line = lambda who, name: ["Raf", day, who, name] + [""] * (len(head) - 4)      # noqa: E731
        grid = [head, line(rd.fc.NOT_MARKED, "Gone Person"), line(rd.fc.NOT_MARKED, "Kept Person"),
                line("Mavi", "Typed Person")]
        out = wr.plan_clear_left_out(grid, [{"key": "kept person", "date1": MON}], MON, SAT)
        self.assertEqual({x["range"][-1] for x in out}, {"2"})
        self.assertEqual(len(out), len(head))

    def test_names_still_in_the_thread(self):
        n = {"both": 1, "same": 1, "differ": 0, "not_typed": 0, "not_in_appstream": 0}
        self.assertIn("Pat Doe (who did it?)", pl.day_breakdown([], n, MON, {}, ["Pat Doe"]))


if __name__ == "__main__":
    unittest.main()
