"""nds_metrics.footprint -- in / out of footprint off where the knocks are; no IO.

Carlos 2026-11-28: "they are getting knocks under rafs ownerville more than
likely they are inn foot print. if knocks are showing under me then its out of
foot print." The 11/28 relays: Raf's Ownerville had 'Cinthya Reyes GP' 21,
'allison mojica GP' 29, 'nathaly benitez GP' 22; Carlos's had Stefany, Jacob,
Annett and the rest.
"""
import datetime as dt
import json
import unittest
from unittest import mock

from automations.nds_metrics import footprint as F
from automations.vantura_slack_sales import run as R

SAT = dt.date(2026, 11, 28)


def board(names):
    g = [[""] * 16 for _ in range(4 + len(names) + 1)]
    g[1][1] = "11.29"
    g[3][1], g[3][11] = "REP", "Campaign"
    for i, d in enumerate(["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]):
        g[3][4 + i] = d
    for i, n in enumerate(names):
        g[4 + i][1], g[4 + i][11] = n, "NDS"
    g[4 + len(names)][1] = R.TOTALS_TOP
    return R.campaign_rows(g, "B2B")


ROWS = board(["Stefany Zaldivar", "Jacob Ortega", "Cinthya Reyes", "Nathaly Benitez",
              "Annett Michell Climaco", "Esmeralda Gonzalez"])
RAF = [("cinthya reyes", 21), ("allison mojica", 29), ("nathaly benitez", 22)]
OWN = [("Stefany Michelle Zaldivar Justiniano", 49), ("Jacob Isaiah Ortega", 38),
       ("Annett Climaco", 22), ("Nathaly Benitez", 30)]


class Decide(unittest.TestCase):
    def test_more_knocks_on_rafs_side_is_in_footprint(self):
        fps = F.decide(RAF, OWN, ROWS)
        self.assertEqual(F.of("CINTHYA REYES", fps, ROWS, SAT), F.IF)
        self.assertEqual(F.of("ALLISON MOJICA", fps, ROWS, SAT), F.IF)       # no board row: first + last
        self.assertEqual(F.of("STEFANY MICHELLE ZALDIVAR JUSTINIANO", fps, ROWS, SAT), F.OOF)
        self.assertEqual(F.of("ANNETT CLIMACO", fps, ROWS, SAT), F.OOF)
        # knocks on both sides: whichever side has more (30 on Carlos's vs 22 on Raf's)
        self.assertEqual(F.of("NATHALY BENITEZ", fps, ROWS, SAT), F.OOF)

    def test_a_login_carrying_someone_elses_sales_takes_the_sellers_side(self):
        # Esmeralda's login is Jacob's (rep_names.SOLD_UNDER_FROM): Jacob knocks on Raf's side
        fps = F.decide([("jacob ortega", 40)], [], ROWS)
        self.assertEqual(F.of("ESMERALDA GONZALEZ", fps, ROWS, SAT), F.IF)
        self.assertEqual(F.of("ESMERALDA GONZALEZ", F.decide([], [("Jacob Isaiah Ortega", 9)], ROWS), ROWS, SAT), F.OOF)

    def test_nothing_read_is_out_of_footprint(self):
        self.assertEqual(F.of("CINTHYA REYES", {}, ROWS, SAT), F.OOF)
        self.assertEqual(F.decide([("cinthya reyes", 0)], [], ROWS), {})


class Reads(unittest.TestCase):
    def test_rafs_side_comes_off_the_knocks_boards_borrowed_rows_untagged(self):
        from automations.nds_oof import run as NO
        rows = [{"Rep": "Cinthya Reyes GP", "Total Knocks": "21"},
                {"Rep": "allison mojica GP", "Total Knocks": "29"}]
        with mock.patch.object(NO, "borrowed_rows", return_value=rows):
            got = F.raf_side(SAT)
        self.assertEqual(got, [("cinthya reyes", 21), ("allison mojica", 29)])

    def test_own_side_is_the_newest_relay_row_of_the_day(self):
        from automations.icd_alerts import knocks_map as KM, knocks_post as KP

        def row(day, received, reps):
            r = [""] * (KP.KN_POSTED + 1)
            r[KP.KN_OFFICE], r[KP.KN_DAY], r[KP.KN_RECEIVED] = "carlos-b2batt", day, received
            r[KP.KN_ROWS], r[KP.KN_TRACKER] = json.dumps(reps), "[]"
            return r

        class WS:
            def get_all_values(self):
                return [["hdr"],
                        row("11/28/2026", "11/28/2026 14:00:00", [{"Rep": "Stefany", "Total Knocks": "10"}]),
                        row("11/28/2026", "11/28/2026 15:34:02", [{"Rep": "Stefany", "Total Knocks": "49"}]),
                        row("11/27/2026", "11/27/2026 20:00:00", [{"Rep": "Old", "Total Knocks": "99"}])]

        class Book:
            def worksheet(self, name):
                return WS()
        with mock.patch.object(KM, "to_rows", side_effect=lambda raw, tracker: raw):
            self.assertEqual(F.own_side(SAT, book=Book()), [("Stefany", 49)])

    def test_unreadable_knocks_never_raise(self):
        with mock.patch.object(F, "raf_side", side_effect=RuntimeError("quota")):
            self.assertEqual(F.today_footprints(SAT, ROWS, log=lambda _m: None), {})


if __name__ == "__main__":
    unittest.main()
