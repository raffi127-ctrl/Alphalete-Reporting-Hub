"""python -m unittest automations.spectrum_knocks.test_combine"""
import datetime as dt
import unittest
from types import SimpleNamespace
from unittest import mock

from automations.icd_alerts import knocks_post as K
from automations.spectrum_knocks import combine as C
from automations.total_knocks import pull as TP
from automations.total_knocks import render as R


def door(rep, result, t, addr="1 A St"):
    return {"rep": rep, "result": result, "time": "01/01/2027 " + t, "id": "1",
            "address": addr, "city": "Frisco", "wo_status": "ASG"}


def att(rep, first, last, knocks=10, gaps=0, mins=0):
    r = {c: 0 for c in C.COUNTS}
    r.update({TP.COL_REP: rep, TP.COL_FIRST_KNOCK: first, TP.COL_LAST_KNOCK: last,
              TP.COL_TOTAL_KNOCKS: knocks, TP.COL_GAPS: gaps, TP.COL_TOTAL_GAPS: mins})
    return r


DOORS = [door("Childs, Brandon", "Not Home", "2:00 PM"),
         door("Childs, Brandon", "Sold", "2:05 PM", "2 A St"),
         door("Childs, Brandon", "Mobile Sold", "2:05 PM", "2 A St"),
         door("Childs, Brandon", "Unoccupied", "2:30 PM", "3 A St")]


class Rows(unittest.TestCase):
    def test_columns(self):
        r = C.to_rows(DOORS)[0]
        self.assertEqual(r[TP.COL_REP], "Brandon Childs")
        self.assertEqual((r[TP.COL_TOTAL_KNOCKS], r[TP.COL_TOTAL_LEADS_KNOCKED]), (4, 3))
        self.assertEqual((r[TP.COL_SALE], r[TP.COL_TOTAL_TALK_TO]), (2, 2))
        self.assertEqual((r[TP.COL_NO_ANSWER], r[TP.COL_INACCESSIBLE]), (1, 1))
        self.assertEqual((r[TP.COL_GAPS], r[TP.COL_TOTAL_GAPS]), (1, 25))
        self.assertEqual((r[TP.COL_FIRST_KNOCK], r[TP.COL_LAST_KNOCK]), ("2:00 PM", "2:30 PM"))


class Combine(unittest.TestCase):
    def test_new_rep_is_added_and_input_untouched(self):
        base = [att("Madison Alford", "1:55 PM", "3:43 PM")]
        rows, only = C.combine(base, C.to_rows(DOORS))
        self.assertEqual([r[TP.COL_REP] for r in rows], ["Madison Alford", "Brandon Childs"])
        self.assertEqual(only, ["Brandon Childs"])
        self.assertEqual(len(base), 1)
        self.assertNotIn("_charter", rows[1])

    def test_same_rep_in_both_is_one_row(self):
        rows, only = C.combine([att("Brandon Childs", "1:00 PM", "1:40 PM", 10, 1, 16)],
                               C.to_rows(DOORS))
        self.assertEqual((len(rows), only), (1, []))
        self.assertEqual(rows[0][TP.COL_TOTAL_KNOCKS], 14)
        self.assertEqual((rows[0][TP.COL_FIRST_KNOCK], rows[0][TP.COL_LAST_KNOCK]),
                         ("1:00 PM", "2:30 PM"))
        # 16 on AT&T + 20 between campaigns + 25 on Spectrum
        self.assertEqual((rows[0][TP.COL_GAPS], rows[0][TP.COL_TOTAL_GAPS]), (3, 61))

    def test_overlapping_spans_do_not_add_gaps(self):
        rows, _ = C.combine([att("Brandon Childs", "1:00 PM", "4:00 PM", 10, 2, 50)],
                            C.to_rows(DOORS))
        self.assertEqual((rows[0][TP.COL_GAPS], rows[0][TP.COL_TOTAL_GAPS]), (1, 25))

    def test_backwards_charter_name_finds_its_team(self):
        teams = SimpleNamespace(team_for=lambda n: "Ceaseless" if n == "Milagros Colon" else "")
        rows, _ = C.combine([], C.to_rows([door("Milagros, Colon", "Not Home", "2:00 PM")]), teams)
        self.assertEqual(rows[0][TP.COL_REP], "Milagros Colon")


class Board(unittest.TestCase):
    raf = SimpleNamespace(key="raf", label="Rafael's Local Office", campaign="att", owner="")
    day = dt.date(2027, 1, 1)

    def _go(self, office, spectrum, credit=None):
        rows = [att("Madison Alford", "1:55 PM", "3:43 PM")]
        with mock.patch.object(C, "load", return_value=spectrum) as load, \
                mock.patch.object(K, "_teams_for", return_value=None):
            return rows, K._with_spectrum(office, rows, self.day, credit, lambda *_: None), load

    def test_unreadable_spectrum_keeps_att_board_and_title(self):
        rows, (out, title, _), _ = self._go(self.raf, None)
        self.assertIs(out, rows)
        self.assertEqual(title, "Rafael's Local Office (AT&T Fiber)")

    def test_combined_title_and_blank_credit(self):
        _, (out, title, credit), _ = self._go(self.raf, C.to_rows(DOORS), {"Madison Alford": 2})
        self.assertEqual(title, "Rafael's Local Office (AT&T + Spectrum)")
        self.assertEqual(len(out), 2)
        self.assertEqual(credit, {"Madison Alford": 2, "Brandon Childs": None})

    def test_other_offices_never_read_spectrum(self):
        kash = SimpleNamespace(key="kash", label="Kash", campaign="att", owner="")
        rows, (out, _, _), load = self._go(kash, C.to_rows(DOORS))
        self.assertIs(out, rows)
        load.assert_not_called()

    def test_gap_list_has_spectrum_reps_measured_to_their_own_read(self):
        now = dt.datetime(2027, 1, 1, 15, 0)
        sp = C.to_rows(DOORS)                       # last door 2:30 PM
        for r in sp:
            r["_read_at"] = dt.datetime.now() - dt.timedelta(minutes=10)
        rows = [att("Madison Alford", "1:55 PM", "2:59 PM")]
        with mock.patch.object(C, "load", return_value=sp), \
                mock.patch.object(K, "_teams_for", return_value=None), \
                mock.patch("automations.shared.gap_clock.sale_minutes", return_value={}):
            out, _, _ = K._with_spectrum(self.raf, rows, self.day, None,
                                         lambda *_: None, now=now)
            text = K._gaps_text(self.raf, out, now, remember=False)
        self.assertRegex(text, r"Brandon Childs - (19|20) min")
        self.assertNotIn("Madison", text)

    def test_load_reads_a_fresh_pull_and_stamps_it(self):
        import tempfile
        from pathlib import Path
        from automations.spectrum_knocks import pull
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(pull, "OUTPUT_DIR", Path(d)):
            pull._write_csv(Path(d) / "spectrum_knocks_2027-01-01_doors.csv", DOORS)
            pull._write_csv(Path(d) / "spectrum_knocks_2027-01-01_by_rep.csv", [{"Rep": "x"}])
            with mock.patch.object(pull, "run") as run:
                rows = C.load(self.day)
            run.assert_not_called()
            self.assertEqual(rows[0][TP.COL_TOTAL_KNOCKS], 4)
            self.assertIn("_read_at", rows[0])

    def test_load_failure_is_none(self):
        import tempfile
        from pathlib import Path
        from automations.spectrum_knocks import pull
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(pull, "OUTPUT_DIR", Path(d)), \
                mock.patch.object(pull, "run", side_effect=RuntimeError("no login")):
            self.assertIsNone(C.load(self.day, lambda *_: None))

    def test_credit_column_blank_not_zero(self):
        cols = [TP.COL_REP, R.COL_HRS_KNOCKING]
        table = [["OFFICE TOTAL", ""], ["A B", ""], ["C D", ""], ["E F", ""]]
        R._insert_credit_column(cols, list(cols), table, {"A B": 2, "C D": None}, n_extra=0)
        self.assertEqual([r[2] for r in table], ["2", "2", "", "0"])


if __name__ == "__main__":
    unittest.main()
