"""python -m unittest automations.alphalete_production.test_tk_fill_spectrum"""
import datetime as dt
import unittest
from unittest import mock

from automations.alphalete_production import tk_fill as T
from automations.spectrum_knocks import combine as SC
from automations.weekly_knock_dispositions import teams as TEAMS

DAY = dt.date(2027, 1, 1)
ATT = [{T.COL_REP: "Madison Alford", T.COL_TOTAL_KNOCKS: 49, T.COL_TOTAL_TALK_TO: 11,
        "First Knock": "1:55 PM", "Last Knock": "3:43 PM"}]


def door(rep, result, t):
    return {"rep": rep, "result": result, "time": "01/01/2027 " + t,
            "address": t, "city": "Frisco"}


class WithSpectrum(unittest.TestCase):
    def go(self, spectrum):
        with mock.patch.object(SC, "load", return_value=spectrum), \
                mock.patch.object(TEAMS, "for_office", return_value=None):
            return T.with_spectrum(ATT, DAY)

    def test_adds_reps_and_sums_one_who_knocked_both(self):
        rows = self.go(SC.to_rows([
            door("Childs, Brandon", "Not Home", "2:00 PM"),
            door("Childs, Brandon", "Not Interested", "2:05 PM"),
            door("Alford, Madison", "Sold", "4:00 PM")]))
        got = {r[T.COL_REP]: (r[T.COL_TOTAL_KNOCKS], r[T.COL_TOTAL_TALK_TO]) for r in rows}
        self.assertEqual(got, {"Madison Alford": (50, 12), "Brandon Childs": (2, 1)})

    def test_unreadable_spectrum_changes_nothing(self):
        self.assertIs(self.go(None), ATT)

    def test_a_crash_changes_nothing(self):
        with mock.patch.object(SC, "load", side_effect=RuntimeError("x")):
            self.assertIs(T.with_spectrum(ATT, DAY), ATT)


if __name__ == "__main__":
    unittest.main()
